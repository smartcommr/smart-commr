"""
Field reports become Reports Studio instances the moment they land (W-REP-008).

`rep01_weekly`, `rep02_monthly` and `rep05_activity` ride the ordinary sync batch
like any other tool, but nobody reviews them in the generic queue: their prose is
compared with the platform's facts, edited, commented on and approved in the
Studio, exactly as a web-authored report is. So the workflow layer hands each
accepted record to `ingest_field_report` *inside the record's savepoint*, and this
module turns the worker's payload into a `ReportInstance(source=field)`:

  * prose answers → `sections`, marked `field_authored` and keeping the text as it
    arrived (`submitted_text`), so a reviewer's edit is always comparable;
  * header figures the worker typed (budget, GESI counts, status, location) →
    `prefill_overrides`, with an automatic justification naming the record — they
    are the worker's assertions against the platform's deterministic values, which
    is precisely what an override is (W-REP-005);
  * the worker's own grid rows → `field_grids`;
  * the activity anchor (Action Plan row / Road Map row / unplanned) → `scope`.

The submission itself stays `synced`. Its state only ever mirrors the report's
(sync contract §7.12): the Studio claims it on the first edit or comment and
approves it with the report — see `ReportService`.

Everything here runs before the batch transaction commits, so the facts build is
dispatched with `transaction.on_commit` — a worker dequeuing earlier would not find
the row.
"""

import calendar
import datetime as dt
import logging
from html import escape
from typing import Any, Optional

from django.db import transaction

from audit.services import AuditService, AuditVerb
from common import events
from workflow.services import register_ingest_handler, register_surface_owner

from . import templates_registry
from .enums import ReportSource, ReportState, ReportTemplate
from .models import ReportInstance

logger = logging.getLogger(__name__)

SURFACE = "reporting"
FIELD_TOOLS: dict[str, str] = {
    "rep01_weekly": ReportTemplate.WEEKLY,
    "rep02_monthly": ReportTemplate.MONTHLY,
    "rep05_activity": ReportTemplate.ACTIVITY,
}
# Reason codes the handset sees on the mirrored submission (§7.12).
REASON_CLAIMED = "CLAIMED_IN_REPORTS_STUDIO"
REASON_APPROVED = "APPROVED_IN_REPORTS_STUDIO"

_REPORT_ENTITY = "reporting.ReportInstance"


def register_reporting_handlers() -> None:
    """Called from `ReportingConfig.ready()`."""
    for code in FIELD_TOOLS:
        register_ingest_handler(code, ingest_field_report)
        register_surface_owner(code, SURFACE)
    events.subscribe("community.materialized", _on_community_materialized)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _refuse(message: str, error_code: str = "VALIDATION_ERROR", path: str = "") -> dict:
    return {"success": False, "message": message, "error_code": error_code, "data": {"path": path}}


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _prose(value: Any) -> str:
    """A worker's plain text as the editor's rich text: one `<p>` per paragraph,
    HTML-escaped. Nothing else — the post-check reads numerals through markup."""
    text = _text(value)
    if not text:
        return ""
    paragraphs = [p.strip() for p in text.replace("\r\n", "\n").split("\n") if p.strip()]
    # quote=False: `&#x27;` for an apostrophe would read as the numeral 27 to the
    # numeric post-check; inside a text node the quotes need no escaping.
    return "".join(f"<p>{escape(p, quote=False)}</p>" for p in paragraphs)


def _iso_date(value: Any) -> Optional[dt.date]:
    text = _text(value)
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text[:10])
    except ValueError:
        return None


def _month_bounds(value: Any) -> Optional[tuple]:
    """`YYYY-MM` → (first day, last day)."""
    text = _text(value)
    try:
        year, month = int(text[:4]), int(text[5:7])
        last = calendar.monthrange(year, month)[1]
        return dt.date(year, month, 1), dt.date(year, month, last)
    except (ValueError, IndexError):
        return None


def _captured_at(submission) -> dt.datetime:
    """`captured_at` as a datetime. Inside the ingest savepoint the row still holds
    the raw value the batch carried (a string), so both shapes must be accepted."""
    value = submission.captured_at or submission.created_at
    if isinstance(value, dt.datetime):
        return value
    text = _text(value).replace("Z", "+00:00")
    try:
        return dt.datetime.fromisoformat(text)
    except ValueError:
        return submission.created_at


