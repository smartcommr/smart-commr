"""
Facts builders (W-REP-002) — the deterministic half of the Reporting component.

A facts builder answers one question: *what does the platform know about this
project, in this period, from records that passed review?* It is a pure read over
other modules' service seams (ADD-REP §1.2 mapping table) that returns a plain
JSON document, and it is **versioned**: `builder_version` is stamped on every
`ReportFacts` row, so a document can always be read back against the code that
produced it. Two properties are load-bearing and both are tested:

  * **Deterministic** — same inputs ⇒ byte-identical document. Nothing time-of-
    build (a wall clock, a signed URL, an unordered queryset) may enter it;
    `built_at` lives on the row, not in the document.
  * **Approved-only** — every source below is either the official living record
    (MON-01 tracker rows, web-entered sessions) or a table only an approved
    submission can write (MON-02/04, REP-06/07 via their materializers), so
    unreviewed capture cannot reach a report (§7.5, W-DASH-040).

Adding a template = adding a builder + a `templates_registry` entry. The
lifecycle in `services.ReportService` never changes.
"""

import json
import logging
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

# A progress reporter: fn(step: int, steps_total: int, label: str) -> None.
ProgressFn = Callable[[int, int, str], None]


# --------------------------------------------------------------------------- #
# Document helpers — dotted paths, flattening, diffing
# --------------------------------------------------------------------------- #
def dig(document: Any, path: str) -> Any:
    """Read a dotted path out of a facts document; missing → None.

    `prefill` elements are addressed this way (see `templates_registry`), so this
    is the one place a path is resolved. List indices are supported as digits
    (`evidence.0.label`) for completeness, though no template needs them yet.
    """
    node = document
    for part in (path or "").split("."):
        if not part:
            return None
        if isinstance(node, dict):
            node = node.get(part)
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return None
    return node