def _actor_name(user) -> str:
    if user is None:
        return ""
    return (getattr(user, "get_full_name", lambda: "")() or getattr(user, "email", "") or "").strip()


def _split_list(value: Any) -> list:
    text = _text(value).replace("\n", ",").replace(";", ",")
    return [part.strip() for part in text.split(",") if part.strip()]


def _int_or_none(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class _Mapped:
    """What one payload turns into, before the row exists."""

    def __init__(self) -> None:
        self.period_start: Optional[dt.date] = None
        self.period_end: Optional[dt.date] = None
        self.scope: dict = {}
        self.sections: dict[str, str] = {}
        self.overrides: list[tuple[str, Any]] = []
        self.field_grids: dict = {}
        self.title = ""
        self.prepared_by = ""


def _grid_rows(value: Any, columns: tuple) -> list:
    """Only the declared columns, only object rows, blanks dropped — the grid is the
    worker's, but its shape is the template's."""
    rows = []
    for raw in value if isinstance(value, list) else []:
        if not isinstance(raw, dict):
            continue
        row = {c.key: raw.get(c.key) for c in columns if raw.get(c.key) not in (None, "")}
        if row:
            rows.append(row)
    return rows


# --------------------------------------------------------------------------- #
# per-template mapping (the contract mobile implements; pinned by the golden
# fixtures under tests/golden/field_reports/)
# --------------------------------------------------------------------------- #
def _map_weekly(submission, payload: dict, spec) -> tuple:
    m = _Mapped()
    period = payload.get("period") or {}
    start, end = _iso_date(period.get("start")), _iso_date(period.get("end"))
    if not start or not end:
        return None, _refuse("The weekly report needs the week it covers.", path="period")
    if end < start:
        return None, _refuse("The week ends before it starts.", path="period")
    m.period_start, m.period_end = start, end
    for key in ("summary_of_activities", "planned_target", "target_achieved", "community_feedback", "successes", "challenges", "recommendations_next_week"):
        m.sections[key] = _prose(payload.get(key))
    m.sections["means_of_verification"] = _prose(payload.get("mov"))
    locations = _split_list(payload.get("locations_covered"))
    if locations:
        m.overrides.append(("locations_covered.names", locations))
    m.title = f"Weekly report · week of {start.isoformat()}"
    return m, None


def _map_monthly(submission, payload: dict, spec) -> tuple:
    m = _Mapped()
    info = payload.get("basic_info") or {}
    bounds = _month_bounds(info.get("reporting_month"))
    if not bounds:
        return None, _refuse("The monthly report needs the month it covers (YYYY-MM).", path="basic_info.reporting_month")
    m.period_start, m.period_end = bounds
    for key in ("introduction", "outcomes", "challenges", "lessons_learned", "recommendations_next_steps", "photos_materials"):
        m.sections[key] = _prose(payload.get(key))
    m.sections["program_performance"] = _prose(payload.get("program_performance_notes"))
    if _text(info.get("location")):
        m.overrides.append(("basic_info.location", _text(info.get("location"))))
    m.overrides.append(("basic_info.submission_date", _captured_at(submission).date().isoformat()))
    name, role = _text(info.get("prepared_by_name")), _text(info.get("prepared_by_role"))
    m.prepared_by = f"{name} ({role})" if name and role else (name or role)
    for grid in spec.field_grids:
        raw = payload.get(grid.key)
        if grid.key == "sign_off" and isinstance(raw, dict):
            raw = [raw]
        rows = _grid_rows(raw, grid.columns)
        if rows:
            m.field_grids[grid.key] = rows
    m.title = f"Monthly report · {_text(info.get('reporting_month'))}"
    return m, None


_SOURCE_ANCHOR = {"action_plan": "tracker_row", "transition_roadmap": "transition_row"}


def _map_activity(submission, payload: dict, spec) -> tuple:
    from monitoring.services import MonitoringFactsService

    m = _Mapped()
    if not submission.community_id and not _text(payload.get("community")):
        return None, _refuse("An activity report needs the community the activity happened in.", path="community")
    kind = _text(payload.get("activity_source_kind")) or "unplanned"
    title = _text(payload.get("activity_title"))
    if not title:
        return None, _refuse("An activity report needs the activity's title.", path="activity_title")
    anchor = _SOURCE_ANCHOR.get(kind)
    if anchor:
        row_id = _text(payload.get("activity_source_id"))
        if not row_id:
            return None, _refuse("Pick the plan row this activity reports on, or mark the activity as unplanned.", path="activity_source_id")
        lookup = MonitoringFactsService.tracker_row if anchor == "tracker_row" else MonitoringFactsService.transition_row
        row = lookup(submission.created_by, str(submission.project_id), row_id) if submission.project_id else None
        if not row:
            return None, _refuse("That plan row was not found on this project. Sync the plan and pick it again, or mark the activity as unplanned.", "NOT_FOUND", path="activity_source_id")
        m.scope[anchor] = row_id
        if not submission.community_id and row.get("community"):
            m.scope["community"] = row["community"]
    else:
        m.scope["activity_title"] = title
    m.scope["activity_source"] = kind
    m.scope["activity_title_reported"] = title
    start, end = _iso_date(payload.get("start_date")), _iso_date(payload.get("end_date"))
    if start:
        m.scope["start_date"] = start.isoformat()
    if end:
        m.scope["end_date"] = end.isoformat()
    status = _text(payload.get("activity_status"))
    if status:
        m.scope["status"] = status
        m.overrides.append(("header.status", status))
    rp = payload.get("reporting_period") or {}
    rp_start, rp_end = _iso_date(rp.get("start")), _iso_date(rp.get("end"))
    if rp_start or rp_end:
        lo, hi = rp_start or rp_end, rp_end or rp_start
    elif start or end:
        lo, hi = start or end, end or start
    else:
        lo = hi = _captured_at(submission).date()
    m.period_start, m.period_end = min(lo, hi), max(lo, hi)

    for key in ("intro_overview", "activity_brief", "results_accomplishments", "challenges_mitigation", "lessons_recommendations", "unintended_outcomes"):
        m.sections[key] = _prose(payload.get(key))
    for field in ("amount_budgeted", "amount_spent"):
        value = _int_or_none(payload.get(field))
        if value is not None:
            m.overrides.append((f"budget.{field}", value))
    gesi = payload.get("gesi") or {}
    matrix = {
        "gesi.matrix.non_disability.male": gesi.get("non_disability_male"),
        "gesi.matrix.non_disability.female": gesi.get("non_disability_female"),
        "gesi.matrix.disability.male": gesi.get("disability_male"),
        "gesi.matrix.disability.female": gesi.get("disability_female"),
    }
    counts = {path: _int_or_none(v) for path, v in matrix.items()}
    for path, value in counts.items():
        if value is not None:
            m.overrides.append((path, value))
    known = [v for v in counts.values() if v is not None]
    if known:
        # The device-computed total is re-derived here (never trusted as truth).
        m.overrides.append(("gesi.total", sum(known)))
    for grid in spec.field_grids:
        rows = _grid_rows(payload.get(grid.key), grid.columns)
        if rows:
            m.field_grids[grid.key] = rows
    m.title = title
    return m, None


_MAPPERS = {ReportTemplate.WEEKLY: _map_weekly, ReportTemplate.MONTHLY: _map_monthly, ReportTemplate.ACTIVITY: _map_activity}


# --------------------------------------------------------------------------- #
# the handler
# --------------------------------------------------------------------------- #
def ingest_field_report(submission) -> dict:
    """`_INGEST_HANDLERS` entry: build the Studio instance for one accepted record,
    or refuse the record. Runs inside the workflow savepoint."""
    from .services import ReportService, _validate_prefill_value

    template = FIELD_TOOLS.get(submission.tool_code)
    spec = templates_registry.spec(template) if template else None
    if spec is None:
        return _refuse(f"{submission.tool_code} is not a field report tool.")
    if not submission.project_id:
        return _refuse("A field report needs the project it was filed for.", path="project")

    payload = submission.payload or {}
    mapped, error = _MAPPERS[template](submission, payload, spec)
    if error:
        return error

    actor = submission.created_by
    scope = dict(mapped.scope)
    if submission.community_id:
        scope["community"] = str(submission.community_id)
    elif _text(payload.get("community")) and not scope.get("community"):
        # A community this instance has not materialized yet (sync contract §7.9):
        # keep the handset's name for it and link when it arrives.
        scope["community_client_uuid"] = _text(payload.get("community"))
        scope["community_pending"] = True

    sections = templates_registry.blank_sections(spec)
    for key, html in mapped.sections.items():
        if key in sections and html:
            sections[key].update({"text": html, "field_authored": True, "submitted_text": html})

    overrides = []
    stamp = _captured_at(submission).isoformat()
    for path, value in mapped.overrides:
        element = spec.prefill_element(path)
        if element is None:
            logger.warning("field report %s: no prefill element for %s", submission.id, path)
            continue
        invalid = _validate_prefill_value(element, value)
        if invalid:
            return _refuse(invalid.get("message", f"'{path}' is not valid."), path=path)
        overrides.append(
            {
                "path": path,
                "deterministic_value": None,
                "edited_value": value,
                # The worker's figure is an assertion against the platform's; naming the
                # record is the justification a justified override carries (W-REP-005).
                "justification": f"Reported from the field ({submission.tool_code}, {submission.client_uuid})." if element.justify and not element.manual else "",
                "actor": str(actor.pk) if getattr(actor, "pk", None) else None,
                "actor_name": _actor_name(actor),
                "at": stamp,
            }
        )
    overrides.sort(key=lambda o: o["path"])

    report = ReportInstance.objects.create(
        template=template,
        project_id=submission.project_id,
        community_id=submission.community_id or (scope.get("community") if not scope.get("community_pending") else None),
        period_start=mapped.period_start,
        period_end=mapped.period_end,
        scope=scope,
        state=ReportState.IN_REVIEW,
        source=ReportSource.FIELD,
        title=mapped.title[:255],
        prepared_by=(mapped.prepared_by or _actor_name(actor))[:255],
        sections=sections,
        prefill_overrides=overrides,
        field_grids=mapped.field_grids,
        submission_id=submission.id,
        submitted_by=actor if getattr(actor, "pk", None) else None,
        created_by=actor if getattr(actor, "pk", None) else None,
    )
    AuditService.record(
        actor=actor,
        verb=AuditVerb.CREATE,
        entity_type=_REPORT_ENTITY,
        entity_id=report.id,
        metadata={"source": "field", "template": template, "tool": submission.tool_code, "submission": str(submission.id), "client_uuid": str(submission.client_uuid)},
    )

    if submission.supersedes_id:
        _retire_report_of(submission.supersedes_id, replacement=report, actor=actor)

    # The batch has not committed: dispatch once it has, or the worker finds nothing.
    transaction.on_commit(lambda: ReportService._enqueue_facts_build(report))
    # A field report lands straight in review — approvers are told (phase 56).
    events.publish("report.submitted", {"report": str(report.id), "source": "field", "actor": str(actor.pk) if getattr(actor, "pk", None) else None})
    return {"success": True, "data": {"report": str(report.id)}}


def _retire_report_of(old_submission_id, *, replacement: ReportInstance, actor) -> None:
    """A correction (§7.6) retires the report of the record it replaces — only while
    that report is still unapproved, which `_resolve_supersede_target` already
    guarantees; the check here is belt and braces."""
    old = ReportInstance.objects.filter(submission_id=old_submission_id).first()
    if old is None:
        return
    if old.state == ReportState.APPROVED:
        logger.warning("field report %s superseded an approved report %s; left untouched", replacement.id, old.id)
        return
    old.state = ReportState.SUPERSEDED
    old.superseded_by_id = replacement.id
    old.save(update_fields=["state", "superseded_by_id", "updated_at"])
    replacement.scope = {**replacement.scope, "supersedes_report": str(old.id)}
    replacement.save(update_fields=["scope", "updated_at"])
    AuditService.record(actor=actor, verb=AuditVerb.UPDATE, entity_type=_REPORT_ENTITY, entity_id=old.id, metadata={"to": ReportState.SUPERSEDED, "superseded_by": str(replacement.id)})


def _on_community_materialized(payload: dict) -> None:
    """`community.materialized` subscriber: link the reports that named this
    community before it existed, then rebuild their facts (the GESI block had
    nowhere to look until now). `publish` swallows anything raised here."""
    from .services import ReportService

    client_uuid = payload.get("source_client_uuid")
    community_id = payload.get("community")
    if not client_uuid or not community_id:
        return
    pending = list(ReportInstance.objects.filter(community__isnull=True, scope__community_client_uuid=str(client_uuid)))
    for report in pending:
        scope = {k: v for k, v in (report.scope or {}).items() if k != "community_pending"}
        scope["community"] = str(community_id)
        ReportInstance.objects.filter(pk=report.pk).update(community_id=community_id, scope=scope)
        report.refresh_from_db()
        transaction.on_commit(lambda r=report: ReportService._enqueue_facts_build(r))
    if pending:
        logger.info("Linked %s field report(s) to community %s", len(pending), community_id)