def flatten(document: Any, prefix: str = "") -> dict:
    """Flatten a document to {dotted_path: leaf_value}. Lists of scalars stay
    whole (a 'locations covered' list reads as one value to a reviewer); lists of
    objects are indexed so a row-level change shows as a row-level diff."""
    out: dict = {}
    if isinstance(document, dict):
        for key in sorted(document):
            out.update(flatten(document[key], f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(document, list) and any(isinstance(item, (dict, list)) for item in document):
        for i, item in enumerate(document):
            out.update(flatten(item, f"{prefix}.{i}"))
    else:
        out[prefix] = document
    return out


def diff_documents(before: dict, after: dict) -> dict:
    """The visible diff between two facts versions (W-REP-002).

    Leaf-level and path-addressed, so the Studio can highlight exactly which
    prefilled elements moved when facts are regenerated mid-edit (FR-W-070
    alternate flow).
    """
    old, new = flatten(before or {}), flatten(after or {})
    added = [{"path": p, "value": new[p]} for p in sorted(set(new) - set(old))]
    removed = [{"path": p, "value": old[p]} for p in sorted(set(old) - set(new))]
    changed = [{"path": p, "from": old[p], "to": new[p]} for p in sorted(set(old) & set(new)) if old[p] != new[p]]
    return {"added": added, "removed": removed, "changed": changed, "changed_paths": sorted({row["path"] for row in added + removed + changed})}


# --------------------------------------------------------------------------- #
# Report digests — the shared floor under the roll-ups and the synthesis (v2)
# --------------------------------------------------------------------------- #
#: Scope keys a roll-up (REP-01 weekly, REP-02 monthly) may carry, phase 38. The
#: geographic three are mutually exclusive; `submitted_by` narrows to one officer's
#: reports; `label` is the human sentence `create_report` wrote once, with names.
ROLLUP_SCOPE_KEYS = ("communities", "community", "state", "lga", "submitted_by", "label")

#: Statuses an activity report may carry that count as "completed" in a roll-up.
COMPLETED_STATUSES = ("completed", "done", "complete")


def scope_community_ids(scope: Optional[dict]) -> Optional[list]:
    """The explicit community narrowing of a scope — `communities[]`, or the legacy
    single `community` — as a sorted list of ids, or None when the scope names no
    community (whole project, a state, an LGA, or an officer)."""
    scope = scope or {}
    ids = scope.get("communities")
    if isinstance(ids, str):
        ids = [i for i in ids.split(",") if i]
    ids = [str(i) for i in (ids or []) if i]
    if not ids and scope.get("community"):
        ids = [str(scope["community"])]
    return sorted(set(ids)) or None


def resolve_scope_communities(community_rows: list, scope: Optional[dict]) -> list:
    """The project's community rows narrowed by a roll-up scope: an explicit list,
    an LGA or a state. An officer scope does not narrow the geography — the officer
    may report anywhere on the project — so it returns every row."""
    scope = scope or {}
    ids = scope_community_ids(scope)
    rows = community_rows
    if ids is not None:
        rows = [c for c in rows if c["id"] in ids]
    elif scope.get("lga"):
        rows = [c for c in rows if str(c.get("lga")) == str(scope["lga"])]
    elif scope.get("state"):
        rows = [c for c in rows if str(c.get("state")) == str(scope["state"])]
    return sorted(rows, key=lambda c: (c.get("settlement_name") or "", c["id"]))


def approved_reports_qs(requester: Any, *, project_id, period_start, period_end, templates, scope: Optional[dict] = None, sources=None, geo_scoped: bool = True, states=None):
    """Approved reports overlapping a period, narrowed by a roll-up scope — the one
    query every digest starts from, so "approved-only" is written once (§7.5).

    `sources` restricts the provenance (the synthesis digests field reports only;
    a roll-up takes field and web activity reports — source is provenance, not
    eligibility). `geo_scoped=False` skips the caller's geo assignments and keeps
    only their project assignment: a roll-up digesting *other roll-ups* would
    otherwise lose every community-less weekly for a state- or LGA-scoped user, and
    the roll-up being built was already geo-checked at creation. `states` widens
    the query past `approved` — only the source preview does, to count what is still
    in review; nothing that lands in a facts document may.
    """
    from identity.services import scope_queryset

    from .enums import ReportState
    from .models import ReportInstance

    scope = scope or {}
    qs = ReportInstance.objects.filter(state__in=list(states or [ReportState.APPROVED]), project_id=project_id, period_end__gte=as_date(period_start), period_start__lte=as_date(period_end))
    templates = [t for t in (templates or []) if t]
    if templates:
        qs = qs.filter(template__in=templates)
    if sources:
        qs = qs.filter(source__in=list(sources))
    ids = scope_community_ids(scope)
    if ids is not None:
        qs = qs.filter(community_id__in=ids)
    elif scope.get("lga"):
        qs = qs.filter(community__lga_id=scope["lga"])
    elif scope.get("state"):
        qs = qs.filter(community__state_id=scope["state"])
    if scope.get("submitted_by"):
        qs = qs.filter(submitted_by_id=scope["submitted_by"])
    qs = qs.select_related("community", "community__lga", "community__state", "submitted_by", "project").order_by("-period_start", "community__settlement_name", "id")
    if geo_scoped:
        return scope_queryset(requester, qs, state_field="community__state_id", lga_field="community__lga_id", ward_field="community__ward_id", project_field="project_id")
    return scope_queryset(requester, qs, project_field="project_id")


def digest_reports(qs, *, max_reports: int, section_chars: int, digest_chars: int) -> tuple[list, dict]:
    """Digest a report queryset into facts entries under a budget.

    One entry per report: who filed it, where, for which period, the figures the
    report carries **after review** (`_prefill_rows` values — the officer's justified
    numbers laid over the deterministic ones) and each section as plain text cut to
    `section_chars`. Newest first; the budget (`max_reports`, `digest_chars`) keeps
    the newest and the stats say what it dropped — a 7B model has a window, not a
    memory, and silent truncation of the prompt head is the failure designed against
    (phase 37 notes).

    Returns `(entries, stats)` with `stats = {matched, omitted, sections_truncated,
    chars_dropped, notes[]}`.
    """
    from . import templates_registry
    from .services import ReportService

    total = qs.count()
    reports, used, sections_truncated, chars_dropped = [], 0, 0, 0
    for report in qs[:max_reports]:
        spec = templates_registry.spec(report.template)
        document = ReportService._current_document(report)
        rows = ReportService._prefill_rows(report, spec, document) if spec else []
        values = {row["path"]: row.get("value") for row in rows}
        figures = {row["path"]: row["value"] for row in rows if row.get("kind") in ("number", "currency", "rate") and row.get("value") not in (None, "")}
        sections = {}
        for key, body in (report.sections or {}).items():
            text = (body or {}).get("text") or ""
            if not text.strip():
                continue
            cut = _plain(text, section_chars)
            if cut.endswith("…"):
                sections_truncated += 1
            sections[key] = cut
        who = report.submitted_by.get_full_name() if report.submitted_by_id and report.submitted_by.get_full_name() else report.prepared_by
        report_scope = report.scope or {}
        entry = {
            "id": str(report.id),
            "template": report.template,
            "source": report.source,
            "title": report.title,
            "activity": str(values.get("header.activity") or report_scope.get("activity_title_reported") or report_scope.get("activity_title") or report.title or ""),
            "status": str(values.get("header.status") or report_scope.get("status") or ""),
            "start_date": str(values.get("header.start_date") or ""),
            "end_date": str(values.get("header.end_date") or ""),
            "community": report.community.settlement_name if report.community_id else None,
            "community_id": str(report.community_id) if report.community_id else None,
            "lga": report.community.lga.name_en if report.community_id and report.community.lga_id else None,
            "state_name": report.community.state.name_en if report.community_id and report.community.state_id else None,
            "period_start": str(report.period_start),
            "period_end": str(report.period_end),
            "submitted_by": who,
            "submitted_by_id": str(report.submitted_by_id) if report.submitted_by_id else None,
            "scope_label": report_scope.get("label") or "",
            "figures": figures,
            "sections": sections,
        }
        size = len(json.dumps(entry, default=str))
        if used + size > digest_chars and reports:
            chars_dropped += size
            continue
        used += size
        reports.append(entry)
    omitted = total - len(reports)
    notes = []
    if omitted:
        notes.append(f"Digest truncated: {omitted} report{'s' if omitted != 1 else ''} omitted (budget {max_reports} reports / {digest_chars} characters).")
    if sections_truncated:
        notes.append(f"{sections_truncated} section{'s' if sections_truncated != 1 else ''} shortened to {section_chars} characters.")
    return reports, {"matched": total, "omitted": omitted, "sections_truncated": sections_truncated, "chars_dropped": chars_dropped, "notes": notes}


def _digest_budget() -> tuple[int, int, int]:
    from django.conf import settings

    return int(settings.SYNTHESIS_MAX_REPORTS), int(settings.SYNTHESIS_SECTION_CHARS), int(settings.SYNTHESIS_DIGEST_CHARS)


def _sum_figures(entries: list, path: str) -> int:
    return sum(_int((e.get("figures") or {}).get(path)) for e in entries)


def _participants_from_reports(entries: list) -> dict:
    """The GESI block of a roll-up, summed from the activity reports' reviewed figures.

    Ingest overrides only `gesi.total` and the four matrix cells (the workbook's
    2×2), never `gesi.by_sex.*` — so female/male/special-need are derived from the
    matrix, which is the officer's own count, and not read from `by_sex`, which for
    an unplanned activity is the attendance-derived zero.
    """
    nd_m, nd_f = _sum_figures(entries, "gesi.matrix.non_disability.male"), _sum_figures(entries, "gesi.matrix.non_disability.female")
    d_m, d_f = _sum_figures(entries, "gesi.matrix.disability.male"), _sum_figures(entries, "gesi.matrix.disability.female")
    total = _sum_figures(entries, "gesi.total")
    female, male, special = nd_f + d_f, nd_m + d_m, d_m + d_f
    return {
        "total": total,
        "by_sex": {"female": female, "male": male, "unspecified": max(total - female - male, 0)},
        "special_need": special,
        "without_special_need": max(total - special, 0),
        "matrix": {"non_disability": {"male": nd_m, "female": nd_f}, "disability": {"male": d_m, "female": d_f}},
    }


def _activity_rows_from_reports(entries: list) -> list:
    """One grid row per digested activity report — the roll-up's activities table."""
    return [
        {
            "report_id": e["id"],
            "activity": e["activity"],
            "community": e["community_id"],
            "community_name": e["community"] or "",
            "lga": e["lga"] or "",
            "start_date": e["start_date"] or e["period_start"],
            "end_date": e["end_date"] or e["period_end"],
            "status": e["status"],
            "participants": _int((e.get("figures") or {}).get("gesi.total")),
            "amount_budgeted": _int((e.get("figures") or {}).get("budget.amount_budgeted")),
            "amount_spent": _int((e.get("figures") or {}).get("budget.amount_spent")),
            "submitted_by": e["submitted_by"] or "",
            "source": e["source"],
            # The monthly's activities grid prints a description column (REP-02);
            # the officer's overview is the nearest thing an activity report carries.
            "activity_description": (e.get("sections") or {}).get("intro_overview") or "",
        }
        for e in entries
    ]


def _by_key(entries: list, key: str, blank: str) -> dict:
    out: dict[str, int] = {}
    for e in entries:
        k = str(e.get(key) or blank)
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


def _rollup_core(requester: Any, *, project_id, period_start, period_end, scope: dict, community_rows: list, step_digest: Callable[[], None]) -> dict:
    """What the weekly and the monthly share: the digest of the period's approved
    activity reports, the sums over it, the locations it covers and the coverage of
    the scope. Returned as document blocks the two builders splice in."""
    from .enums import ReportSource, ReportTemplate

    in_scope = resolve_scope_communities(community_rows, scope)
    step_digest()
    qs = approved_reports_qs(
        requester, project_id=project_id, period_start=period_start, period_end=period_end, templates=[ReportTemplate.ACTIVITY], scope=scope, sources=[ReportSource.FIELD, ReportSource.WEB]
    )
    max_reports, section_chars, digest_chars = _digest_budget()
    entries, stats = digest_reports(qs, max_reports=max_reports, section_chars=section_chars, digest_chars=digest_chars)

    by_status = _by_key(entries, "status", "unspecified")
    completed = sum(n for status, n in by_status.items() if status.lower() in COMPLETED_STATUSES)
    budgeted, spent = _sum_figures(entries, "budget.amount_budgeted"), _sum_figures(entries, "budget.amount_spent")
    reporting_ids = {e["community_id"] for e in entries if e["community_id"]}
    known = {c["id"]: c for c in community_rows}
    reported_names = {e["community_id"]: e["community"] or "" for e in entries if e["community_id"]}
    covered = sorted(({"id": i, "settlement_name": known[i]["settlement_name"] if i in known else reported_names[i]} for i in reporting_ids), key=lambda c: (c["settlement_name"], c["id"]))
    if scope.get("submitted_by"):
        # An officer scope has no "communities that should have reported".
        coverage = {"communities_in_scope": len(covered), "communities_reporting": len(covered), "without_reports": []}
    else:
        coverage = {
            "communities_in_scope": len(in_scope),
            "communities_reporting": len([c for c in in_scope if c["id"] in reporting_ids]),
            "without_reports": [c["settlement_name"] for c in in_scope if c["id"] not in reporting_ids],
        }
    return {
        "in_scope": in_scope,
        "entries": entries,
        "stats": stats,
        "sources": {
            "report_count": len(entries),
            "reports_matched": stats["matched"],
            "reports_omitted": stats["omitted"],
            "by_community": _by_key(entries, "community", "(no community)"),
            "by_status": by_status,
        },
        "activities": {"count": len(entries), "completed": completed, "ongoing": len(entries) - completed, "by_status": by_status, "rows": _activity_rows_from_reports(entries)},
        "budget": {"amount_budgeted": budgeted, "amount_spent": spent, "variance": budgeted - spent},
        "participants": _participants_from_reports(entries),
        "locations_covered": {"count": len(covered), "names": [c["settlement_name"] for c in covered], "communities": covered},
        "coverage": coverage,
    }


def _scope_echo(scope: dict, project_id, project: dict, period_start, period_end, cadence: str) -> dict:
    ids = scope_community_ids(scope)
    return {
        "project": str(project_id),
        "project_name": project.get("name", ""),
        "period_start": str(period_start),
        "period_end": str(period_end),
        "cadence": cadence,
        "communities": ids,
        "community": ids[0] if ids and len(ids) == 1 else None,
        "state": str(scope["state"]) if scope.get("state") else None,
        "lga": str(scope["lga"]) if scope.get("lga") else None,
        "submitted_by": str(scope["submitted_by"]) if scope.get("submitted_by") else None,
        "label": scope.get("label") or "Whole project",
    }


def _scope_place_name(scope: dict, in_scope: list) -> str:
    """Where a roll-up is about, as a name: the state or LGA when so scoped (through
    the refdata seam), otherwise the communities in scope."""
    from refdata.services import names_by_ids

    if scope.get("lga") and not scope_community_ids(scope):
        return names_by_ids("lga", [scope["lga"]]).get(str(scope["lga"]), "")
    if scope.get("state") and not scope_community_ids(scope):
        return names_by_ids("state", [scope["state"]]).get(str(scope["state"]), "")
    return ", ".join(c["settlement_name"] for c in in_scope)


# --------------------------------------------------------------------------- #
# REP-01 Weekly (v2 — rolled up from the week's approved activity reports)
# --------------------------------------------------------------------------- #
class WeeklyFactsBuilder:
    """REP-01 facts for one week (phase 38, W-REP-012).

    The week is what the field reported: every **approved** Activity Report (REP-05)
    whose period touches the week, in scope — the whole project, a state, an LGA,
    chosen communities, or one officer. The document carries the digest itself
    (`reports[]`, one entry per report with its reviewed figures and plain-text
    sections), the sums over it (activities, budget, GESI participants), the
    communities it covers and which communities in scope filed nothing.

    Campaign figures (DIP targets vs tally actuals) left this template in v2: a DIP
    day carries no community id, so they could not honour the scopes above, and a
    community weekly showing project-wide households would be a wrong number in
    exactly the place W-REP-005 guards. They live on the campaign dashboard.

    Sources, in the order the progress bar reports them:
      1. project + organization profile + communities in scope
      2. the approved activity reports (digest)
      3. sums, locations, coverage
      4. MON-02 feedback + challenges, narrowed to the scope; evidence candidates
    """

    template = "weekly"
    builder_version = "weekly.v2"
    steps_total = 4

    @staticmethod
    def build(requester: Any, *, project_id: str, period_start, period_end, scope: Optional[dict] = None, progress: Optional[ProgressFn] = None) -> dict:
        from monitoring.services import MonitoringFactsService
        from organization.services import OrganizationService
        from projects.services import CommunityService, ProjectService

        scope = scope or {}
        period_start, period_end = as_date(period_start), as_date(period_end)

        def step(n: int, label: str) -> None:
            if progress:
                progress(n, WeeklyFactsBuilder.steps_total, label)

        step(1, "Project, organization and communities in scope")
        project = (ProjectService.get_project(requester, project_id).get("data") or {}) if project_id else {}
        org = OrganizationService.get_profile(requester).get("data") or {}
        communities = CommunityService.list_communities(requester, project_id=project_id)
        community_rows = communities["data"] if communities["success"] else []

        core = _rollup_core(
            requester,
            project_id=project_id,
            period_start=period_start,
            period_end=period_end,
            scope=scope,
            community_rows=community_rows,
            step_digest=lambda: step(2, "Approved activity reports for the week"),
        )
        step(3, "Totals, locations and coverage")

        step(4, "Community feedback, challenges and evidence")
        supervision = _narrow_supervision(MonitoringFactsService.supervision_facts(requester, project_id, period_start, period_end), core["in_scope"])

        return {
            "template": WeeklyFactsBuilder.template,
            "builder_version": WeeklyFactsBuilder.builder_version,
            "scope": _scope_echo(scope, project_id, project, period_start, period_end, "project_week"),
            "organization": {"org_name": org.get("org_name", "")},
            "sources": core["sources"],
            "reports": core["entries"],
            "activities": core["activities"],
            "budget": core["budget"],
            "participants": core["participants"],
            "locations_covered": core["locations_covered"],
            "coverage": core["coverage"],
            "feedback": {"count": len(supervision["feedback"]), "rows": supervision["feedback"]},
            "challenges": {"count": len(supervision["challenges"]), "rows": supervision["challenges"]},
            "evidence": _evidence([], supervision["visits"]),
            "notes": {"truncated": {"reports_omitted": core["stats"]["omitted"], "sections_truncated": core["stats"]["sections_truncated"], "chars_dropped": core["stats"]["chars_dropped"]}},
            "meta": {"approved_only": True, "sources": ["rep05", "mon02"], "notes": core["stats"]["notes"]},
        }


def as_date(value):
    """Coerce an ISO string to a `date`; pass dates through. A period reaches a
    builder either from the model (dates) or from a direct service call (strings),
    and every window comparison below is date-to-date."""
    from datetime import date, datetime

    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _int(value) -> int:
    if isinstance(value, bool) or value is None or value == "":
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _narrow_supervision(supervision: dict, community_rows: list) -> dict:
    ids = {c["id"] for c in community_rows}
    visits = [v for v in supervision["visits"] if v["community"] in ids]
    kept = {v["id"] for v in visits}
    return {
        "visits": visits,
        "visit_count": len(visits),
        "feedback": [f for f in supervision["feedback"] if f["visit"] in kept],
        "challenges": [c for c in supervision["challenges"] if c["visit"] in kept],
    }


def _payment_sheets(project_id, community_id, session_ids: set, anchor_source: str, anchor_row_id) -> list:
    """The activity's **finalized** payment sheets, as MOV candidates (W-REP-015).

    Only `finalized`. The other three statuses are records of something unfinished —
    a `draft` is still being corrected, `awaiting_attendance` has not yet passed
    W-REP-013's control, `rejected` failed it — and feeding any of them into a report
    is the leak the review gate exists to prevent (SAD §7.5).

    That restriction is also what makes the anchor exact rather than a guess:
    `finalized` is reachable only from `draft`, and `draft` only by matching against
    an attendance session, so every sheet here carries the session it paid for. The
    primary match is therefore the report's own anchored sessions — the same ones that
    produced the GESI block — which guarantees the sheet shown is the sheet for the
    attendance already cited. The `(activity_source, activity_row_id)` pair is kept as
    a second route for a sheet whose session fell outside the report's date window.

    Rows come from the committed `PaymentRow`s, never from the extract's cells: what a
    report cites is the record finance reviewed and froze, not the model's reading of
    the photograph. Excluded rows are counted and not listed — nobody was paid on them.

    `sheet_images` are media **ids** only, exactly as the attendance pages are. A facts
    document is stored on every version of every report and must stay deterministic:
    no signed URL (it would expire and would differ build to build) and no bytes.
    """
    from django.db.models import Q

    from .enums import PaymentSheetStatus
    from .models import PaymentExtractPage, PaymentSheet

    # Neither route to an anchor: an unplanned activity whose community has no matched
    # session. Nothing here is a *candidate* — a date-window guess over a community's
    # disbursements would offer a sheet that paid for something else.
    if not session_ids and not anchor_row_id:
        return []
    match = Q(attendance_session_id__in=list(session_ids)) if session_ids else Q(pk__in=[])
    if anchor_row_id:
        match |= Q(activity_source=anchor_source, activity_row_id=anchor_row_id)
    qs = PaymentSheet.objects.filter(match, status=PaymentSheetStatus.FINALIZED).prefetch_related("rows").order_by("activity_start", "id")
    if project_id:
        qs = qs.filter(project_id=project_id)
    if community_id:
        qs = qs.filter(community_id=community_id)
    sheets = list(qs)
    if not sheets:
        return []

    # The photographed pages behind each sheet, batched — a bundle is sixteen pages on
    # the form this was built for, and an activity can carry more than one sheet.
    pages: dict = {}
    page_rows = PaymentExtractPage.objects.filter(extract__committed_sheet__in=sheets).order_by("page_number", "created_at").values("extract__committed_sheet_id", "page_number", "source_image_id")
    for page in page_rows:
        pages.setdefault(str(page["extract__committed_sheet_id"]), []).append({"page_number": page["page_number"], "media_id": str(page["source_image_id"])})

    items = []
    for sheet in sheets:
        rows = sorted(sheet.rows.all(), key=lambda r: (r.position, str(r.id)))
        paid = [r for r in rows if not r.excluded]
        items.append(
            {
                "id": str(sheet.id),
                "label": f"Payment sheet — {sheet.activity_title or 'activity'}",
                "date": sheet.activity_start.isoformat() if sheet.activity_start else None,
                "payees": len(paid),
                "excluded_count": len(rows) - len(paid),
                "total_amount": sum(r.amount for r in paid),
                "anchored": bool(sheet.attendance_session_id and str(sheet.attendance_session_id) in session_ids),
                "sheet_images": pages.get(str(sheet.id), []),
                "payee_rows": [
                    {
                        "full_name": r.full_name,
                        "sex": r.sex,
                        "designation": r.designation,
                        # Unmasked, deliberately and against W-REP-006's default —
                        # W-REP-015.1 records the decision and what it costs.
                        "phone": r.phone,
                        "account_name": r.account_name,
                        "account_number": r.account_number,
                        "bank_name": r.bank_name,
                        "amount": r.amount,
                        "signature_present": r.signature_present,
                    }
                    for r in paid
                ],
            }
        )
    return items


def _evidence(sessions: list, visits: list, *, anchored_ids: Optional[set] = None, with_rosters: bool = False, payments: Optional[list] = None) -> list:
    """MOV candidates for the evidence picker (REP-01 `mov`): attendance sessions
    and supervision visits, sorted so the document is stable.

    `anchored_ids` marks the sessions that belong to this activity by its plan row
    or its title rather than by a date-window guess (W-MON-04-040) — the picker says
    so, and those are the ones pre-selected on a first build.

    `with_rosters` carries each session's attendee rows into the document. Only
    REP-05 asks for them: its MOV section prints the attendance as a table, and the
    facts document is where a renderer can read that without a requester to scope a
    fresh query with. A weekly covering a month of sessions would carry hundreds of
    names it never prints, so it does not ask.

    `payments` are the activity's finalized payment sheets (W-REP-015) — the second
    piece of signed paper an activity leaves, and a MOV in exactly the same sense as
    the register. They arrive already shaped by `_payment_sheets`, which is where the
    eligibility rule and the unmasking decision live; here they are only given their
    kind and folded into the same sorted list.
    """
    anchored_ids = anchored_ids or set()
    items = []
    for s in sessions:
        item = {
            "kind": "attendance_session",
            "id": s["id"],
            "label": s["activity_title"] or "Attendance session",
            "date": s["activity_start"],
            # Deliberately still the count: the FE has read this key since phase 20.
            "attendees": s["attendees"],
            "anchored": s["id"] in anchored_ids,
        }
        if with_rosters:
            item["attendee_rows"] = s.get("attendee_rows") or []
            # The photographed pages behind the roster, as ids. The bytes are fetched
            # at render time through the media seam — a facts document is stored on
            # every version of every report, and must not carry megabytes of JPEG.
            item["sheet_images"] = s.get("sheet_images") or []
        items.append(item)
    items += [{"kind": "supervision_visit", "id": v["id"], "label": f"Supervision visit — {v['community_name'] or 'community'}", "date": v["visit_date"]} for v in visits]
    items += [{"kind": "payment_sheet", **p} for p in (payments or [])]
    return sorted(items, key=lambda i: (i["kind"], str(i["date"] or ""), i["id"]))


def _community_geo(requester: Any, community_id) -> dict:
    """`{name, state_name, lga_name, ward_name}` for a community the caller can see,
    or `{}`. Through the projects read seam, so an out-of-scope community reads as
    nothing rather than as a name."""
    if not community_id:
        return {}
    from projects.services import CommunityService

    found = CommunityService.get_community(requester, community_id)
    data = found.get("data") or {}
    if not found.get("success") or not data:
        return {}
    return {"name": data.get("settlement_name") or data.get("name") or "", "state_name": data.get("state_name", ""), "lga_name": data.get("lga_name", ""), "ward_name": data.get("ward_name", "")}


def _activity_anchor(scope: dict, source: str) -> tuple:
    """`(activity_source, activity_row_id)` for a report's scope — the pair MON-04
    stores on a session, derived from the three ways REP-05's scope names an activity.

    One translation in one place: the report calls the anchor `tracker_row` /
    `transition_row` because a report is *scoped* to a row, and the session calls it
    `activity_source` + `activity_row_id` because a session is *about* an activity.
    They are the same fact, and this is where the two vocabularies meet.
    """
    if scope.get("tracker_row"):
        return "action_plan", str(scope["tracker_row"])
    if scope.get("transition_row"):
        return "transition_roadmap", str(scope["transition_row"])
    return "unplanned", None


# --------------------------------------------------------------------------- #
# REP-05 Activity (v3 — anchored attendance, W-MON-04-040)
# --------------------------------------------------------------------------- #
class ActivityFactsBuilder:
    """REP-05 facts for one activity (ADD-REP §2, REP-05; W-REP-008).

    Scope names the activity in exactly one of three ways, and the header is built
    from whichever it is:
      * `scope.tracker_row`     — a MON-01 Action Plan row (the v1 case)
      * `scope.transition_row`  — a MON-03 Transition Road Map row
      * `scope.activity_title`  — an activity nobody planned; community and dates
                                  come from the scope itself
    The GESI block is the point of the template — the attendance `sex` and
    `special_need` fields exist precisely to feed it, and `gesi.matrix` is the
    workbook's own 2×2.

    Sources, in the order the progress bar reports them:
      1. project + organization profile
      2. the activity's header (row or scope) + its community's geography
      3. linked attendance sessions            (GESI block)
      4. MON-02 rows for the community         (challenges/feedback prose sources)
         + the activity's finalized REP-03 payment sheets (MOV, W-REP-015)
    """

    template = "activity"
    builder_version = "activity.v4"
    steps_total = 4

    @staticmethod
    def build(requester: Any, *, project_id: str, period_start, period_end, scope: Optional[dict] = None, progress: Optional[ProgressFn] = None) -> dict:
        from monitoring.services import AttendanceService, MonitoringFactsService
        from organization.services import OrganizationService
        from projects.services import ProjectService

        scope = scope or {}
        period_start, period_end = as_date(period_start), as_date(period_end)

        def step(n: int, label: str) -> None:
            if progress:
                progress(n, ActivityFactsBuilder.steps_total, label)

        step(1, "Project and organization profile")
        project = (ProjectService.get_project(requester, project_id).get("data") or {}) if project_id else {}
        org = OrganizationService.get_profile(requester).get("data") or {}

        step(2, "Activity header")
        if scope.get("tracker_row"):
            source = "action_plan"
            row = MonitoringFactsService.tracker_row(requester, project_id, scope.get("tracker_row")) or {}
        elif scope.get("transition_row"):
            source = "transition_roadmap"
            row = MonitoringFactsService.transition_row(requester, project_id, scope.get("transition_row")) or {}
        else:
            source = "unplanned"
            row = {"activity": scope.get("activity_title", ""), "community": scope.get("community"), "status": scope.get("status", "")}
        # A field report may carry its own dates; they win over the plan row's, since
        # the report is about what happened rather than what was scheduled.
        for key in ("start_date", "end_date"):
            if scope.get(key):
                row[key] = str(scope[key])
        community_id = row.get("community") or scope.get("community")
        geo = _community_geo(requester, community_id)
        row.setdefault("community_name", geo.get("name", ""))

        # The activity's own dates drive the GESI window. A row carrying only one of
        # them is that single day; a row carrying neither falls back to the whole
        # reporting period, since field rows are routinely typed up undated and a
        # one-day window would silently report nobody.
        row_start, row_end = _as_date_or_none(row.get("start_date")), _as_date_or_none(row.get("end_date"))
        if row_start or row_end:
            lo, hi = (row_start or row_end), (row_end or row_start)
        else:
            lo, hi = period_start, period_end
        window_start, window_end = min(lo, hi), max(lo, hi)

        step(3, "Participants and GESI block")
        # **Anchored sessions win over the window.** Since MON-04 v2 an attendance
        # session records which activity it was signed for (W-MON-04-040), so this no
        # longer has to guess: for a planned activity the match is the plan row's id,
        # which is exact and needs no date window at all — an activity that ran a
        # fortnight late is still that activity.
        #
        # The v2 inference (same community, overlapping dates) is kept as the
        # fallback, because every session captured before v2 reads as `unplanned` and
        # a report over those must not suddenly count nobody. `meta.anchor.mode` says
        # which route produced the figures, so a reader can tell an exact match from
        # an inferred one, and the GESI figures stay editable-with-justification for
        # when the inference needs correcting.
        empty_matrix = {"non_disability": {"female": 0, "male": 0, "unspecified": 0}, "disability": {"female": 0, "male": 0, "unspecified": 0}}
        empty_attendance = {"sessions": [], "session_count": 0, "total": 0, "by_sex": {"female": 0, "male": 0, "unspecified": 0}, "special_need": 0, "without_special_need": 0, "matrix": empty_matrix}
        anchor_source, anchor_row_id = _activity_anchor(scope, source)
        anchored_ids: set = set()
        anchor_mode = "none"
        if community_id:
            matched = AttendanceService.sessions_for_activity(
                requester,
                community_id,
                anchor_source,
                activity_row_id=anchor_row_id,
                activity_title=scope.get("activity_title_reported") or scope.get("activity_title") or row.get("activity"),
                start=window_start,
                end=window_end,
            )
            anchored_ids = {s["id"] for s in (matched.get("data") or [])}
        if anchored_ids and anchor_row_id:
            # Exact: the plan row's own sessions, whatever their dates.
            attendance = MonitoringFactsService.attendance_facts(requester, project_id, window_start, window_end, community_id=community_id, session_ids=sorted(anchored_ids))
            anchor_mode = "row"
        elif community_id:
            attendance = MonitoringFactsService.attendance_facts(requester, project_id, window_start, window_end, community_id=community_id)
            anchor_mode = "title" if anchored_ids else "inferred"
        else:
            attendance = empty_attendance

        step(4, "Challenges and evidence")
        # The activity's other signed sheet (W-REP-015). Matched on the very sessions
        # the GESI block was built from, so a cited payment sheet is always the one for
        # the attendance cited beside it.
        payments = _payment_sheets(project_id, community_id, anchored_ids, anchor_source, anchor_row_id)
        supervision = MonitoringFactsService.supervision_facts(requester, project_id, window_start, window_end) if community_id else {"visits": [], "visit_count": 0, "feedback": [], "challenges": []}
        if community_id:
            supervision = _narrow_supervision(supervision, [{"id": str(community_id)}])
        challenges = list(supervision["challenges"])
        if (row.get("comments") or "").strip():
            challenges.append({"source": "mon01_comment", "activity": row.get("activity", ""), "community_name": row.get("community_name", ""), "comments": row["comments"]})

        return {
            "template": ActivityFactsBuilder.template,
            "builder_version": ActivityFactsBuilder.builder_version,
            "scope": {
                "project": str(project_id),
                "project_name": project.get("name", ""),
                "community": str(community_id) if community_id else None,
                "tracker_row": str(scope["tracker_row"]) if scope.get("tracker_row") else None,
                "transition_row": str(scope["transition_row"]) if scope.get("transition_row") else None,
                "activity_title": scope.get("activity_title") or None,
                "activity_source": source,
                "period_start": str(period_start),
                "period_end": str(period_end),
                "cadence": "activity",
            },
            "organization": {"org_name": org.get("org_name", "")},
            # REP-05 `header`: title/number, dates, LGA/ward, status, reporting period.
            "header": {
                "activity": row.get("activity", ""),
                "source": {"action_plan": "Action Plan", "transition_roadmap": "Transition Road Map", "unplanned": "Unplanned activity"}[source],
                "activity_description": row.get("activity_description", ""),
                "objective": row.get("objective", ""),
                "status": row.get("status", ""),
                "responsible": row.get("responsible", ""),
                "start_date": row.get("start_date", ""),
                "end_date": row.get("end_date", ""),
                "community_name": row.get("community_name", ""),
                "lga": geo.get("lga_name", ""),
                "ward": geo.get("ward_name", ""),
                "state": geo.get("state_name", ""),
                "activity_location": row.get("activity_location", ""),
                "mov": row.get("mov", ""),
                "timeline": row.get("timeline", ""),
            },
            # REP-05 `gesi_block` — the reason the template exists.
            "gesi": {
                "session_count": attendance["session_count"],
                "total": attendance["total"],
                "by_sex": attendance["by_sex"],
                "special_need": attendance["special_need"],
                "without_special_need": attendance["without_special_need"],
                "matrix": attendance.get("matrix", empty_matrix),
                "window_start": str(window_start),
                "window_end": str(window_end),
                "sessions": [
                    {"id": s["id"], "activity_title": s["activity_title"], "date": s["activity_start"], "attendees": s["attendees"], "anchored": s["id"] in anchored_ids}
                    for s in attendance["sessions"]
                ],
            },
            "feedback": {"count": len(supervision["feedback"]), "rows": supervision["feedback"]},
            "challenges": {"count": len(challenges), "rows": challenges},
            "evidence": _evidence(attendance["sessions"], supervision["visits"], anchored_ids=anchored_ids, with_rosters=True, payments=payments),
            "meta": {
                "approved_only": True,
                "sources": ["mon01", "mon02", "mon04", "rep03"],
                # How the attendance was matched, so an exact match and a date-window
                # guess are never read as the same claim.
                "anchor": {"mode": anchor_mode, "session_ids": sorted(anchored_ids)},
            },
        }


# --------------------------------------------------------------------------- #
# REP-02 Monthly (v1)
# --------------------------------------------------------------------------- #
class MonthlyFactsBuilder:
    """REP-02 facts for one month (phase 38, W-REP-012).

    Figures come from the month's **approved Activity Reports**, exactly as the
    weekly's do: the activities grid is one row per report, the performance grid
    sums them (targets stay the author's to set — no activity report carries one),
    the GESI block is the officers' reviewed counts. The month's **approved Weekly
    reports** whose scope touches this one ride along as `weekly_reports[]` — the
    human synthesis already written, for the author and the model to draw on. That
    was chosen over "weeklies only" (decision 2026-09-06): one provenance hop for
    every figure, no gap when a week was never generated, no ISO-week straddling a
    month end, and no justified weekly edit becoming a monthly "fact". Numerals in
    those weekly narratives do ground the monthly's prose; they are approved reports.

    Steps: 1 project + communities · 2 the activity reports · 3 grids and sums ·
    4 the weekly reports · 5 MON-02 prose sources + evidence.
    """

    template = "monthly"
    builder_version = "monthly.v2"
    steps_total = 5

    @staticmethod
    def build(requester: Any, *, project_id: str, period_start, period_end, scope: Optional[dict] = None, progress: Optional[ProgressFn] = None) -> dict:
        from monitoring.services import MonitoringFactsService
        from organization.services import OrganizationService
        from projects.services import CommunityService, ProjectService

        from .enums import ReportTemplate

        scope = scope or {}
        period_start, period_end = as_date(period_start), as_date(period_end)

        def step(n: int, label: str) -> None:
            if progress:
                progress(n, MonthlyFactsBuilder.steps_total, label)

        step(1, "Project, organization and communities in scope")
        project = (ProjectService.get_project(requester, project_id).get("data") or {}) if project_id else {}
        org = OrganizationService.get_profile(requester).get("data") or {}
        communities = CommunityService.list_communities(requester, project_id=project_id)
        community_rows = communities["data"] if communities["success"] else []

        core = _rollup_core(
            requester,
            project_id=project_id,
            period_start=period_start,
            period_end=period_end,
            scope=scope,
            community_rows=community_rows,
            step_digest=lambda: step(2, "Approved activity reports for the month"),
        )
        step(3, "Activities grid, performance and totals")
        participants, budget, activities = core["participants"], core["budget"], core["activities"]
        performance = [
            {"indicator": "Activities reported", "target": None, "achieved": activities["count"], "source": "activity_reports"},
            {"indicator": "Activities completed", "target": None, "achieved": activities["completed"], "source": "activity_reports"},
            {"indicator": "Participants reached", "target": None, "achieved": participants["total"], "source": "activity_reports"},
            {"indicator": "Participants — female", "target": None, "achieved": participants["by_sex"]["female"], "source": "activity_reports"},
            {"indicator": "Participants — male", "target": None, "achieved": participants["by_sex"]["male"], "source": "activity_reports"},
            {"indicator": "Participants with a special need", "target": None, "achieved": participants["special_need"], "source": "activity_reports"},
            {"indicator": "Amount budgeted (₦)", "target": None, "achieved": budget["amount_budgeted"], "source": "activity_reports"},
            {"indicator": "Amount spent (₦)", "target": None, "achieved": budget["amount_spent"], "source": "activity_reports"},
        ] + [{"indicator": row["activity"], "target": None, "achieved": row["participants"], "source": "activity_report"} for row in activities["rows"] if (row.get("activity") or "").strip()]

        step(4, "Approved weekly reports for the month")
        # Every approved weekly touching the month whose scope meets this one: a
        # project-wide weekly always does; a narrower one when its communities and
        # ours intersect. Project-scoped only (see `approved_reports_qs`).
        mine = {c["id"] for c in core["in_scope"]}
        weekly_qs = approved_reports_qs(requester, project_id=project_id, period_start=period_start, period_end=period_end, templates=[ReportTemplate.WEEKLY], scope={}, geo_scoped=False)
        related = [w for w in weekly_qs if not (w_ids := {c["id"] for c in resolve_scope_communities(community_rows, w.scope or {})}) or w_ids & mine or not mine]
        max_reports, section_chars, digest_chars = _digest_budget()
        weekly_entries, weekly_stats = digest_reports(weekly_qs.filter(id__in=[w.id for w in related]), max_reports=max_reports, section_chars=section_chars, digest_chars=digest_chars)

        step(5, "Community feedback, challenges and evidence")
        supervision = _narrow_supervision(MonitoringFactsService.supervision_facts(requester, project_id, period_start, period_end), core["in_scope"])
        notes = list(core["stats"]["notes"]) + [f"Weekly reports: {n}" for n in weekly_stats["notes"]]

        return {
            "template": MonthlyFactsBuilder.template,
            "builder_version": MonthlyFactsBuilder.builder_version,
            "scope": _scope_echo(scope, project_id, project, period_start, period_end, "project_month"),
            "organization": {"org_name": org.get("org_name", "")},
            "basic_info": {
                "program_name": project.get("name", ""),
                "reporting_month": period_start.strftime("%B %Y"),
                "location": _scope_place_name(scope, core["in_scope"]),
                "submission_date": None,  # manual: the author states when it was submitted
            },
            "sources": {**core["sources"], "weekly_report_count": len(weekly_entries), "weekly_reports_matched": weekly_stats["matched"], "weekly_reports_omitted": weekly_stats["omitted"]},
            "reports": core["entries"],
            "weekly_reports": weekly_entries,
            "activities": activities,
            "program_performance": {"rows": performance},
            "budget": budget,
            "participants": participants,
            "locations_covered": core["locations_covered"],
            "coverage": core["coverage"],
            "feedback": {"count": len(supervision["feedback"]), "rows": supervision["feedback"]},
            "challenges": {"count": len(supervision["challenges"]), "rows": supervision["challenges"]},
            "evidence": _evidence([], supervision["visits"]),
            "notes": {
                "truncated": {
                    "reports_omitted": core["stats"]["omitted"],
                    "sections_truncated": core["stats"]["sections_truncated"],
                    "chars_dropped": core["stats"]["chars_dropped"],
                    "weekly_reports_omitted": weekly_stats["omitted"],
                }
            },
            "meta": {"approved_only": True, "sources": ["rep05", "rep01", "mon02"], "notes": notes},
        }


# --------------------------------------------------------------------------- #
# REP-04 Handover (v1)
# --------------------------------------------------------------------------- #
class HandoverFactsBuilder:
    """REP-04 facts for a transition-phase handover (ADD-REP §2, REP-04).

    A handover closes a phase rather than reporting a window, so the deliverables
    grid is **not** period-filtered: dropping deliverables handed over before the
    stated period would be the one unforgivable omission in a closure document. The
    period still bounds the prose sources.

    The author-supplied columns (receiving institution, handover date, notes) have
    no platform source and are declared manual on the grid, exactly like REP-05's
    budget figures.

    Sources, in the order the progress bar reports them:
      1. project + organization profile
      2. MON-03 transition-tracker rows (MOB-18 roadmap seeds these)
      3. milestones and prose sources for the key-objectives narrative
    """

    template = "handover"
    builder_version = "handover.v1"
    steps_total = 3

    @staticmethod
    def build(requester: Any, *, project_id: str, period_start, period_end, scope: Optional[dict] = None, progress: Optional[ProgressFn] = None) -> dict:
        from monitoring.services import MonitoringFactsService
        from organization.services import OrganizationService
        from projects.services import CommunityService, ProjectService

        scope = scope or {}
        period_start, period_end = as_date(period_start), as_date(period_end)
        community_scope = str(scope["community"]) if scope.get("community") else None

        def step(n: int, label: str) -> None:
            if progress:
                progress(n, HandoverFactsBuilder.steps_total, label)

        step(1, "Project and organization profile")
        project = (ProjectService.get_project(requester, project_id).get("data") or {}) if project_id else {}
        org = OrganizationService.get_profile(requester).get("data") or {}
        communities = CommunityService.list_communities(requester, project_id=project_id)
        community_rows = communities["data"] if communities["success"] else []
        if community_scope:
            community_rows = [c for c in community_rows if c["id"] == community_scope]

        step(2, "Transition deliverables")
        deliverables = MonitoringFactsService.transition_deliverables(requester, project_id, community_id=community_scope)
        rows = [
            {
                "deliverable": row["deliverable"],
                "community_name": row["community_name"],
                "status": row["status"],
                "responsible_person": row["responsible"],
                # No platform record holds these — the author states them.
                "receiving_institution": None,
                "handover_date": None,
                "notes": row["follow_up_action"] or row["timeline"] or "",
            }
            for row in deliverables
        ]

        step(3, "Milestones and prose sources")
        supervision = MonitoringFactsService.supervision_facts(requester, project_id, period_start, period_end)
        if community_scope:
            supervision = _narrow_supervision(supervision, community_rows)

        completed = [row for row in deliverables if row["completed"]]
        return {
            "template": HandoverFactsBuilder.template,
            "builder_version": HandoverFactsBuilder.builder_version,
            "scope": {
                "project": str(project_id),
                "project_name": project.get("name", ""),
                "community": community_scope,
                "period_start": str(period_start),
                "period_end": str(period_end),
                "cadence": "handover",
            },
            "organization": {"org_name": org.get("org_name", "")},
            "basic_info": {
                "program_name": project.get("name", ""),
                "location": ", ".join(sorted(c["settlement_name"] for c in community_rows)),
                "handover_prepared": None,  # manual
            },
            "deliverables": {"count": len(rows), "completed_count": len(completed), "rows": rows},
            # The milestones the key-objectives prose is written from.
            "milestones": {"count": len(completed), "rows": [{"deliverable": r["deliverable"], "community_name": r["community_name"], "date": r["activity_date"]} for r in completed]},
            "challenges": {"count": len(supervision["challenges"]), "rows": supervision["challenges"]},
            "evidence": _evidence([], supervision["visits"]),
            "meta": {"approved_only": True, "sources": ["mon03", "mob18", "mon02"]},
        }


def _as_date_or_none(value):
    """A tracker row's free-text date column as a `date`, or None when blank or
    unparseable — the row columns are JSONB strings a user may leave empty."""
    if not str(value or "").strip():
        return None
    try:
        return as_date(value)
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
# Registry
# --------------------------------------------------------------------------- #
# template code → builder class exposing `builder_version`, `steps_total`, `build`.
# --------------------------------------------------------------------------- #
# Project Synthesis (v1, W-REP-011)
# --------------------------------------------------------------------------- #
def _plain(html: str, limit: int) -> str:
    """Rich text → one line of plain text, cut to `limit` characters with an ellipsis."""
    import re
    from html import unescape

    text = unescape(re.sub(r"<[^>]+>", " ", html or ""))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: max(0, limit - 1)].rstrip() + "…"


class SynthesisFactsBuilder:
    """Facts for a Project Synthesis Report (W-REP-011): a digest of the **approved
    field reports** in scope, plus the platform facts they cite.

    The digest is what makes the AI draft groundable: every figure a field officer
    justified sits in `reports[].figures`, every section they wrote in
    `reports[].sections`, each entry named by community and period so the model can
    attribute rather than merge. Budgeted (`SYNTHESIS_MAX_REPORTS`,
    `SYNTHESIS_SECTION_CHARS`, `SYNTHESIS_DIGEST_CHARS`) because a 7B model has a
    window, not a memory; what the budget dropped is written down in `notes`.

    Scope (the create-time filter): `templates[]`, `community`, `lga`, `state`,
    `submitted_by`. Approved-only by construction — a synthesis is an export-grade
    document and computes from the reviewed pool (§7.5).

    Steps: 1 project + organization · 2 the field reports · 3 the digest · 4 the
    platform facts for the period.
    """

    template = "project_synthesis"
    builder_version = "project_synthesis.v1"
    steps_total = 4

    @staticmethod
    def build(requester: Any, *, project_id: str, period_start, period_end, scope: Optional[dict] = None, progress: Optional[ProgressFn] = None) -> dict:
        from monitoring.services import MonitoringFactsService
        from organization.services import OrganizationService
        from projects.services import ProjectService

        scope = scope or {}
        period_start, period_end = as_date(period_start), as_date(period_end)

        def step(n: int, label: str) -> None:
            if progress:
                progress(n, SynthesisFactsBuilder.steps_total, label)

        step(1, "Project and organization profile")
        project = (ProjectService.get_project(requester, project_id).get("data") or {}) if project_id else {}
        org = OrganizationService.get_profile(requester).get("data") or {}

        step(2, "Approved field reports in scope")
        from .enums import ReportSource

        qs = approved_reports_qs(requester, project_id=project_id, period_start=period_start, period_end=period_end, templates=scope.get("templates") or [], scope=scope, sources=[ReportSource.FIELD])
        templates = [t for t in (scope.get("templates") or []) if t]
        total = qs.count()

        step(3, "Digest of the reports")
        max_reports, section_chars, digest_chars = _digest_budget()
        reports, stats = digest_reports(qs, max_reports=max_reports, section_chars=section_chars, digest_chars=digest_chars)
        omitted, sections_truncated, chars_dropped, notes = stats["omitted"], stats["sections_truncated"], stats["chars_dropped"], stats["notes"]

        step(4, "Platform facts for the period")
        attendance = MonitoringFactsService.attendance_facts(requester, project_id, period_start, period_end, community_id=scope.get("community"))
        supervision = MonitoringFactsService.supervision_facts(requester, project_id, period_start, period_end)
        activities = MonitoringFactsService.tracker_activities(requester, project_id, period_start, period_end)
        by_template = {}
        for entry in reports:
            by_template[entry["template"]] = by_template.get(entry["template"], 0) + 1

        return {
            "template": SynthesisFactsBuilder.template,
            "builder_version": SynthesisFactsBuilder.builder_version,
            "scope": {
                "project": str(project_id),
                "project_name": project.get("name", ""),
                "period_start": str(period_start),
                "period_end": str(period_end),
                "cadence": "synthesis",
                "templates": templates,
                "community": str(scope["community"]) if scope.get("community") else None,
                "lga": str(scope["lga"]) if scope.get("lga") else None,
                "state": str(scope["state"]) if scope.get("state") else None,
                "submitted_by": str(scope["submitted_by"]) if scope.get("submitted_by") else None,
            },
            "organization": {"org_name": org.get("org_name", "")},
            "basic_info": {"program_name": project.get("name", ""), "period": f"{period_start} – {period_end}"},
            "sources": {"report_count": len(reports), "reports_matched": total, "reports_omitted": omitted, "by_template": by_template},
            "reports": reports,
            "participants": {"total": attendance["total"], "by_sex": attendance["by_sex"], "special_need": attendance["special_need"], "session_count": attendance["session_count"]},
            "activities": {"count": len(activities), "rows": activities},
            "feedback": {"count": len(supervision["feedback"]), "rows": supervision["feedback"]},
            "challenges": {"count": len(supervision["challenges"]), "rows": supervision["challenges"]},
            "notes": {"truncated": {"reports_omitted": omitted, "sections_truncated": sections_truncated, "chars_dropped": chars_dropped}},
            "meta": {"approved_only": True, "sources": ["field_reports", "mon01", "mon02", "mon04"], "notes": notes},
        }


FACTS_BUILDERS: dict[str, Any] = {
    WeeklyFactsBuilder.template: WeeklyFactsBuilder,
    ActivityFactsBuilder.template: ActivityFactsBuilder,
    MonthlyFactsBuilder.template: MonthlyFactsBuilder,
    HandoverFactsBuilder.template: HandoverFactsBuilder,
    SynthesisFactsBuilder.template: SynthesisFactsBuilder,
}


def builder_for(template: str):
    return FACTS_BUILDERS.get(template)


def build_document(template: str, requester: Any, *, project_id, period_start, period_end, scope=None, progress: Optional[ProgressFn] = None) -> tuple[dict, str]:
    """Run a template's builder. Raises KeyError for an unregistered template —
    `ReportService` refuses to create such an instance in the first place."""
    builder = FACTS_BUILDERS[template]
    document = builder.build(requester, project_id=str(project_id), period_start=period_start, period_end=period_end, scope=scope, progress=progress)
    return document, builder.builder_version
