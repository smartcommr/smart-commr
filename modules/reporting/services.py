"""
Reporting service layer — the module's public interface (W-BE-001).

ExportService renders branded PDFs (W-SYS-030) and tabular CSV/XLSX exports
(W-SYS-031). Tabular exports honour the caller's filters and geo scope; a list
under the row threshold renders inline, a larger one runs in a Celery task that
stores the file to MinIO and exposes a polled download link. As the top layer,
reporting imports lower modules' services to build each resource's rows;
WeasyPrint/openpyxl are imported lazily.

DashboardService composes the aggregate widgets; ReportService owns the narrative
lifecycle and the official pool; PaymentService owns REP-03, the one financial-PII
tool — role-gated, masked outside the role, and audited on every view and export.
"""

import base64
import csv
import io
import logging
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count
from django.template.loader import render_to_string

from ai_gateway.enums import DraftStatus
from ai_gateway.services import AIGatewayService, draft_enabled
from audit.services import AuditService, AuditVerb
from common import events
from common.mixins import uuid7
from identity.enums import Permission
from identity.services import authorize, can_see_project, project_forbidden, scope_queryset, scope_to_projects
from media_svc.services import MediaService
from monitoring.enums import ActivitySource
from organization.services import OrganizationService, ToRService

from . import numeric_check, payment_extracts
from .enums import (
    PAYMENT_EXTRACT_COLUMNS,
    PAYMENT_EXTRACT_HEADER_FIELDS,
    REASON_CLAIMED_IN_PAYMENTS,
    REASON_FINALIZED_IN_PAYMENTS,
    REASON_PAYEES_NOT_ON_ATTENDANCE,
    ExportFormat,
    ExportStatus,
    FactsState,
    PaymentExtractFlagCode,
    PaymentExtractPageState,
    PaymentExtractState,
    PaymentSheetSource,
    PaymentSheetStatus,
    ReportSource,
    ReportState,
    ReportTemplate,
)
from .facts import dig
from .models import ActivityPhoto, ExportJob, PaymentExtract, PaymentExtractPage, PaymentRow, PaymentSheet, ReportComment, ReportFacts, ReportInstance

logger = logging.getLogger(__name__)

_CONTENT_TYPE = {
    ExportFormat.CSV: "text/csv",
    ExportFormat.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ExportFormat.DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ExportFormat.ZIP: "application/zip",
}


def _plain_text(html: str) -> str:
    """Rich text → plain paragraphs separated by blank lines (for the enhancement brief)."""
    import re
    from html import unescape

    text = re.sub(r"</p>|<br\s*/?>", "\n\n", html or "", flags=re.I)
    text = unescape(re.sub(r"<[^>]+>", "", text))
    return "\n\n".join(p.strip() for p in text.split("\n\n") if p.strip())


def _prose_html(text: str) -> str:
    """A model's plain paragraphs as the editor's rich text; the guardrail's `NONE`
    is an empty section; text that already carries markup is kept as it is."""
    from html import escape

    text = (text or "").strip()
    if not text or text.upper() == "NONE":
        return ""
    if text.startswith("<"):
        return text
    blocks = [b.strip() for b in text.replace("\r\n", "\n").split("\n\n") if b.strip()] or [text]
    # quote=False: an apostrophe as `&#x27;` would read as the numeral 27 to the
    # post-check, and a text node needs no quote escaping anyway.
    return "".join(f"<p>{escape(b, quote=False)}</p>" for b in blocks)


def _safe_slug(name: str, fallback: str) -> str:
    slug = "".join(c for c in (name or "") if c.isalnum() or c in " -_").strip().replace(" ", "-")
    return slug or fallback


def _report_filename(report: ReportInstance, spec, variant: str = "official") -> str:
    """`<template>_<community-or-project>_<period_start>_<submitter>[_enhanced]` —
    what a reader of a zip of forty reports needs to find one without opening it."""
    who = (_actor_name(report.submitted_by) if report.submitted_by_id else report.prepared_by) or ""
    where = report.community.settlement_name if report.community_id else (report.project.name if report.project_id else "")
    parts = [report.template, where, str(report.period_start), who]
    if variant == "enhanced":
        parts.append("enhanced")
    return _safe_slug("_".join(p.replace(" ", "-") for p in parts if p), f"{report.template}-report")


def _org_logo_bytes(org: dict) -> Optional[bytes]:
    """The organization's logo, once, for embedding in a Word document — or None.
    The PDF path lets WeasyPrint fetch `logo_url` itself; Word cannot, so the bytes
    are read through the media seam here and shared across a whole bundle."""
    media_id = (org or {}).get("logo_media_id")
    if not media_id:
        return None
    try:
        return MediaService.read_bytes(media_id)
    except Exception:  # noqa: BLE001 — a missing logo is a plain letterhead, not a failed export
        logger.warning("Organization logo %s could not be read for the Word export", media_id)
        return None


def _weasy_pdf(html: str) -> Optional[bytes]:
    try:
        from weasyprint import HTML

        return HTML(string=html).write_pdf()
    except Exception:  # noqa: BLE001
        logger.exception("WeasyPrint failed to render PDF")
        return None


def _report_docx(ctx: dict) -> Optional[bytes]:
    """Render a narrative report to .docx, or None (the `_profile_docx` contract)."""
    try:
        from .report_render import build_report_docx

        return build_report_docx(ctx)
    except Exception:  # noqa: BLE001
        logger.exception("python-docx failed to render the report")
        return None


def _profile_docx(ctx: dict) -> Optional[bytes]:
    """Render a community profile to .docx, or None if that cannot be done here.

    The mirror of `_weasy_pdf`, and for the same reason: a renderer that is missing
    or throws should answer with a sentence the caller can act on, not a traceback.
    The two formats share no renderer — python-docx being absent says nothing about
    WeasyPrint — so each degrades on its own.
    """
    try:
        from .profile_render import build_community_profile_docx

        return build_community_profile_docx(ctx)
    except Exception:  # noqa: BLE001
        logger.exception("python-docx failed to render the community profile")
        return None


def _authenticated(user: Any) -> bool:
    return user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_active", False)


# resource → {"count": fn(user, filters)->int, "rows": fn(user, filters)->(headers, rows),
#             "permissions": (code, …) — any-of gate, when the resource needs one}
_RESOURCES: dict[str, dict[str, Any]] = {}


def _resources() -> dict[str, dict[str, Any]]:
    if not _RESOURCES:
        from functools import partial

        from mobilization.services import PlanService, ProblemAnalysisService, ResourceService, ScreeningService, StakeholderService
        from projects.services import CommunityService

        _RESOURCES["communities"] = {"count": CommunityService.export_count, "rows": CommunityService.export_rows}
        _RESOURCES["resources"] = {"count": ResourceService.export_count, "rows": ResourceService.export_rows}
        _RESOURCES["screenings"] = {"count": ScreeningService.export_count, "rows": ScreeningService.export_rows}
        _RESOURCES["stakeholders"] = {"count": StakeholderService.export_count, "rows": StakeholderService.export_rows}
        _RESOURCES["problem-analysis"] = {"count": ProblemAnalysisService.export_count, "rows": ProblemAnalysisService.export_rows}
        # Web-owned plan grids → tabular (XLSX/CSV) export, one resource key per tool.
        _PLAN_EXPORTS = (
            ("action-plan", "action"),
            ("resource-mobilization-plan", "resource_mobilization"),
            ("advocacy-plan", "advocacy"),
            ("deployment-plan", "deployment"),
            ("comms-plan", "comms"),
            ("transition-roadmap", "transition"),
            ("sustainability-plan", "sustainability"),
        )
        for key, kind in _PLAN_EXPORTS:
            _RESOURCES[key] = {"count": partial(PlanService.export_count, kind=kind), "rows": partial(PlanService.export_rows, kind=kind)}
        # The official pool's export menu (approved instances only, see `_export_qs`).
        # Unlike the registers above, this one is permission-gated: the pool is the
        # Reporting component's own surface, not a general list view.
        _RESOURCES["reports"] = {
            "count": ReportService.export_count,
            "rows": ReportService.export_rows,
            "permissions": (Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS),
        }
        # W-REP-010: the Field Reports view's "download as Word" — a zip of one .docx
        # per **approved** report in the selection or the filter. A `bundle` resource
        # renders bytes itself; `count` is what the async threshold and the audit read.
        _RESOURCES["field-reports"] = {
            "count": ReportService.bundle_count,
            "summary": ReportService.bundle_summary,
            "bundle": ReportService.build_field_report_bundle,
            "formats": (ExportFormat.ZIP,),
            "async_threshold": lambda: settings.EXPORT_ASYNC_BUNDLE_THRESHOLD,
            "permissions": (Permission.MANAGE_REPORTS,),
        }
    return _RESOURCES


def _render(fmt: str, headers: list[str], rows: list[dict]) -> bytes:
    if fmt == ExportFormat.XLSX:
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.append(headers)
        for row in rows:
            ws.append([row.get(h, "") for h in headers])
        bio = io.BytesIO()
        wb.save(bio)
        return bio.getvalue()

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=headers, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8")


def _run_export(job: ExportJob, requester) -> None:
    """Materialise, render, and store an export; flips the job to done/failed."""
    try:
        job.status = ExportStatus.PROCESSING
        job.save(update_fields=["status", "updated_at"])
        spec = _resources()[job.resource]
        if "bundle" in spec:
            data, meta = spec["bundle"](requester, job.filters)
            row_count = int(meta.get("included", 0))
            job.meta = meta
        else:
            headers, rows = spec["rows"](requester, job.filters)
            data = _render(job.export_format, headers, rows)
            row_count = len(rows)
        key = f"exports/{job.id}.{job.export_format}"
        MediaService.put_bytes(key, data, _CONTENT_TYPE.get(job.export_format, "application/octet-stream"))
        job.download_key = key
        job.row_count = row_count
        job.status = ExportStatus.DONE
        job.save(update_fields=["download_key", "row_count", "status", "meta", "updated_at"])
    except Exception as exc:  # noqa: BLE001
        logger.exception("Export job %s failed", job.id)
        job.status = ExportStatus.FAILED
        job.error = str(exc)[:500]
        job.save(update_fields=["status", "error", "updated_at"])


class ExportService:
    # -- ToR PDF (W-SYS-030) ------------------------------------------------ #
    @staticmethod
    def render_tor_pdf(requester: Any, ip=None) -> dict:
        """Render the active ToR to a branded PDF (org letterhead + logo). W-MOB01-030."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        org = OrganizationService.get_profile(requester)["data"]
        if not org["org_name"]:
            return {"success": False, "message": "Set up the organization before exporting.", "error_code": "VALIDATION_ERROR"}
        tor = ToRService.get_active(requester)["data"]

        html = render_to_string("reporting/tor.html", {"org": org, "tor": tor})
        try:
            from weasyprint import HTML

            pdf_bytes = HTML(string=html).write_pdf()
        except Exception:  # noqa: BLE001
            logger.exception("WeasyPrint failed to render ToR PDF")
            return {"success": False, "message": "PDF rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}

        AuditService.record(actor=requester, verb=AuditVerb.EXPORT, entity_type="organization.ToRDocument", entity_id=tor.get("id") or "", metadata={"format": "pdf", "resource": "tor"}, ip=ip)
        safe = "".join(c for c in org["org_name"] if c.isalnum() or c in " -_").strip().replace(" ", "-") or "organization"
        return {"success": True, "message": "ToR PDF rendered.", "data": {"pdf": pdf_bytes, "filename": f"ToR-{safe}.pdf"}}

    # -- Stakeholder matrix JPEG/PDF (W-SYS-032 / MOB-06) ------------------- #
    @staticmethod
    def render_stakeholder_matrix(requester: Any, community_id: Any, fmt: str = "json", ip=None) -> dict:
        """Matrix as JSON (buckets), JPEG (Pillow raster) or PDF (raster embedded).

        Data + geo scope come from mobilization's QuadrantService; only approved
        stakeholders are ever materialised into the register it reads, so the
        plotted set honours the review gate (architecture §7.5).
        """
        from mobilization.services import QuadrantService

        matrix = QuadrantService.get_matrix(requester, community_id)
        if not matrix["success"]:
            return matrix
        payload = matrix["data"]

        fmt = (fmt or "json").lower()
        if fmt == "json":
            return {"success": True, "message": "Stakeholder matrix.", "data": payload}
        if fmt not in (ExportFormat.JPEG, ExportFormat.PDF, "jpg"):
            return {"success": False, "message": "Unsupported matrix format.", "error_code": "VALIDATION_ERROR"}

        community_name = ExportService._community_name(requester, community_id)
        title = "Stakeholder Influence–Interest Matrix"
        from .matrix_render import render_png

        try:
            png = render_png(payload, f"{title} — {community_name}" if community_name else title)
        except Exception:  # noqa: BLE001
            logger.exception("Matrix rasterisation failed for community %s", community_id)
            return {"success": False, "message": "Matrix rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}

        slug = _safe_slug(community_name, "community")
        AuditService.record(actor=requester, verb=AuditVerb.EXPORT, entity_type="mobilization.StakeholderMatrix", entity_id=str(community_id), metadata={"format": fmt}, ip=ip)

        if fmt in (ExportFormat.JPEG, "jpg"):
            from .matrix_render import png_to_jpeg

            return {"success": True, "message": "Matrix JPEG rendered.", "data": {"bytes": png_to_jpeg(png), "content_type": "image/jpeg", "filename": f"stakeholder-matrix-{slug}.jpg"}}

        # PDF: embed the identical raster so it matches the JPEG exactly.
        org = OrganizationService.get_profile(requester)["data"]
        data_uri = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        html = render_to_string("reporting/matrix.html", {"org": org, "community_name": community_name, "title": title, "image": data_uri, "count": payload.get("stakeholder_count", 0)})
        pdf = _weasy_pdf(html)
        if pdf is None:
            return {"success": False, "message": "PDF rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        return {"success": True, "message": "Matrix PDF rendered.", "data": {"bytes": pdf, "content_type": "application/pdf", "filename": f"stakeholder-matrix-{slug}.pdf"}}

    # -- Influence–Interest analysis report PDF (W-MOB05-030) --------------- #
    @staticmethod
    def render_stakeholder_report(requester: Any, community_id: Any, ip=None) -> dict:
        from mobilization.enums import EngagementStrategy, Level
        from mobilization.services import QuadrantService, StakeholderService

        listed = StakeholderService.list_stakeholders(requester, community_id)
        if not listed["success"]:
            return listed
        stakeholders = listed["data"]
        matrix = QuadrantService.matrix_payload(community_id)
        community_name = ExportService._community_name(requester, community_id)
        org = OrganizationService.get_profile(requester)["data"]

        level_label = dict(Level.choices)
        strategy_label = dict(EngagementStrategy.choices)
        for s in stakeholders:  # enrich codes → display labels for the template
            s["influence_label"] = level_label.get(s["influence_level"], s["influence_level"])
            s["interest_label"] = level_label.get(s["interest_level"], s["interest_level"])
            s["engagement_labels"] = ", ".join(strategy_label.get(c, c) for c in (s.get("engagement_strategy") or [])) or "—"

        groups = [
            {"key": q["key"], "label": q["label"], "prompt": QuadrantService.reason_prompt(q["key"]), "rows": [s for s in stakeholders if s["quadrant"] == q["key"]]} for q in matrix["quadrants"]
        ]
        html = render_to_string(
            "reporting/stakeholder_report.html",
            {"org": org, "community_name": community_name, "groups": groups, "total": len(stakeholders)},
        )
        pdf = _weasy_pdf(html)
        if pdf is None:
            return {"success": False, "message": "PDF rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        AuditService.record(
            actor=requester, verb=AuditVerb.EXPORT, entity_type="mobilization.Stakeholder", entity_id=str(community_id), metadata={"format": "pdf", "report": "influence-interest"}, ip=ip
        )  # noqa: E501
        slug = _safe_slug(community_name, "community")
        return {"success": True, "message": "Stakeholder report rendered.", "data": {"bytes": pdf, "content_type": "application/pdf", "filename": f"stakeholder-analysis-{slug}.pdf"}}

    # -- Screening detail PDF (W-MOB02-030) --------------------------------- #
    @staticmethod
    def render_screening_pdf(requester: Any, screening_id: Any, ip=None) -> dict:
        from mobilization.enums import Application, CoreSkill, ExperienceBand, ITSkill, Language, Qualification, Training
        from mobilization.services import ScreeningService

        result = ScreeningService.get_screening(requester, screening_id)
        if not result["success"]:
            return result
        s = result["data"]
        org = OrganizationService.get_profile(requester)["data"]

        def labels(codes, choices):
            m = dict(choices)
            return [m.get(c, c) for c in (codes or [])]

        sections = [
            ("Qualifications", labels(s.get("qualifications"), Qualification.choices)),
            ("Trainings attended", labels(s.get("trainings"), Training.choices)),
            ("Languages", labels(s.get("languages"), Language.choices)),
            ("Core skills", labels(s.get("core_skills"), CoreSkill.choices)),
            ("IT skills", labels(s.get("it_skills"), ITSkill.choices)),
            ("Applications", labels(s.get("applications"), Application.choices)),
        ]
        from refdata.services import option_labels

        disciplines = option_labels(["disciplines"]).get("disciplines", {})
        discipline_label = disciplines.get(s.get("discipline"), s.get("discipline") or "—")
        html = render_to_string(
            "reporting/screening.html",
            {
                "org": org,
                "s": s,
                "sections": sections,
                "discipline_label": discipline_label,
                "experience_label": dict(ExperienceBand.choices).get(s.get("experience_band"), s.get("experience_band") or "—"),
            },
        )
        pdf = _weasy_pdf(html)
        if pdf is None:
            return {"success": False, "message": "PDF rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        AuditService.record(actor=requester, verb=AuditVerb.EXPORT, entity_type="mobilization.MobilizerScreening", entity_id=str(screening_id), metadata={"format": "pdf"}, ip=ip)
        filename = f"screening-{_safe_slug(s.get('name', ''), 'mobilizer')}.pdf"
        return {"success": True, "message": "Screening PDF rendered.", "data": {"bytes": pdf, "content_type": "application/pdf", "filename": filename}}

    # -- Needs Assessment detail PDF (W-MOB09-030) -------------------------- #
    @staticmethod
    def render_needs_assessment_pdf(requester: Any, assessment_id: Any, ip=None) -> dict:
        from mobilization.enums import Sector
        from mobilization.services import NeedsAssessmentService

        result = NeedsAssessmentService.get_assessment(requester, assessment_id)
        if not result["success"]:
            return result
        a = result["data"]
        org = OrganizationService.get_profile(requester)["data"]
        community_name = ExportService._community_name(requester, a["community"])
        sector_label = dict(Sector.choices)

        # Sector rows in the assessment's final-ranking order, with normalized %.
        normalized = a.get("normalized", {})
        ranking = a.get("final_ranking") or a.get("suggested_ranking") or list(normalized)
        sectors = [
            {"key": s, "label": sector_label.get(s, s), "percent": round(normalized.get(s, 0.0) * 100, 1), "rank": i + 1, "needs": (a.get("identified_needs") or {}).get(s, "")}
            for i, s in enumerate(ranking)
        ]
        html = render_to_string("reporting/needs_assessment.html", {"org": org, "community_name": community_name, "a": a, "sectors": sectors})
        pdf = _weasy_pdf(html)
        if pdf is None:
            return {"success": False, "message": "PDF rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        AuditService.record(actor=requester, verb=AuditVerb.EXPORT, entity_type="mobilization.NeedsAssessment", entity_id=str(assessment_id), metadata={"format": "pdf"}, ip=ip)
        filename = f"needs-assessment-{_safe_slug(community_name, 'community')}.pdf"
        return {"success": True, "message": "Needs assessment PDF rendered.", "data": {"bytes": pdf, "content_type": "application/pdf", "filename": filename}}

    # -- Problem Tree PNG/PDF (W-MOB11-030) --------------------------------- #
    @staticmethod
    def render_problem_tree(requester: Any, tree_id: Any, fmt: str = "png", ip=None) -> dict:
        from mobilization.services import ProblemTreeService

        from .tree_render import render_png

        result = ProblemTreeService.get_tree(requester, tree_id)
        if not result["success"]:
            return result
        tree = result["data"]
        community_name = ExportService._community_name(requester, tree["community"])
        fmt = (fmt or "png").lower()
        if fmt not in ("png", ExportFormat.PDF):
            return {"success": False, "message": "Unsupported tree format.", "error_code": "VALIDATION_ERROR"}
        try:
            png = render_png(tree, community_name)
        except Exception:  # noqa: BLE001
            logger.exception("Problem-tree rasterisation failed for %s", tree_id)
            return {"success": False, "message": "Tree rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}

        slug = _safe_slug(community_name, "community")
        AuditService.record(actor=requester, verb=AuditVerb.EXPORT, entity_type="mobilization.ProblemTree", entity_id=str(tree_id), metadata={"format": fmt}, ip=ip)
        if fmt == "png":
            return {"success": True, "message": "Problem tree PNG rendered.", "data": {"bytes": png, "content_type": "image/png", "filename": f"problem-tree-{slug}.png"}}

        org = OrganizationService.get_profile(requester)["data"]
        data_uri = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        html = render_to_string("reporting/problem_tree.html", {"org": org, "community_name": community_name, "image": data_uri, "core": tree["core_problem"]})
        pdf = _weasy_pdf(html)
        if pdf is None:
            return {"success": False, "message": "PDF rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        return {"success": True, "message": "Problem tree PDF rendered.", "data": {"bytes": pdf, "content_type": "application/pdf", "filename": f"problem-tree-{slug}.pdf"}}

    # -- Plan PDF (MOB-08/14/15) -------------------------------------------- #
    @staticmethod
    def render_plan_pdf(requester: Any, community_id: Any, kind: str, ip=None) -> dict:
        from mobilization.services import PlanService

        ctx = PlanService.plan_export_context(requester, community_id, kind)
        if not ctx["success"]:
            return ctx
        data = ctx["data"]
        org = OrganizationService.get_profile(requester)["data"]
        community_name = ExportService._community_name(requester, community_id)
        html = render_to_string("reporting/plan.html", {"org": org, "community_name": community_name, "plan": data})
        pdf = _weasy_pdf(html)
        if pdf is None:
            return {"success": False, "message": "PDF rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        AuditService.record(actor=requester, verb=AuditVerb.EXPORT, entity_type=f"mobilization.plan.{kind}", entity_id=str(community_id), metadata={"format": "pdf"}, ip=ip)
        slug = _safe_slug(f"{data['title']}-{community_name}", "plan")
        return {"success": True, "message": "Plan PDF rendered.", "data": {"bytes": pdf, "content_type": "application/pdf", "filename": f"{slug}.pdf"}}

    # -- Community profile document (W-MOB04-050) --------------------------- #
    _PROFILE_FORMATS = ("pdf", "docx")

    @staticmethod
    def _structure_rows(profile: dict) -> list[dict]:
        """MOB-04's `structures` repeatable group as display rows.

        The blob is a projection of whatever document version the handset
        captured under, so a row may be missing any key and `functional` may be a
        bool or a string. Normalized here rather than in each renderer, so the PDF
        and the Word file can never disagree about the same community.
        """
        rows = []
        for row in profile.get("structures") or []:
            if not isinstance(row, dict):
                continue
            functional = row.get("functional")
            rows.append(
                {
                    "structure_type": str(row.get("structure_type") or "—"),
                    "description": str(row.get("description") or "—"),
                    "functional": "Yes" if functional in (True, "true", "True", "yes", "Yes") else "No" if functional not in (None, "") else "—",
                    "location": str(row.get("location") or "—"),
                }
            )
        return rows

    @staticmethod
    def _priority_need_rows(profile: dict) -> list[dict]:
        """MOB-04's `priority_needs` as label/value rows, dict or list either way."""
        needs = profile.get("priority_needs")
        if isinstance(needs, dict):
            rows = []
            for key, value in needs.items():
                if value in (None, "", [], {}):
                    continue
                rendered = ", ".join(str(i) for i in value) if isinstance(value, (list, tuple)) else str(value)
                rows.append({"label": str(key).replace("_", " ").capitalize(), "value": rendered})
            return rows
        if isinstance(needs, (list, tuple)):
            return [{"label": f"{i + 1}.", "value": str(v)} for i, v in enumerate(needs) if v not in (None, "")]
        return [{"label": "Priority needs", "value": str(needs)}] if needs else []

    @staticmethod
    def render_community_profile(requester: Any, community_id: Any, fmt: str = "pdf", ip=None) -> dict:
        """The community's own MOB-04 record as a document — PDF or Word (W-MOB04-050).

        Every other per-community export covers one *tool* (its needs assessment,
        its matrix, one plan). This one covers the community itself: the whole
        MOB-04 record, including the three things the hub never displayed
        (structures, catchment, priority needs), plus the approved-only roll-up of
        what the linked tools hold.

        Authorization rides on `get_community`, which is what `_community_in_scope`
        means everywhere else in the codebase — so this export reaches exactly the
        communities its caller can already open.
        """
        from projects.services import CommunityService, ProjectService

        fmt = (fmt or "pdf").lower()
        if fmt not in ExportService._PROFILE_FORMATS:
            return {"success": False, "message": "Unsupported format. Use pdf or docx.", "error_code": "VALIDATION_ERROR"}

        result = CommunityService.get_community(requester, community_id)
        if not result["success"]:
            return result
        community = result["data"]
        profile = community.get("profile") or {}

        project = ProjectService.get_project(requester, community["project"])
        org = OrganizationService.get_profile(requester)["data"]

        # The same roll-up the hub's chips show, behind the same gate — so the
        # document can never tell a reader something the screen withheld.
        summary = DashboardService.community(requester, community_id)

        ctx = {
            "org": org,
            "community": community,
            "project_name": project["data"]["name"] if project["success"] else "",
            "profile": profile,
            "structures": ExportService._structure_rows(profile),
            "priority_needs": ExportService._priority_need_rows(profile),
            "transport_means": profile.get("transport_means") or [],
            "influencers": community.get("influencers") or [],
            "organizations": community.get("organizations") or [],
            "summary": summary["data"] if summary["success"] else None,
            "generated_at": _now(),
        }

        AuditService.record(actor=requester, verb=AuditVerb.EXPORT, entity_type="projects.Community", entity_id=str(community_id), metadata={"format": fmt, "report": "community-profile"}, ip=ip)
        slug = _safe_slug(community.get("settlement_name") or "", "community")
        if fmt == "docx":
            data = _profile_docx(ctx)
            if data is None:
                return {"success": False, "message": "Word rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
            return {
                "success": True,
                "message": "Community profile Word document rendered.",
                "data": {
                    "bytes": data,
                    "content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "filename": f"community-profile-{slug}.docx",
                },
            }

        pdf = _weasy_pdf(render_to_string("reporting/community_profile.html", ctx))
        if pdf is None:
            return {"success": False, "message": "PDF rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        return {"success": True, "message": "Community profile PDF rendered.", "data": {"bytes": pdf, "content_type": "application/pdf", "filename": f"community-profile-{slug}.pdf"}}

    # -- DIP Excel (MOB-13) ------------------------------------------------- #
    @staticmethod
    def render_dip_xlsx(requester: Any, dip_id: Any, ip=None) -> dict:
        """Render a DIP to a formatted Excel workbook mirroring the source sheet's
        day-plan section (W-MOB13). Any status the caller can see is exportable."""
        from mobilization.services import DIPService

        from . import dip_render

        ctx = DIPService.dip_export_context(requester, dip_id)
        if not ctx["success"]:
            return ctx
        data = ctx["data"]
        org = OrganizationService.get_profile(requester)["data"]
        try:
            xlsx = dip_render.build_dip_workbook(data, org)
        except Exception:  # noqa: BLE001
            logger.exception("Failed to render DIP workbook %s", dip_id)
            return {"success": False, "message": "Excel rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        AuditService.record(actor=requester, verb=AuditVerb.EXPORT, entity_type="mobilization.DIPlan", entity_id=str(dip_id), metadata={"format": "xlsx"}, ip=ip)
        slug = _safe_slug(f"DIP-{data.get('round_label', '')}-{data.get('year', '')}-{data.get('lga_name', '')}", "dip")
        return {"success": True, "message": "DIP Excel rendered.", "data": {"bytes": xlsx, "content_type": _CONTENT_TYPE[ExportFormat.XLSX], "filename": f"{slug}.xlsx"}}

    # -- MON-04 / REP-03 digitized sheets → XLSX (W-REP-016) ---------------- #
    @staticmethod
    def render_attendance_session(requester: Any, session_id: Any, ip=None) -> dict:
        """A committed attendance register as a workbook.

        Rendered here rather than in `monitoring` for the same reason the DIP workbook
        is: `reporting` is the module that owns exports, it sits above `monitoring`, and
        it reads the session through `AttendanceService.get_session` — which is where
        the geo scoping and the PII check already live (W-SYS-002). Putting an openpyxl
        dependency into `monitoring` to save one service call would buy nothing and
        give the register two export paths to keep in step.
        """
        from monitoring.services import AttendanceService

        from . import sheet_render

        result = AttendanceService.get_session(requester, session_id)
        if not result["success"]:
            return result
        session = result["data"]
        session["community_name"] = ExportService._community_name(requester, session.get("community")) if session.get("community") else ""
        org = OrganizationService.get_profile(requester)["data"]
        AuditService.record(
            actor=requester,
            verb=AuditVerb.EXPORT,
            entity_type="monitoring.AttendanceSession",
            entity_id=session["id"],
            metadata={"format": "xlsx", "rows": len(session.get("attendees") or [])},
            ip=ip,
        )
        return ExportService._workbook(
            lambda: sheet_render.build_attendance_workbook(session, org),
            slug=_safe_slug(f"attendance-{session['activity_title']}-{session.get('activity_start') or ''}", "attendance-sheet"),
            what="Attendance register",
            subject=session_id,
        )

    # -- REP-07 tally report → XLSX (W-REP-007.1) -------------------------- #
    @staticmethod
    def render_tally_report(requester: Any, filters: dict, ip=None) -> dict:
        """The tally report as Excel in eHA's paper tally-sheet geometry.

        Same reasoning as the attendance workbook: `monitoring` owns the data and the
        scope (`TallyReportService.consolidated` runs `_scoped_campaign`), `reporting`
        owns the export. One tally prints the paper facsimile with its household grid;
        a wider filter prints the summary blocks with the sums and the per-tally,
        per-household and NC-1 grids on their own sheets. Approved-only by construction.
        """
        from monitoring.services import TallyReportService

        from . import tally_render

        result = TallyReportService.consolidated(requester, filters, with_rows=True)
        if not result["success"]:
            return result
        report = result["data"]
        org = OrganizationService.get_profile(requester)["data"]
        scope = report["scope"]
        AuditService.record(
            actor=requester,
            verb=AuditVerb.EXPORT,
            entity_type="monitoring.TallySheet",
            entity_id=str(scope.get("tally") or scope.get("dip_day") or scope.get("project") or "report"),
            metadata={"format": "xlsx", "tallies": scope.get("tally_count", 0), "filters": {k: v for k, v in (filters or {}).items() if v not in (None, "")}},
            ip=ip,
        )
        where = scope.get("teams")[0] if len(scope.get("teams") or []) == 1 else (scope.get("wards") or scope.get("lgas") or scope.get("states") or ["all"])[0]
        return ExportService._workbook(
            lambda: tally_render.build_tally_workbook(report, org),
            slug=_safe_slug(f"tally-report-{where}-{scope.get('date_from') or ''}-{scope.get('date_to') or ''}", "tally-report"),
            what="Tally report",
            subject=filters,
        )

    @staticmethod
    def render_attendance_extract(requester: Any, extract_id: Any, ip=None) -> dict:
        """A photographed attendance bundle, mid-review, as a workbook.

        Unreviewed data leaving the platform, which the review gate (SAD §7.5) keeps
        out of dashboards and reports — so it is allowed out as a *file a reviewer asked
        for* and the file says so on its first row. A 160-row bundle checked against
        sixteen photographs is genuinely easier to work through in a spreadsheet, and
        refusing the export would not stop anyone: it would push them to retype it.
        """
        from monitoring.services import AttendanceExtractService

        from . import sheet_render

        result = AttendanceExtractService.get(requester, extract_id)
        if not result["success"]:
            return result
        extract = result["data"]
        org = OrganizationService.get_profile(requester)["data"]
        AuditService.record(
            actor=requester,
            verb=AuditVerb.EXPORT,
            entity_type="monitoring.AttendanceExtract",
            entity_id=extract["id"],
            metadata={"format": "xlsx", "rows": extract.get("row_count", 0), "state": extract.get("state"), "committed": False},
            ip=ip,
        )
        return ExportService._workbook(
            lambda: sheet_render.build_attendance_extract_workbook(extract, org),
            slug=_safe_slug(f"attendance-transcription-{extract['activity_title']}", "attendance-transcription"),
            what="Attendance transcription",
            subject=extract_id,
        )

    @staticmethod
    def render_payment_extract(requester: Any, extract_id: Any, ip=None) -> dict:
        """A photographed payment bundle, mid-review, as a workbook.

        `manage_payments` is required and the rows are written **unmasked** — the same
        answer `render_payment_sheet` gives for the committed sheet, and for the same
        reason: this file exists to be checked against the photograph, and a masked
        NUBAN cannot be. `PaymentExtractService.get` is the gate; it masks for anyone
        without the permission, so the check here is what makes the file safe to write
        in full rather than a second opinion about it.
        """
        from . import sheet_render

        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        result = PaymentExtractService.get(requester, extract_id)
        if not result["success"]:
            return result
        extract = result["data"]
        org = OrganizationService.get_profile(requester)["data"]
        AuditService.record(
            actor=requester,
            verb=AuditVerb.EXPORT,
            entity_type="reporting.PaymentExtract",
            entity_id=extract["id"],
            metadata={"format": "xlsx", "rows": extract.get("row_count", 0), "state": extract.get("state"), "masked": False, "committed": False},
            ip=ip,
        )
        return ExportService._workbook(
            lambda: sheet_render.build_payment_extract_workbook(extract, org),
            slug=_safe_slug(f"payment-transcription-{extract['activity_title']}", "payment-transcription"),
            what="Payment transcription",
            subject=extract_id,
        )

    @staticmethod
    def _workbook(build, *, slug: str, what: str, subject: Any) -> dict:
        """Run a workbook builder into the standard `{bytes, content_type, filename}`.

        The try/except is the point: openpyxl is an optional-ish native dependency and
        a rendering failure must come back as SERVICE_UNAVAILABLE with a log line, not
        as a 500 — the `render_dip` / `render_payment_sheet` precedent, factored out
        now that four exports share it.
        """
        try:
            data = build()
        except Exception:  # noqa: BLE001
            logger.exception("Failed to render %s workbook %s", what.lower(), subject)
            return {"success": False, "message": "Excel rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        return {"success": True, "message": f"{what} Excel rendered.", "data": {"bytes": data, "content_type": _CONTENT_TYPE[ExportFormat.XLSX], "filename": f"{slug}.xlsx"}}

    # -- REP-03 Payment Sheet XLSX/PDF (W-REP-006) -------------------------- #
    @staticmethod
    def render_payment_sheet(requester: Any, sheet_id: Any, fmt: str = "xlsx", ip=None) -> dict:
        """Finance's disbursement artifact, in Excel or PDF.

        The data comes from `PaymentService.export_context`, which is the only place
        that unmasks an account number — so `manage_payments` is checked once, at the
        service layer, for both formats. The export is audited before the bytes are
        returned: W-REP-006 requires every export of financial PII to be recorded,
        including the ones whose rendering then fails.
        """
        fmt = (fmt or "xlsx").lower()
        if fmt not in (ExportFormat.XLSX, ExportFormat.PDF):
            return {"success": False, "message": "A payment sheet exports as XLSX or PDF.", "error_code": "VALIDATION_ERROR"}

        ctx = PaymentService.export_context(requester, sheet_id)
        if not ctx["success"]:
            return ctx
        sheet = ctx["data"]
        org = OrganizationService.get_profile(requester)["data"]
        AuditService.record(
            actor=requester,
            verb=AuditVerb.EXPORT,
            entity_type=_PAYMENT_ENTITY,
            entity_id=sheet["id"],
            metadata={"format": fmt, "rows": sheet["row_count"], "paid": sheet["paid_count"], "total_amount": sheet["total_amount"]},
            ip=ip,
        )
        slug = _safe_slug(f"payment-sheet-{sheet['activity_title']}-{sheet['activity_start'] or ''}", "payment-sheet")

        if fmt == ExportFormat.XLSX:
            from . import sheet_render

            return ExportService._workbook(
                lambda: sheet_render.build_payment_workbook(sheet, org),
                slug=slug,
                what="Payment sheet",
                subject=sheet_id,
            )

        html = render_to_string("reporting/payment_sheet.html", {"org": org, "sheet": sheet})
        pdf = _weasy_pdf(html)
        if pdf is None:
            return {"success": False, "message": "PDF rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        return {"success": True, "message": "Payment sheet PDF rendered.", "data": {"bytes": pdf, "content_type": "application/pdf", "filename": f"{slug}.pdf"}}

    @staticmethod
    def _community_name(requester: Any, community_id: Any) -> str:
        from projects.services import CommunityService

        result = CommunityService.get_community(requester, community_id)
        return result["data"]["settlement_name"] if result["success"] else ""

    # -- Tabular CSV/XLSX (W-SYS-031) --------------------------------------- #
    @staticmethod
    def _job_dict(job: ExportJob) -> dict:
        download_url = MediaService.signed_url(job.download_key) if (job.status == ExportStatus.DONE and job.download_key) else None
        return {
            "id": str(job.id),
            "resource": job.resource,
            "format": job.export_format,
            "status": job.status,
            "row_count": job.row_count,
            "download_url": download_url,
            "error": job.error,
            "meta": job.meta or {},
        }

    @staticmethod
    def start_export(requester: Any, resource: str, fmt: str, filters: Optional[dict] = None, ip=None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        spec = _resources().get(resource)
        if not spec:
            return {"success": False, "message": f"Unknown export resource '{resource}'.", "error_code": "NOT_FOUND"}
        allowed = spec.get("formats", (ExportFormat.CSV, ExportFormat.XLSX))
        if fmt not in allowed:
            return {"success": False, "message": f"Unsupported format for this export (allowed: {', '.join(allowed)}).", "error_code": "VALIDATION_ERROR"}
        required = spec.get("permissions")
        if required:
            auth = _authorize_any(requester, *required)
            if not auth["success"]:
                return auth

        filters = filters or {}
        count = spec["count"](requester, filters)
        meta = spec["summary"](requester, filters) if "summary" in spec else {}
        if meta.get("refused"):
            return {"success": False, "message": meta["refused"], "error_code": "VALIDATION_ERROR", "data": {"meta": meta}}
        job = ExportJob.objects.create(
            resource=resource,
            export_format=fmt,
            filters=filters,
            row_count=count,
            meta=meta,
            status=ExportStatus.PENDING,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AuditService.record(
            actor=requester,
            verb=AuditVerb.EXPORT,
            entity_type=f"export.{resource}",
            entity_id=job.id,
            metadata={"format": fmt, "rows": count, "filters": filters, **({"meta": meta} if meta else {})},
            ip=ip,
        )

        threshold = spec["async_threshold"]() if "async_threshold" in spec else settings.EXPORT_ASYNC_ROW_THRESHOLD
        if count <= threshold:
            _run_export(job, requester)
        else:
            from .tasks import run_export_job

            try:
                run_export_job.delay(str(job.id))
            except Exception:  # noqa: BLE001 — no broker: caller polls; a worker will pick it up
                logger.warning("Could not enqueue export job %s", job.id)
        job.refresh_from_db()
        return {"success": True, "message": "Export started.", "http_status": 202 if count > threshold else 200, "data": ExportService._job_dict(job)}

    @staticmethod
    def get_job(requester: Any, job_id: Any) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        job = ExportJob.objects.filter(id=job_id).first()
        if not job:
            return {"success": False, "message": "Export job not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Export job.", "data": ExportService._job_dict(job)}

    @staticmethod
    def download_job(requester: Any, job_id: Any) -> dict:
        """A finished export's bytes, for the API to stream (W-SYS-031).

        Returns the same `{bytes, content_type, filename}` shape as the PDF/XLSX
        renderers, so the endpoint reuses `_stream`.

        The resource permission is re-checked here rather than inherited from
        `start_export`: this call hands over the *contents*, and `get_job` gates on
        authentication alone, so without this any signed-in user could read any
        completed export by id. Permission checks belong at the service layer
        (W-SYS-002) — the endpoint is not the place to remember this.
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        job = ExportJob.objects.filter(id=job_id).first()
        if not job:
            return {"success": False, "message": "Export job not found.", "error_code": "NOT_FOUND"}

        required = (_resources().get(job.resource) or {}).get("permissions")
        if required:
            auth = _authorize_any(requester, *required)
            if not auth["success"]:
                return auth

        if job.status == ExportStatus.FAILED:
            return {"success": False, "message": job.error or "This export failed.", "error_code": "VALIDATION_ERROR"}
        if job.status != ExportStatus.DONE or not job.download_key:
            # Distinct from a failure: a large export is still rendering, and telling the
            # user it failed sends them to start another one.
            return {"success": False, "message": "This export is still being prepared. Try again in a moment.", "error_code": "NOT_READY"}

        data = MediaService.read_key_bytes(job.download_key)
        if data is None:
            return {"success": False, "message": "The exported file is no longer available. Please run the export again.", "error_code": "NOT_FOUND"}
        return {
            "success": True,
            "message": "Export downloaded.",
            "data": {
                "bytes": data,
                "content_type": _CONTENT_TYPE.get(job.export_format, "application/octet-stream"),
                "filename": f"{job.resource}-{job.created_at:%Y%m%d}.{job.export_format}",
                "meta": job.meta or {},
            },
        }

    @staticmethod
    def run_job_by_id(job_id: Any) -> None:
        """Entry point for the Celery task: reload the job + its requester and render."""
        job = ExportJob.objects.filter(id=job_id).first()
        if not job:
            return
        User = get_user_model()
        requester = User.objects.filter(id=job.created_by_id).first()
        _run_export(job, requester)


# --------------------------------------------------------------------------- #
# Dashboards (W-DASH-010/020/040, W-NFR-006)
# --------------------------------------------------------------------------- #
# reporting is the top layer, so it composes projects + mobilization aggregate
# services into one project overview. It owns the access gate (VIEW_DASHBOARDS)
# and the manager-only operational toggle (REVIEW_SUBMISSIONS); the source
# services below it only geo/project-scope their querysets.
_UNREVIEWED_SUFFIXES = (".draft", ".submitted")


def _dates(date_from, date_to):
    """A (date_from, date_to) tuple, or None when neither bound is set."""
    return (date_from, date_to) if (date_from or date_to) else None


class DashboardService:
    @staticmethod
    def mobilization(requester: Any, project_id: Any, *, include_unreviewed: bool = False, date_from=None, date_to=None) -> dict:
        """
        Project overview (W-DASH-010): communities mapped/assessed/prioritized,
        stakeholders by quadrant, plans by status across the plan families,
        screening totals, resources functional/non-functional, DIP by status.

        Approved records only by default (W-DASH-040); `include_unreviewed` adds the
        operational (unreviewed) pool and is available to managers only. An optional
        date_from/date_to window scopes every widget by created_at (the interactive
        filter, W-NFR-006). The payload is pure aggregates + record UUIDs — no PII,
        so it is donor-safe by construction.
        """
        auth = authorize(requester, Permission.VIEW_DASHBOARDS)
        if not auth["success"]:
            return auth
        if include_unreviewed:
            manager = authorize(requester, Permission.REVIEW_SUBMISSIONS)
            if not manager["success"]:
                return {"success": False, "message": "The operational (unreviewed) view is available to managers only.", "error_code": "FORBIDDEN"}

        from mobilization.services import MobilizationDashboardService
        from projects.services import CommunityService, ProjectService

        project = ProjectService.get_project(requester, project_id)
        if not project["success"]:
            return project

        dates = _dates(date_from, date_to)
        communities = CommunityService.dashboard_summary(requester, project_id, dates)["data"]
        mob = MobilizationDashboardService.project_summary(requester, project_id, include_unreviewed=include_unreviewed, dates=dates)["data"]

        data = {
            "project": project["data"],
            "communities": {"mapped": communities["mapped"], **mob["communities"]},
            "geo_points": communities["points"],
            "stakeholders_by_quadrant": mob["stakeholders_by_quadrant"],
            "screening_total": mob["screening_total"],
            "resources": mob["resources"],
            "plans_by_status": mob["plans_by_status"],
            "dip_by_status": mob["dip_by_status"],
            "meta": {
                "approved_only": not include_unreviewed,
                "operational": include_unreviewed,
                "date_from": str(date_from) if date_from else None,
                "date_to": str(date_to) if date_to else None,
            },
        }
        return {"success": True, "message": "Dashboard retrieved.", "data": data}

    @staticmethod
    def monitoring(requester: Any, project_id: Any) -> dict:
        """Monitoring widgets (W-DASH monitoring): tracker status roll-ups, open
        follow-ups, supervision visits, attendance — read down through
        monitoring.services. Gated by VIEW_DASHBOARDS; scoped to the requester's
        communities; PII-free (counts only), so donor-safe."""
        auth = authorize(requester, Permission.VIEW_DASHBOARDS)
        if not auth["success"]:
            return auth
        from monitoring.services import MonitoringDashboardService
        from projects.services import ProjectService

        project = ProjectService.get_project(requester, project_id)
        if not project["success"]:
            return project
        summary = MonitoringDashboardService.project_summary(requester, project_id)
        if not summary["success"]:
            return summary
        return {"success": True, "message": "Monitoring dashboard.", "data": {"project": project["data"]["id"], **summary["data"]}}

    @staticmethod
    def community(requester: Any, community_id: Any) -> dict:
        """One community's roll-up chips for the hub's Community Profile tab (W-DASH-020).

        Composed down into mobilization, which owns those models and the
        approved-only rule for them (architecture §7.5). Gated here by
        VIEW_DASHBOARDS, the documented access gate for
        `MobilizationDashboardService`'s helpers — they geo-scope but never
        authorize. A `None` back means the community is outside the caller's
        scope, which is a NOT_FOUND, not an empty roll-up.
        """
        auth = authorize(requester, Permission.VIEW_DASHBOARDS)
        if not auth["success"]:
            return auth
        from mobilization.services import MobilizationDashboardService

        summary = MobilizationDashboardService.community_summary(requester, community_id)
        if summary is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Community summary.", "data": summary}

    @staticmethod
    def campaign(requester: Any, project_id: Any) -> dict:
        """Campaign-execution widgets (W-REP-007): approved REP-07 tally aggregates
        — immunized by day/settlement/team, zero-dose, vials accountability, revisit
        resolution — plus DIP plan-vs-actual. Composed from monitoring.services;
        approved-only by construction (unapproved tallies never materialize) and
        PII-free, so donor-safe. This is the dataset the DHIS2 middleware seam
        (phase 24) shapes first."""
        auth = authorize(requester, Permission.VIEW_DASHBOARDS)
        if not auth["success"]:
            return auth
        from monitoring.services import CampaignDashboardService
        from projects.services import ProjectService

        project = ProjectService.get_project(requester, project_id)
        if not project["success"]:
            return project
        summary = CampaignDashboardService.project_summary(requester, project_id)
        if not summary["success"]:
            return summary
        return {"success": True, "message": "Campaign dashboard.", "data": {"project": project["data"]["id"], **summary["data"]}}

    @staticmethod
    def reports(requester: Any, project_id: Any = None) -> dict:
        """Reporting chips: instances by template and state (ADD-REP §1.1 official pool).

        Counts, not records — so it is safe next to the pool list and cheap enough to
        sit above it. Gated by the Studio's own permissions rather than
        VIEW_DASHBOARDS: an unsigned report's existence is programme information, and
        the donor dashboard has no business knowing what is still in review.
        """
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth

        qs = ReportInstance.objects.all()
        if project_id:
            from projects.services import ProjectService

            project = ProjectService.get_project(requester, project_id)
            if not project["success"]:
                return project
            qs = qs.filter(project_id=project["data"]["id"])

        from django.db.models import Count

        tally: dict[str, dict[str, int]] = {}
        for row in qs.values("template", "state").annotate(n=Count("id")):
            tally.setdefault(row["template"], {})[row["state"]] = row["n"]
        labels = dict(ReportTemplate.choices)
        by_template = [
            {
                "template": code,
                "label": labels[code],
                "total": sum(tally.get(code, {}).values()),
                **{state: tally.get(code, {}).get(state, 0) for state in ReportState.values},
            }
            for code in ReportTemplate.values
        ]
        by_state = {state: sum(counts.get(state, 0) for counts in tally.values()) for state in ReportState.values}
        return {
            "success": True,
            "message": "Report chips.",
            "data": {"by_template": by_template, "by_state": by_state, "total": sum(by_state.values()), "project": str(project_id) if project_id else None},
        }

    @staticmethod
    def timeseries(requester: Any, project_id: Any, *, interval: str = "month", date_from=None, date_to=None) -> dict:
        """
        Approved-only activity over time (W-DASH-010, interactive): communities
        mapped + stakeholders + needs + plans finalized + DIP approved + screenings,
        counted per interval (day/week/month) and aligned onto one sorted period
        axis so the FE can plot multi-series lines against a single X. date_from/
        date_to window the range.
        """
        auth = authorize(requester, Permission.VIEW_DASHBOARDS)
        if not auth["success"]:
            return auth

        from mobilization.services import MobilizationDashboardService
        from projects.services import CommunityService, ProjectService

        project = ProjectService.get_project(requester, project_id)
        if not project["success"]:
            return project

        dates = _dates(date_from, date_to)
        mob = MobilizationDashboardService.timeseries(requester, project_id, interval=interval, dates=dates)["data"]
        series = {"communities": CommunityService.mapped_timeseries(requester, project_id, interval=mob["interval"], dates=dates), **mob["series"]}

        # Align every series onto the sorted union of periods; missing = 0.
        periods = sorted({row["period"] for rows in series.values() for row in rows})
        lookup = {name: {row["period"]: row["count"] for row in rows} for name, rows in series.items()}
        points = [{"period": p, **{name: lookup[name].get(p, 0) for name in series}} for p in periods]

        return {
            "success": True,
            "message": "Time series retrieved.",
            "data": {"interval": mob["interval"], "series": list(series.keys()), "points": points},
        }

    @staticmethod
    def provenance(requester: Any, project_id: Any, widget: str, *, date_from=None, date_to=None) -> dict:
        """
        Drill-down (W-NFR-006): a widget value → the exact contributing approved
        record ids + their entity_type, so a manager can pivot straight into the
        Audit Explorer. The same date window as the summary is applied so the ids
        match the number clicked. Operational (.draft/.submitted) buckets are manager-gated.
        """
        auth = authorize(requester, Permission.VIEW_DASHBOARDS)
        if not auth["success"]:
            return auth
        operational_bucket = any(widget.endswith(s) for s in _UNREVIEWED_SUFFIXES)
        if operational_bucket:
            manager = authorize(requester, Permission.REVIEW_SUBMISSIONS)
            if not manager["success"]:
                return {"success": False, "message": "Operational provenance is available to managers only.", "error_code": "FORBIDDEN"}

        from mobilization.services import MobilizationDashboardService
        from projects.services import CommunityService, ProjectService

        project = ProjectService.get_project(requester, project_id)
        if not project["success"]:
            return project

        dates = _dates(date_from, date_to)
        if widget == "communities.mapped":
            ids = CommunityService.dashboard_provenance_ids(requester, project_id, dates)
            return {"success": True, "message": "Provenance retrieved.", "data": {"widget": widget, "entity_type": "projects.Community", "count": len(ids), "record_ids": ids}}

        return MobilizationDashboardService.provenance(requester, project_id, widget, include_unreviewed=operational_bucket, dates=dates)


# --------------------------------------------------------------------------- #
# Narrative reports — the ReportInstance lifecycle (W-REP-001..005, FR-W-070)
# --------------------------------------------------------------------------- #
# The lifecycle is deliberately template-agnostic: it reads `templates_registry`
# for a template's sections / prefill elements / approval gates and `facts` for
# its builder, and knows nothing else about any particular report. Phases 20–22
# add templates and the AI drafting arm by extending those two modules.
#
#   create → facts assembly (async) → prefill + prose edit → numeric post-check
#          → submit → approve (gates) → official pool → PDF
#
# Two invariants are enforced here rather than trusted:
#   * an approved instance is frozen — no body edit, no facts regeneration, so the
#     stamped facts version stays exactly what the approver read (P-QA-7);
#   * approval is refused while any numeric flag is open (W-REP-003).
_REPORT_ENTITY = "reporting.ReportInstance"
_COMMENT_ENTITY = "reporting.ReportComment"


def _user_ref(user) -> Optional[dict]:
    if user is None:
        return None
    return {"id": str(user.pk), "name": _actor_name(user), "email": getattr(user, "email", "") or ""}


def _community_ref(report: ReportInstance) -> Optional[dict]:
    if not report.community_id:
        return None
    community = report.community
    return {
        "id": str(community.id),
        "name": community.settlement_name,
        "lga_name": community.lga.name_en if community.lga_id else "",
        "state_name": community.state.name_en if community.state_id else "",
    }


def _comment_dict(comment: ReportComment, requester=None) -> dict:
    return {
        "id": str(comment.id),
        "author": _user_ref(comment.author) if comment.author_id else None,
        "body": comment.body,
        "section_key": comment.section_key or None,
        "created_at": comment.created_at.isoformat(),
        "can_delete": bool(getattr(requester, "pk", None)) and comment.author_id == getattr(requester, "pk", None),
    }


def _bounded_int(value: Any, *, default: int, low: int, high: Optional[int]) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    number = max(low, number)
    return min(high, number) if high is not None else number


def _period_window(filters: dict) -> tuple:
    """Resolve the list's period filters to one `(start, end)` date window, or
    `(None, None)`; `(None, error)` when a value cannot be read (W-REP-009).

    `week` is an ISO week (`2026-W35`, Monday..Sunday); `month` is `YYYY-MM`; `year`
    is `YYYY`; `*_from`/`*_to` pairs bound a range of weeks or months (either half
    may be absent); `period_from`/`period_to` are plain dates. The most specific
    present wins, in the order listed.
    """
    import calendar
    import datetime as dt

    def week(value):
        text = str(value or "").strip().upper().replace("W", "-W").replace("--", "-")
        year, _, num = text.partition("-W")
        try:
            monday = dt.date.fromisocalendar(int(year), int(num), 1)
        except (TypeError, ValueError):
            return None
        return monday, monday + dt.timedelta(days=6)

    def month(value):
        text = str(value or "").strip()
        try:
            year, num = int(text[:4]), int(text[5:7])
            return dt.date(year, num, 1), dt.date(year, num, calendar.monthrange(year, num)[1])
        except (TypeError, ValueError, IndexError):
            return None

    def day(value):
        try:
            return dt.date.fromisoformat(str(value)[:10])
        except (TypeError, ValueError):
            return None

    def bad(field):
        return None, {"success": False, "message": f"'{field}' is not a period the list understands.", "error_code": "VALIDATION_ERROR"}

    if filters.get("week"):
        w = week(filters["week"])
        return (w, None) if w else bad("week")
    if filters.get("week_from") or filters.get("week_to"):
        lo = week(filters["week_from"]) if filters.get("week_from") else None
        hi = week(filters["week_to"]) if filters.get("week_to") else None
        if (filters.get("week_from") and not lo) or (filters.get("week_to") and not hi):
            return bad("week_from/week_to")
        return ((lo or hi)[0], (hi or lo)[1]), None
    if filters.get("month"):
        m = month(filters["month"])
        return (m, None) if m else bad("month")
    if filters.get("month_from") or filters.get("month_to"):
        lo = month(filters["month_from"]) if filters.get("month_from") else None
        hi = month(filters["month_to"]) if filters.get("month_to") else None
        if (filters.get("month_from") and not lo) or (filters.get("month_to") and not hi):
            return bad("month_from/month_to")
        return ((lo or hi)[0], (hi or lo)[1]), None
    if filters.get("year"):
        try:
            year = int(str(filters["year"]).strip())
            return (dt.date(year, 1, 1), dt.date(year, 12, 31)), None
        except (TypeError, ValueError):
            return bad("year")
    if filters.get("period_from") or filters.get("period_to"):
        lo = day(filters["period_from"]) if filters.get("period_from") else None
        hi = day(filters["period_to"]) if filters.get("period_to") else None
        if (filters.get("period_from") and not lo) or (filters.get("period_to") and not hi):
            return bad("period_from/period_to")
        return (lo or dt.date.min, hi or dt.date.max), None
    return None, None


def _now():
    from django.utils import timezone

    return timezone.now()


def _actor_name(user) -> str:
    if user is None:
        return ""
    return (getattr(user, "get_full_name", lambda: "")() or getattr(user, "email", "") or "").strip()


def _actor_id(user) -> Optional[str]:
    return str(user.pk) if getattr(user, "pk", None) else None


def report_notification_context(report_id: Any) -> Optional[dict]:
    """Who a report concerns, for the notifications module (phase 56).

    Unguarded on purpose, like `identity.project_members`: it answers "whom should
    this event reach", not "may the caller read this report" — the recipients are
    then narrowed by their own project and geo scope, and the link they are sent
    re-checks access when opened. It returns ids and labels only, never section text.
    """
    from . import templates_registry

    report = ReportInstance.objects.filter(id=report_id).first()
    if report is None:
        return None
    spec = templates_registry.spec(report.template)
    recorded = {a.get("gate") for a in report.approvals or []}
    commenters = ReportComment.objects.filter(report=report, deleted_at__isnull=True, author__isnull=False).values_list("author_id", flat=True).distinct()
    return {
        "id": str(report.id),
        "template": report.template,
        "template_label": spec.label if spec else report.get_template_display(),
        "title": report.title or (spec.label if spec else report.get_template_display()),
        "state": report.state,
        "source": report.source,
        "project": str(report.project_id) if report.project_id else None,
        "community": str(report.community_id) if report.community_id else None,
        "author_ids": sorted({str(u) for u in (report.created_by_id, report.submitted_by_id) if u}),
        "commenter_ids": sorted({str(u) for u in commenters}),
        "signed_user_ids": sorted({str(a["user"]) for a in report.approvals or [] if a.get("user")}),
        "gates_remaining": [g.label for g in (spec.gates if spec else ()) if g.key not in recorded],
        "link": f"/reports/{report.template}/{report.id}",
    }


def report_comment_excerpt(comment_id: Any, limit: int = 140) -> str:
    """The first line of a comment, shortened — the notification's body (phase 56)."""
    body = ReportComment.objects.filter(id=comment_id).values_list("body", flat=True).first() or ""
    line = " ".join(body.split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _community_scope_q(community_id: Any):
    """Reports *about* a community: anchored to it alone (`scope.community`) or
    rolled up over a set that includes it (`scope.communities`, phase 38) — so a
    three-community weekly shows in each of its communities' hubs and pool."""
    from django.db.models import Q

    cid = str(community_id)
    return Q(scope__community=cid) | Q(scope__communities__contains=[cid])


def _authorize_any(requester: Any, *permissions: str) -> dict:
    """Allow the caller if they hold ANY of these permissions. Denials keep the
    first result so anonymous callers still get UNAUTHORIZED, not FORBIDDEN."""
    first: dict = {"success": False, "message": "You do not have permission to perform this action.", "error_code": "FORBIDDEN"}
    for i, permission in enumerate(permissions):
        result = authorize(requester, permission)
        if result["success"]:
            return result
        if i == 0:
            first = result
    return first


def _as_number(value: Any) -> Optional[Decimal]:
    """A prefilled value as a number, or None when it is blank or not numeric."""
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError):
        return None


def _derived_rows(spec, rows: list) -> list:
    """Resolve a template's `derived` elements from the rows just assembled.

    Computed twice on purpose: `value` from the **effective** figures (so an edited or
    manually supplied amount is reflected), and `deterministic_value` from the facts
    figures alone. A reviewer therefore sees both the variance the report asserts and
    the variance the platform's own numbers imply — which is the whole point of
    keeping the deterministic value alongside every edit (W-REP-005).

    Missing operands give None rather than a misleading zero: an unfilled budget is
    not a variance of nothing.
    """
    by_path = {row["path"]: row for row in rows}
    out = []
    for element in spec.derived:
        left, right = (by_path.get(p) or {} for p in element.minus)

        def difference(key: str) -> Optional[Decimal]:
            a, b = _as_number(left.get(key)), _as_number(right.get(key))
            return None if a is None or b is None else a - b

        effective, deterministic = difference("value"), difference("deterministic_value")
        out.append(
            {
                "path": element.path,
                "label": element.label,
                "kind": element.kind,
                "manual": False,
                "minimum": None,
                "justification_required": False,
                "deterministic_value": _plain_number(deterministic),
                "value": _plain_number(effective),
                "edited": False,
                "justification": "",
                "actor": "",
                "at": "",
                "deterministic_value_at_edit": None,
                # Nothing to edit about a subtraction; the FE renders no control and the
                # service refuses an override because the path is not a declared element.
                "readonly": True,
            }
        )
    return out


def _plain_number(value: Optional[Decimal]) -> Any:
    """A Decimal as an int when it is whole, else a float — JSON-friendly and read as
    a number by the post-check rather than as a string."""
    if value is None:
        return None
    return int(value) if value == value.to_integral_value() else float(value)


def _validate_prefill_value(element, value: Any) -> Optional[dict]:
    """Enforce a numeric element's own rules (REP-05: ₦ amounts are integers ≥ 0).

    Only numeric kinds are checked — a text or list element takes whatever the
    template's editor gives it. Returns an error envelope, or None when valid.
    """
    if value is None or element.kind not in ("number", "currency", "rate"):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        try:
            value = Decimal(str(value))
        except (InvalidOperation, TypeError):
            return {"success": False, "message": f"“{element.label}” must be a number.", "error_code": "VALIDATION_ERROR"}
    if element.minimum is not None and value < element.minimum:
        return {"success": False, "message": f"“{element.label}” cannot be below {element.minimum}.", "error_code": "VALIDATION_ERROR"}
    return None


# --------------------------------------------------------------------------- #
# Evidence links (REP-01/REP-05 `mov`, REP-02 `photos_materials`)
# --------------------------------------------------------------------------- #
# A facts builder assembles MOV *candidates* — every attendance session and
# supervision visit in the period. Which of them a report actually cites is an
# authoring decision, so it is stored as a prefill **override** on the evidence
# element's path: the selection then rides the provenance and audit route every
# other edited element rides, and no second storage concept is needed.
#
# Each selected item is stored as a self-describing snapshot ({kind, id, label,
# date}) rather than a bare id. That is what makes a selection survive a facts
# regeneration: the label prints from the selection itself, so an item the newest
# facts document no longer lists is still named in the PDF instead of vanishing.
_MEDIA_EVIDENCE_KIND = "media"
_EVIDENCE_KIND_LABELS = {"attendance_session": "Attendance session", "supervision_visit": "Supervision visit", "payment_sheet": "Payment sheet", _MEDIA_EVIDENCE_KIND: "File"}
_PAYMENT_EVIDENCE_KIND = "payment_sheet"


# An attendee's sex is stored as the `sex` option code and printed as a word. Held
# here rather than read from refdata at render time: an export must render offline and
# identically every time, and these two codes have never been anything else.
_SEX_LABELS = {"female": "Female", "male": "Male"}


def _printable_attendee(row: dict) -> dict:
    """One attendee row as both exports print it — the Word table and the PDF table
    read the same keys, so a change to either cannot silently print two versions of
    the same sheet."""
    return {
        "full_name": row.get("full_name") or "",
        "sex": row.get("sex") or "",
        "sex_label": _SEX_LABELS.get(row.get("sex") or "", row.get("sex") or ""),
        "designation": row.get("designation") or "",
        "organization": row.get("organization") or "",
        "phone": row.get("phone") or "",
        "signature_present": bool(row.get("signature_present")),
    }


def _naira(amount: Any) -> str:
    """`5000` → `₦5,000`. Formatted once, here, so the Word table and the PDF table can
    never print the same amount two ways."""
    try:
        return f"₦{int(amount or 0):,}"
    except (TypeError, ValueError):
        return "₦0"


def _printable_payee(row: dict) -> dict:
    """One payee row as both exports print it — the twin of `_printable_attendee`.

    Every column, unmasked. That is a deliberate suspension of W-REP-006's "account
    numbers masked outside the role" for this one surface, taken as a product decision
    and written down in W-REP-015.1 with what it costs: a facts version is immutable,
    so an account number that lands in one stays there for the life of the report.

    There is no `unmasked` parameter on purpose. A masking flag here would make an
    export's *content* depend on who pressed the button, and the whole point of the
    roster and the payee table travelling on the facts document is that they do not.
    """
    return {
        "full_name": row.get("full_name") or "",
        "sex": row.get("sex") or "",
        "sex_label": _SEX_LABELS.get(row.get("sex") or "", row.get("sex") or ""),
        "designation": row.get("designation") or "",
        "phone": row.get("phone") or "",
        "account_name": row.get("account_name") or "",
        "account_number": row.get("account_number") or "",
        "bank_name": row.get("bank_name") or "",
        "amount": row.get("amount") or 0,
        "amount_label": _naira(row.get("amount")),
        "signature_present": bool(row.get("signature_present")),
    }


def _cited_payment_sheets(items: list) -> list:
    """The payment sheets among a set of evidence items — what the financial-PII audit
    rows count, and the one test that greps them for an account number reads."""
    return [i for i in (items or []) if isinstance(i, dict) and i.get("kind") == _PAYMENT_EVIDENCE_KIND]


def _audit_payment_evidence(requester: Any, report: Any, items: list, *, verb: Any, ip=None, **metadata) -> None:
    """Record a report's touch of payment data in the **financial-PII audit class**.

    This is the half of W-REP-006 that survives W-REP-015.1. The masking was lifted for
    reports by decision; the auditing was not, and a payment sheet now has a second way
    to be read — through a report rather than through the payments tool — so the audit
    trail has to follow it there or it stops being a trail.

    The row is written against `_PAYMENT_ENTITY`, not `_REPORT_ENTITY`, on purpose: a
    query for "who looked at financial PII" is a query over one entity type, and a row
    filed under the report would not appear in it.

    **No account number and no phone number may enter `metadata`** — only ids and
    counts. W-REP-013 says no audit row quotes an account number and that clause was
    not suspended; `test_the_audit_row_names_the_sheet_and_not_the_account` holds it.
    """
    sheets = _cited_payment_sheets(items)
    if not sheets:
        return
    AuditService.record(
        actor=requester,
        verb=verb,
        entity_type=_PAYMENT_ENTITY,
        entity_id="",
        metadata={
            "via": "report",
            "report": str(report.id),
            "template": report.template,
            "sheets": [str(i.get("id") or "") for i in sheets],
            "payees": sum(len(i.get("payee_rows") or []) for i in sheets),
            "masked": False,
            **metadata,
        },
        ip=ip,
    )


def _attach_sheet_images(evidence: list) -> None:
    """Resolve each cited sheet's pages to bytes, in place, for both renderers.

    The facts document carries only media **ids** (a stored facts version must not
    grow a megabyte of JPEG per page), so the image is fetched here, at render time,
    through the media seam. One read serves both formats: python-docx needs bytes and
    the WeasyPrint template needs a `src`, so each page carries `image_bytes` and a
    `data_uri` built from the same blob.

    A data URI rather than a signed URL on purpose. The URL would expire, and it would
    make a printed report depend on object storage being reachable at the moment
    somebody opened it — the same reason the roster travels on the facts document
    rather than being queried back out of `monitoring`.

    A page whose object has vanished is dropped rather than raising: a missing
    photograph must cost its own page, never the whole export.
    """
    wanted = [str(page.get("media_id")) for item in evidence for page in (item.get("sheet_images") or []) if page.get("media_id")]
    if not wanted:
        return
    meta = MediaService.describe_many(wanted)
    for item in evidence:
        pages = []
        for page in item.get("sheet_images") or []:
            media_id = str(page.get("media_id") or "")
            blob = MediaService.read_bytes(media_id) if media_id else None
            if not blob:
                continue
            mime = (meta.get(media_id) or {}).get("mime") or "image/jpeg"
            pages.append(
                {
                    "page_number": page.get("page_number"),
                    "image_bytes": blob,
                    "data_uri": f"data:{mime};base64," + base64.b64encode(blob).decode("ascii"),
                }
            )
        if pages:
            item["sheet_images"] = pages
        else:
            item.pop("sheet_images", None)


def _attach_sheet_urls(items: list) -> None:
    """Sign each cited sheet's pages for display, in place.

    The picker's counterpart to `_attach_sheet_images`, and deliberately a different
    shape: a screen is online and wants a thumbnail it can lazy-load, while an export
    must embed the bytes so the document still shows the sheet a year from now. Sharing
    one helper would have meant either megabytes of base64 in a JSON list or an expiring
    URL printed into a Word file.

    A page whose object has vanished is dropped, so the picker shows the pages it can
    actually display rather than a row of broken images.
    """
    wanted = [str(page.get("media_id")) for item in items for page in (item.get("sheet_images") or []) if page.get("media_id")]
    if not wanted:
        return
    urls = MediaService.resolve_display_urls(wanted)
    for item in items:
        pages = []
        for page in item.get("sheet_images") or []:
            found = urls.get(str(page.get("media_id") or ""))
            if not found:
                continue
            pages.append({**page, "url": found.get("url", ""), "thumbnail_url": found.get("thumbnail_url") or found.get("url", "")})
        item["sheet_images"] = pages


def _evidence_key(item: Any) -> str:
    if not isinstance(item, dict):
        return ""
    return f"{item.get('kind')}:{item.get('id')}"


def _evidence_candidates(document: dict, path: str) -> list:
    return [c for c in (dig(document, path) or []) if isinstance(c, dict)]


def _normalize_evidence(document: dict, path: str, value: Any) -> tuple:
    """A submitted selection → `(snapshots, error | None)`.

    Accepts `["attendance_session:<uuid>"]`, `[{"kind":…, "id":…}]` or full snapshots,
    so the FE can post whichever it has. Every item must be either a candidate in the
    current facts document or an uploaded media object (REP-02's photos and flyers,
    which no facts builder can enumerate — nothing in the data model anchors a file to
    a project) — anything else is refused rather than printed as evidence.
    """
    if value is None:
        value = []
    if not isinstance(value, (list, tuple)):
        return None, {"success": False, "message": "A means-of-verification selection is a list of items.", "error_code": "VALIDATION_ERROR"}

    candidates = {_evidence_key(c): c for c in _evidence_candidates(document, path)}
    snapshots, seen = [], set()
    for raw in value:
        if isinstance(raw, str):
            kind, _, ident = raw.partition(":")
            item = {"kind": kind.strip(), "id": ident.strip(), "label": "", "date": None}
        elif isinstance(raw, dict):
            item = {"kind": str(raw.get("kind") or "").strip(), "id": str(raw.get("id") or "").strip(), "label": raw.get("label") or "", "date": raw.get("date")}
        else:
            return None, {"success": False, "message": "Each means of verification is an item, not a bare value.", "error_code": "VALIDATION_ERROR"}
        if not item["kind"] or not item["id"]:
            return None, {"success": False, "message": "Each means of verification needs a kind and an id.", "error_code": "VALIDATION_ERROR"}

        key = _evidence_key(item)
        if key in seen:
            continue
        candidate = candidates.get(key)
        if candidate:
            snapshot = {"kind": item["kind"], "id": item["id"], "label": candidate.get("label") or "", "date": candidate.get("date")}
        elif item["kind"] == _MEDIA_EVIDENCE_KIND:
            # `describe`, not `get`: citing a file needs its existence and its name,
            # not a signed URL — so the editor keeps working when object storage is
            # unreachable, and no round trip is spent on a checkbox.
            media = MediaService.describe(item["id"])
            if not media["success"]:
                return None, {"success": False, "message": "That file could not be found — upload it before citing it as evidence.", "error_code": "NOT_FOUND"}
            snapshot = {"kind": _MEDIA_EVIDENCE_KIND, "id": item["id"], "label": item["label"] or media["data"]["original_filename"], "date": None}
        else:
            return None, {"success": False, "message": "That is not one of this report's means of verification. Regenerate the facts if the record is new.", "error_code": "VALIDATION_ERROR"}
        snapshots.append(snapshot)
        seen.add(key)
    return snapshots, None


_SCOPE_ANCHOR_LABELS = {"tracker_row": "activity", "transition_row": "roadmap activity", "activity_title": "activity title"}

_ROLLUP_SCOPE_INPUTS = ("communities", "community", "state", "lga", "submitted_by")


def _is_uuid(value: Any) -> bool:
    import uuid

    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def _normalize_rollup_scope(requester: Any, scope: dict, project_id: Any) -> tuple:
    """Whitelist, validate and label a roll-up's scope (phase 38, W-REP-012).

    A weekly or monthly report is generated over the period's approved activity
    reports for the whole project, a **state**, an **LGA**, chosen **communities**
    (the legacy single `community` is one of them) or one **officer** — the three
    geographic keys are mutually exclusive; the officer combines with any of them.
    Every id is resolved through the owning seam so an out-of-reach community or a
    stranger reads `NOT_FOUND`, and the human label ("LGA: Nassarawa", "3
    communities: …", "Officer: Amina Bello") is written **once**, here, with names —
    the lists, the editor and the export letterhead all print it rather than
    re-resolving ids they cannot see.

    Returns `(clean_scope, None)` or `(None, error)`.
    """
    from projects.services import CommunityService
    from refdata.services import names_by_ids

    from .facts import scope_community_ids

    User = get_user_model()
    ids = scope_community_ids(scope)
    geo = [k for k in ("state", "lga") if scope.get(k)] + (["communities"] if ids else [])
    if len(geo) > 1:
        return None, {"success": False, "message": "Choose one geographic scope: a state, an LGA, or communities.", "error_code": "VALIDATION_ERROR"}
    for key in ("state", "lga", "submitted_by"):
        if scope.get(key) and not _is_uuid(scope[key]):
            return None, {"success": False, "message": f"Invalid {key.replace('_', ' ')} reference.", "error_code": "VALIDATION_ERROR"}
    listed = CommunityService.list_communities(requester, project_id=project_id)
    rows = listed["data"] if listed["success"] else []
    by_id = {c["id"]: c for c in rows}

    clean: dict = {}
    label = "Whole project"
    if ids:
        if any(i not in by_id for i in ids):
            return None, {"success": False, "message": "Community not found on this project.", "error_code": "NOT_FOUND"}
        clean["communities"] = ids
        if len(ids) == 1:
            clean["community"] = ids[0]
        names = sorted(by_id[i]["settlement_name"] for i in ids)
        label = names[0] if len(names) == 1 else f"{len(names)} communities: {', '.join(names)}"
    elif scope.get("lga"):
        lga = str(scope["lga"])
        if not any(str(c.get("lga")) == lga for c in rows):
            return None, {"success": False, "message": "That LGA has no communities on this project.", "error_code": "NOT_FOUND"}
        clean["lga"] = lga
        label = f"LGA: {names_by_ids('lga', [lga]).get(lga) or lga}"
    elif scope.get("state"):
        state = str(scope["state"])
        if not any(str(c.get("state")) == state for c in rows):
            return None, {"success": False, "message": "That state has no communities on this project.", "error_code": "NOT_FOUND"}
        clean["state"] = state
        label = f"State: {names_by_ids('state', [state]).get(state) or state}"
    if scope.get("submitted_by"):
        uid = str(scope["submitted_by"])
        if not ReportInstance.objects.filter(project_id=project_id, source=ReportSource.FIELD, submitted_by_id=uid).exists():
            return None, {"success": False, "message": "That officer has filed no field reports on this project.", "error_code": "NOT_FOUND"}
        clean["submitted_by"] = uid
        officer = f"Officer: {_actor_name(User.objects.filter(id=uid).first()) or uid}"
        label = officer if label == "Whole project" else f"{label} · {officer}"
    clean["label"] = label
    return clean, None


def _validate_scope_anchors(requester: Any, spec, scope: dict, project_id: Any) -> Optional[dict]:
    """Refuse a template's required scope anchor when it is missing or unreachable.

    Returns an error envelope, or None when the scope is good. Resolution goes
    through the owning module's read seam, so an anchor the caller has no scope for
    reads as not-found rather than leaking its existence.
    """
    from monitoring.services import MonitoringFactsService

    required = list(spec.scope_fields)
    if spec.scope_any_of:
        present = [f for f in spec.scope_any_of if scope.get(f)]
        if len(present) != 1:
            labels = ", ".join(_SCOPE_ANCHOR_LABELS.get(f, f.replace("_", " ")) for f in spec.scope_any_of)
            noun = "one of" if not present else "only one of"
            return {"success": False, "message": f"This template needs exactly {noun}: {labels}.", "error_code": "VALIDATION_ERROR"}
        required.append(present[0])

    for field in required:
        value = scope.get(field)
        label = _SCOPE_ANCHOR_LABELS.get(field, field.replace("_", " "))
        if not value:
            return {"success": False, "message": f"This template needs an {label} to report on.", "error_code": "VALIDATION_ERROR"}
        if field in ("tracker_row", "transition_row"):
            lookup = MonitoringFactsService.tracker_row if field == "tracker_row" else MonitoringFactsService.transition_row
            row = lookup(requester, project_id, value)
            if not row:
                return {"success": False, "message": "That activity was not found on this project.", "error_code": "NOT_FOUND"}
            # The activity fixes the community; carrying it makes every downstream
            # narrowing (and the community-hub list filter) work without a re-lookup.
            scope[field] = str(value)
            scope.setdefault("community", row["community"])
        if field == "activity_title":
            # An unplanned activity is anchored by its community instead of a plan row
            # (W-REP-008): the GESI block has nowhere else to look.
            scope["activity_title"] = str(value).strip()
            if not scope.get("community"):
                return {"success": False, "message": "An unplanned activity needs the community it happened in.", "error_code": "VALIDATION_ERROR"}
    return None


def _facts_build_stalled(report: ReportInstance) -> bool:
    """Has a queued/running facts build gone quiet for longer than we'll wait?

    A build can vanish rather than fail: the broker drops the message, the worker is
    down, or it is running code that predates the task and discards it as
    unregistered. The instance then sits at `pending` with no error to show — and the
    progress bar and disabled Regenerate button both read as "still working", so the
    author has no way back. Treating a silent build as stalled turns that dead end
    into a retry (W-REP-002, FR-W-070 step 1).

    Deliberately derived on read rather than written by a sweeper: it is a statement
    about elapsed time, so it becomes true on its own and stops being true the moment
    a real build reports progress.
    """
    if report.state == ReportState.APPROVED or report.facts_state not in (FactsState.PENDING, FactsState.BUILDING):
        return False
    progress = report.facts_progress or {}
    marker = progress.get("started_at") or progress.get("queued_at")
    if not marker:
        # Pre-existing rows queued before `queued_at` was recorded: fall back to the
        # row's own clock rather than calling an unmeasurable build healthy forever.
        marker_dt = report.updated_at or report.created_at
    else:
        from django.utils.dateparse import parse_datetime

        marker_dt = parse_datetime(marker)
    if not marker_dt:
        return False
    return (_now() - marker_dt).total_seconds() > settings.REPORT_FACTS_BUILD_TIMEOUT_SECONDS


def _print_value(value: Any) -> Any:
    """A prefilled value as it should read in the PDF.

    The API hands the editor raw JSON values so it can render its own controls, but
    a template printing a `list` straight out would put a Python repr
    (`['Unguwar Rimi']`) into a document that leaves the platform. Lists become a
    comma-separated line; everything else is left for the template to render.
    """
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return value


def _printable_prefill(row: dict) -> dict:
    return {**row, "value": _print_value(row.get("value")), "deterministic_value": _print_value(row.get("deterministic_value"))}


def _printable_grid(grid: dict) -> dict:
    """Flatten a grid's keyed cells into a list aligned to its columns.

    Django templates cannot index a dict by a loop variable, and inventing a filter
    for one table is worse than handing the template the order it needs.
    """
    rows = []
    for row in grid["rows"]:
        rows.append(
            {
                **row,
                "printable_cells": [{**_printable_prefill(row["cells"][column["key"]]), "numeric": column["kind"] != "text"} for column in grid["columns"] if column["key"] in row["cells"]],
            }
        )
    return {**grid, "rows": rows}


def _load_report(report_id: Any, template: str = "", *, lock: bool = False):
    """Load an instance, optionally constrained to the template segment of the URL
    (so `/reports/weekly/<monthly id>` is a 404, not another template's report)."""
    qs = ReportInstance.objects.filter(id=report_id)
    if template:
        qs = qs.filter(template=template)
    if lock:
        qs = qs.select_for_update()
    return qs.select_related("project").first()


class ReportService:
    """Narrative-report authoring (W-REP-001..005)."""

    # -- registry / read ---------------------------------------------------- #
    @staticmethod
    def templates(requester: Any) -> dict:
        """The Reports Studio gallery (W-REP-001)."""
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        from . import templates_registry

        gallery = templates_registry.gallery()
        for card in gallery:
            if card["template"] == ReportTemplate.PROJECT_SYNTHESIS:
                # W-REP-011: drafted with AI or not at all — the tile locks with the tier.
                card["available"] = card["available"] and draft_enabled()
                card["requires_ai"] = True
        return {"success": True, "message": "Report templates.", "data": gallery}

    @staticmethod
    def scope_options(requester: Any, template: str, project_id: Any) -> dict:
        """Selectable values for a template's scope anchors — what the create dialog
        offers before an instance exists (REP-05 needs an activity chosen up front).

        Keyed by anchor field so a template declaring several needs no new endpoint.
        """
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        from . import templates_registry

        spec = templates_registry.spec(template)
        if spec is None:
            return {"success": False, "message": "Unknown report template.", "error_code": "NOT_FOUND"}
        if not project_id:
            return {"success": False, "message": "A project is required.", "error_code": "VALIDATION_ERROR"}

        from projects.services import ProjectService

        project = ProjectService.get_project(requester, project_id)
        if not project["success"]:
            return project

        from monitoring.services import MonitoringFactsService

        options: dict[str, list] = {}
        for field in (*spec.scope_fields, *spec.scope_any_of):
            if field == "tracker_row":
                options[field] = MonitoringFactsService.tracker_row_options(requester, project["data"]["id"])
            elif field == "transition_row":
                # The roadmap's rows, shaped like the tracker options so one picker
                # serves both anchors (W-REP-008).
                options[field] = [
                    {
                        "row_id": d["row_id"],
                        "activity": d["deliverable"],
                        "community": d["community"],
                        "community_name": d["community_name"],
                        "start_date": d["activity_date"],
                        "end_date": d["activity_date"],
                        "status": d["status"],
                    }
                    for d in MonitoringFactsService.transition_deliverables(requester, project["data"]["id"])
                    if d["row_id"]
                ]
        return {"success": True, "message": "Scope options.", "data": options}

    @staticmethod
    def source_preview(requester: Any, template: str, params: dict) -> dict:
        """What a roll-up would be generated from, before it exists (W-REP-012): the
        approved activity reports the period and scope match, how many are still in
        review, and which communities in scope have reported. The create dialog reads
        it live, so a manager sees "0 approved" *before* creating an empty weekly.

        Same whitelist and resolution as `create_report`, same query as the builder.
        """
        from django.db.models import Count

        from projects.services import ProjectService

        from . import templates_registry
        from .facts import approved_reports_qs, resolve_scope_communities

        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        spec = templates_registry.spec(template)
        if spec is None or not spec.rollup:
            return {"success": False, "message": "That template is not generated from activity reports.", "error_code": "NOT_FOUND"}
        project = ProjectService.get_project(requester, params.get("project"))
        if not project["success"]:
            return project
        period_start, period_end = params.get("period_start"), params.get("period_end")
        if not period_start or not period_end:
            return {"success": False, "message": "A reporting period is required.", "error_code": "VALIDATION_ERROR"}
        if str(period_end) < str(period_start):
            return {"success": False, "message": "The period ends before it starts.", "error_code": "VALIDATION_ERROR"}
        scope, scope_error = _normalize_rollup_scope(requester, {k: v for k, v in params.items() if k in _ROLLUP_SCOPE_INPUTS and v}, project["data"]["id"])
        if scope_error:
            return scope_error

        from projects.services import CommunityService

        listed = CommunityService.list_communities(requester, project_id=project["data"]["id"])
        in_scope = resolve_scope_communities(listed["data"] if listed["success"] else [], scope)
        common = dict(
            project_id=project["data"]["id"], period_start=period_start, period_end=period_end, templates=[ReportTemplate.ACTIVITY], scope=scope, sources=[ReportSource.FIELD, ReportSource.WEB]
        )
        approved = approved_reports_qs(requester, **common)
        pending = approved_reports_qs(requester, states=[ReportState.DRAFTING, ReportState.IN_REVIEW], **common)
        by_community = {str(r["community_id"]): r["n"] for r in approved.filter(community__isnull=False).values("community_id").annotate(n=Count("id"))}
        return {
            "success": True,
            "message": "Source preview.",
            "data": {
                "template": template,
                "scope_label": scope["label"],
                "approved": approved.count(),
                "in_review": pending.count(),
                "communities_in_scope": len(in_scope) if not scope.get("submitted_by") else len(by_community),
                "communities_reporting": len([c for c in in_scope if c["id"] in by_community]) if not scope.get("submitted_by") else len(by_community),
                "by_community": [{"id": c["id"], "name": c["settlement_name"], "approved": by_community.get(c["id"], 0)} for c in in_scope],
            },
        }

    @staticmethod
    def list_reports(requester: Any, template: str, filters: Optional[dict] = None) -> dict:
        """Instance list for one template, newest period first (the state-chip list)."""
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        if template not in ReportTemplate.values:
            return {"success": False, "message": "Unknown report template.", "error_code": "NOT_FOUND"}
        filters = filters or {}
        qs = scope_to_projects(requester, ReportInstance.objects.filter(template=template).select_related("project"))
        if filters.get("project"):
            qs = qs.filter(project_id=filters["project"])
        if filters.get("state"):
            qs = qs.filter(state=filters["state"])
        if filters.get("community"):
            qs = qs.filter(_community_scope_q(filters["community"]))
        if filters.get("search"):
            from common.search import search_q

            # Phase 52: title, project, community and who prepared it.
            qs = qs.filter(search_q(filters["search"], ["title", "prepared_by", "project__name", "community__settlement_name"]))
        return {"success": True, "message": "Reports.", "data": [ReportService._summary(r) for r in qs]}

    @staticmethod
    def official_pool(requester: Any, filters: Optional[dict] = None) -> dict:
        """The official pool (ADD-REP §1.1): instances across every template.

        Approved-only by default — the pool is precisely the set of reports that may
        leave the platform (architecture §7.5). `state=drafting|in_review|all` widens it
        to the pipeline behind the pool, which is what a manager wants when asking what
        is still unsigned.

        The period filter is an **overlap**, not containment: a report is in a window if
        any part of its reporting period falls inside it, which is how somebody looking
        for "reports covering March" means the question.
        """
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        filters = filters or {}

        qs = scope_to_projects(requester, ReportInstance.objects.select_related("project"))
        state = (str(filters.get("state") or "")).strip() or ReportState.APPROVED
        if state != "all":
            if state not in ReportState.values:
                return {"success": False, "message": "Unknown report state.", "error_code": "VALIDATION_ERROR"}
            qs = qs.filter(state=state)
        template = (str(filters.get("template") or "")).strip()
        if template:
            if template not in ReportTemplate.values:
                return {"success": False, "message": "Unknown report template.", "error_code": "NOT_FOUND"}
            qs = qs.filter(template=template)
        if filters.get("project"):
            qs = qs.filter(project_id=filters["project"])
        if filters.get("community"):
            qs = qs.filter(_community_scope_q(filters["community"]))
        if filters.get("period_from"):
            qs = qs.filter(period_end__gte=filters["period_from"])
        if filters.get("period_to"):
            qs = qs.filter(period_start__lte=filters["period_to"])

        reports = [ReportService._summary(r) for r in qs]
        return {
            "success": True,
            "message": "Official pool.",
            "data": {"state": state, "count": len(reports), "reports": reports},
        }

    # -- official-pool tabular export (W-SYS-031) --------------------------- #
    @staticmethod
    def _export_qs(requester: Any, filters: Optional[dict] = None):
        """Approved instances only, whatever the caller filtered by — in the caller's
        visible projects (phase 53).

        An export leaves the platform, so it computes from the reviewed pool even when
        the surface it was launched from was showing drafts (§7.5).
        """
        filters = filters or {}
        qs = scope_to_projects(requester, ReportInstance.objects.select_related("project").filter(state=ReportState.APPROVED))
        if filters.get("template") in ReportTemplate.values:
            qs = qs.filter(template=filters["template"])
        if filters.get("project"):
            qs = qs.filter(project_id=filters["project"])
        if filters.get("period_from"):
            qs = qs.filter(period_end__gte=filters["period_from"])
        if filters.get("period_to"):
            qs = qs.filter(period_start__lte=filters["period_to"])
        return qs

    @staticmethod
    def export_count(requester: Any, filters: Optional[dict] = None) -> int:
        return ReportService._export_qs(requester, filters).count()

    @staticmethod
    def export_rows(requester: Any, filters: Optional[dict] = None):
        """(headers, rows) for the official-pool export — metadata and provenance, not
        the prose: a spreadsheet of narrative bodies is not a thing anyone reads."""
        headers = ["template", "project", "title", "period_start", "period_end", "state", "prepared_by", "approved_by", "approved_at", "facts_version"]
        rows = []
        for report in ReportService._export_qs(requester, filters):
            approvals = report.approvals or []
            rows.append(
                {
                    "template": report.get_template_display(),
                    "project": report.project.name if report.project_id else "",
                    "title": report.title,
                    "period_start": str(report.period_start),
                    "period_end": str(report.period_end),
                    "state": report.get_state_display(),
                    "prepared_by": report.prepared_by,
                    "approved_by": ", ".join(a.get("signatory_name") or a.get("user_name") or "" for a in approvals),
                    "approved_at": approvals[-1].get("at", "") if approvals else "",
                    "facts_version": report.current_facts_version,
                }
            )
        return headers, rows

    @staticmethod
    def get_report(requester: Any, report_id: Any, template: str = "") -> dict:
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        return {"success": True, "message": "Report.", "data": ReportService._detail(requester, report)}

    # -- create / update --------------------------------------------------- #
    @staticmethod
    def create_report(requester: Any, template: str, data: dict, ip=None) -> dict:
        """Create an instance for a period/scope and kick off facts assembly
        (FR-W-070 step 1). The body starts as empty rich text — no AI affordances
        exist in this phase, and none are needed for the flow to complete.

        The row is committed *before* the build is enqueued — a worker that dequeues
        while the creating transaction is still open would not see the instance and
        would leave it pending forever.
        """
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        from . import templates_registry
        from .facts import FACTS_BUILDERS

        spec = templates_registry.spec(template)
        if spec is None or template not in FACTS_BUILDERS:
            return {"success": False, "message": "That report template is not available yet.", "error_code": "NOT_FOUND"}

        from projects.services import ProjectService

        project = ProjectService.get_project(requester, data.get("project"))
        if not project["success"]:
            return project

        period_start, period_end = data.get("period_start"), data.get("period_end")
        if not period_start or not period_end:
            return {"success": False, "message": "A reporting period is required.", "error_code": "VALIDATION_ERROR"}
        if str(period_end) < str(period_start):
            return {"success": False, "message": "The period ends before it starts.", "error_code": "VALIDATION_ERROR"}

        scope = {k: v for k, v in (data.get("scope") or {}).items() if v}
        if template == ReportTemplate.PROJECT_SYNTHESIS:
            # W-REP-011: the scope *is* the filter the synthesis was generated from.
            # Kept to the keys the builder reads, coerced to strings, so a stray
            # filter key can never become a claim in the facts.
            if not draft_enabled():
                return {"success": False, "message": "A synthesis report is drafted with AI, which is not enabled on this instance.", "error_code": "SERVICE_UNAVAILABLE"}
            templates = scope.get("templates") or []
            if isinstance(templates, str):
                templates = [t for t in templates.split(",") if t]
            bad = [t for t in templates if t not in ("weekly", "monthly", "activity")]
            if bad:
                return {"success": False, "message": f"Unknown field-report template(s): {', '.join(bad)}.", "error_code": "VALIDATION_ERROR"}
            scope = {**{k: str(scope[k]) for k in ("community", "lga", "state", "submitted_by") if scope.get(k)}, "templates": sorted(set(templates))}
        if spec.rollup:
            # W-REP-012: a roll-up's scope is the filter its digest is built from —
            # whitelisted, resolved and labelled once (see `_normalize_rollup_scope`).
            scope, scope_error = _normalize_rollup_scope(requester, {k: v for k, v in scope.items() if k in _ROLLUP_SCOPE_INPUTS}, project["data"]["id"])
            if scope_error:
                return scope_error
        elif scope.get("community"):
            from projects.services import CommunityService

            community = CommunityService.get_community(requester, scope["community"])
            if not community["success"]:
                return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
            scope["community"] = str(scope["community"])

        # A template may declare an anchor its facts are meaningless without — REP-05
        # headers itself from a tracker activity, so a missing or out-of-scope one is
        # refused at creation rather than producing an empty report (W-REP-002).
        scope_error = _validate_scope_anchors(requester, spec, scope, project["data"]["id"])
        if scope_error:
            return scope_error

        with transaction.atomic():
            report = ReportInstance.objects.create(
                template=template,
                project_id=project["data"]["id"],
                period_start=period_start,
                period_end=period_end,
                scope=scope,
                title=(data.get("title") or "").strip(),
                prepared_by=(data.get("prepared_by") or "").strip() or _actor_name(requester),
                sections=templates_registry.blank_sections(spec),
                facts_state=FactsState.PENDING,
                source=ReportSource.SYNTHESIS if template == ReportTemplate.PROJECT_SYNTHESIS else ReportSource.WEB,
                community_id=scope.get("community") or None,
                created_by=requester if getattr(requester, "pk", None) else None,
            )
            AuditService.record(
                actor=requester,
                verb=AuditVerb.CREATE,
                entity_type=_REPORT_ENTITY,
                entity_id=report.id,
                metadata={"template": template, "project": str(report.project_id), "period": f"{period_start}..{period_end}", "scope": scope},
                ip=ip,
            )
        ReportService._enqueue_facts_build(report)
        report.refresh_from_db()
        return {"success": True, "message": "Report created; facts are assembling.", "http_status": 201, "data": ReportService._detail(requester, report)}

    @staticmethod
    def update_report(requester: Any, report_id: Any, data: dict, ip=None, template: str = "") -> dict:
        """Save the editor: prose sections, prefilled-element edits, header fields.

        Every save re-runs the numeric post-check over the whole body, so a flag
        appears the moment an ungrounded numeral is typed and disappears the moment
        it is corrected (W-REP-003).

        A period change rebuilds the facts, and that build is enqueued only after the
        save has committed — a worker must never dequeue ahead of the row it reads.
        """
        result, rebuild = ReportService._apply_update(requester, report_id, data, ip=ip, template=template)
        if rebuild is not None:
            ReportService._enqueue_facts_build(rebuild)
            rebuild.refresh_from_db()
            result["data"] = ReportService._detail(requester, rebuild)
        return result

    @staticmethod
    @transaction.atomic
    def _apply_update(requester: Any, report_id: Any, data: dict, ip=None, template: str = "") -> tuple:
        """The committed half of `update_report` → `(result, report-to-rebuild | None)`.

        Split out so the row lock lives inside a transaction while the facts build is
        dispatched outside it.
        """
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth, None
        report = _load_report(report_id, template, lock=True)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}, None
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report."), None
        if report.state == ReportState.APPROVED:
            return {"success": False, "message": "An approved report is part of the official pool and can no longer be edited.", "error_code": "INVALID_TRANSITION"}, None
        if report.state == ReportState.SUPERSEDED:
            return {"success": False, "message": "This report was superseded by a correction from the field; edit the replacement.", "error_code": "INVALID_TRANSITION"}, None

        from . import templates_registry

        spec = templates_registry.spec(report.template)
        changed: list[str] = []

        # -- prose sections ------------------------------------------------- #
        sections = dict(report.sections or {})
        for key, patch in (data.get("sections") or {}).items():
            if key not in spec.section_keys:
                return {"success": False, "message": f"Unknown section '{key}'.", "error_code": "VALIDATION_ERROR"}, None
            body = {**templates_registry.blank_section_body(), **(sections.get(key) or {})}
            if "text" in (patch or {}):
                new_text = patch.get("text") or ""
                # A human rewriting a machine draft does not erase the fact that a
                # machine wrote it — `ai_drafted` stays true and the edit is recorded
                # beside it, so the approval audit describes what actually happened.
                if body.get("ai_drafted") and new_text != body.get("text"):
                    body["edited_after_draft"] = True
                # Same reasoning for a field worker's words (W-REP-008): the reviewer's
                # edit is recorded beside them, and `submitted_text` keeps the original.
                if body.get("field_authored") and new_text != body.get("text"):
                    body["edited_after_submission"] = True
                body["text"] = new_text
                changed.append(f"sections.{key}")
            sections[key] = body
        report.sections = sections

        # -- prefilled-element edits (W-REP-005) ---------------------------- #
        document = ReportService._current_document(report)
        overrides = {o["path"]: dict(o) for o in (report.prefill_overrides or [])}
        for edit in data.get("prefill_overrides") or []:
            path = (edit.get("path") or "").strip()
            element = spec.prefill_element(path)
            if element is None:
                return {"success": False, "message": f"'{path}' is not a prefilled element of this template.", "error_code": "VALIDATION_ERROR"}, None
            if edit.get("reset"):
                overrides.pop(path, None)
                changed.append(f"prefill.{path}:reset")
                continue
            justification = (edit.get("justification") or "").strip()
            # A manual element has no deterministic value to depart from, so demanding
            # a justification for supplying one would be asking why a blank was filled.
            if element.justify and not element.manual and not justification:
                return {
                    "success": False,
                    "message": f"Editing “{element.label}” requires a justification — the deterministic value is kept alongside it.",
                    "error_code": "VALIDATION_ERROR",
                }, None
            value, deterministic = edit.get("value"), dig(document, path)
            if element.kind == "evidence":
                # A selection is validated against the candidates and stored as
                # snapshots; the candidate list itself is the menu it was chosen from,
                # not a value the report departs from, so nothing deterministic is kept.
                value, invalid = _normalize_evidence(document, path, value)
                deterministic = None
            else:
                invalid = _validate_prefill_value(element, value)
            if invalid:
                return invalid, None
            overrides[path] = {
                "path": path,
                "deterministic_value": deterministic,
                "edited_value": value,
                "justification": justification,
                "actor": str(requester.pk) if getattr(requester, "pk", None) else None,
                "actor_name": _actor_name(requester),
                "at": _now().isoformat(),
            }
            changed.append(f"prefill.{path}")
        report.prefill_overrides = [overrides[path] for path in sorted(overrides)]

        # -- header fields --------------------------------------------------- #
        for field in ("title", "prepared_by"):
            if field in data:
                setattr(report, field, (data.get(field) or "").strip())
                changed.append(field)

        rebuild = False
        if data.get("period_start") or data.get("period_end"):
            new_start = str(data.get("period_start") or report.period_start)
            new_end = str(data.get("period_end") or report.period_end)
            if new_end < new_start:
                return {"success": False, "message": "The period ends before it starts.", "error_code": "VALIDATION_ERROR"}, None
            if (new_start, new_end) != (str(report.period_start), str(report.period_end)):
                report.period_start, report.period_end = new_start, new_end
                changed.append("period")
                rebuild = True  # the facts document is period-keyed; it must be rebuilt

        ReportService._recheck(report, document=document)
        report.save()
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type=_REPORT_ENTITY, entity_id=report.id, metadata={"fields": sorted(set(changed))}, ip=ip)
        if changed:
            claimed = ReportService._claim_field_submission(requester, report, ip=ip)
            if claimed and not claimed["success"]:
                return claimed, None
        return {"success": True, "message": "Report saved.", "data": ReportService._detail(requester, report)}, (report if rebuild else None)

    @staticmethod
    @transaction.atomic
    def delete_report(requester: Any, report_id: Any, ip=None, template: str = "") -> dict:
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        if report.state == ReportState.APPROVED:
            return {"success": False, "message": "An approved report cannot be deleted.", "error_code": "INVALID_TRANSITION"}
        meta = {"template": report.template, "period": f"{report.period_start}..{report.period_end}"}
        report.delete()
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type=_REPORT_ENTITY, entity_id=report_id, metadata=meta, ip=ip)
        return {"success": True, "message": "Report deleted.", "data": None}

    # -- numeric post-check (W-REP-003) ------------------------------------- #
    @staticmethod
    @transaction.atomic
    def justify_flag(requester: Any, report_id: Any, section_key: str, numeral: str, justification: str, ip=None, template: str = "") -> dict:
        """Resolve a flag by justified override — the audited alternative to editing
        the prose (W-REP-003). The numeral stays in the text; the record of why it
        is allowed to stay travels with the section."""
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template, lock=True)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        if report.state == ReportState.APPROVED:
            return {"success": False, "message": "An approved report can no longer be edited.", "error_code": "INVALID_TRANSITION"}
        justification = (justification or "").strip()
        if not justification:
            return {"success": False, "message": "A justification is required to override a flagged number.", "error_code": "VALIDATION_ERROR"}

        sections = dict(report.sections or {})
        body = dict(sections.get(section_key) or {})
        if not body:
            return {"success": False, "message": f"Unknown section '{section_key}'.", "error_code": "VALIDATION_ERROR"}
        canonical = numeric_check.canonical(numeral)
        if canonical is None:
            return {"success": False, "message": "That is not a number.", "error_code": "VALIDATION_ERROR"}
        if not any(flag.get("canonical") == canonical for flag in body.get("flags") or []):
            return {"success": False, "message": "That number is not flagged on this section.", "error_code": "NOT_FOUND"}

        entry = {
            "numeral": numeral,
            "canonical": canonical,
            "justification": justification,
            "actor": str(requester.pk) if getattr(requester, "pk", None) else None,
            "actor_name": _actor_name(requester),
            "at": _now().isoformat(),
        }
        body["justifications"] = [j for j in (body.get("justifications") or []) if j.get("canonical") != canonical] + [entry]
        sections[section_key] = body
        report.sections = sections
        ReportService._recheck(report)
        report.save(update_fields=["sections", "updated_at"])
        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type=_REPORT_ENTITY,
            entity_id=report.id,
            metadata={"numeric_override": {"section": section_key, "numeral": numeral, "justification": justification}},
            ip=ip,
        )
        return {"success": True, "message": "Override justified.", "data": ReportService._detail(requester, report)}

    # -- facts assembly (W-REP-002) ----------------------------------------- #
    @staticmethod
    def regenerate_facts(requester: Any, report_id: Any, ip=None, template: str = "") -> dict:
        """Queue a fresh facts assembly. Never mutates a stored document: the build
        writes version n+1, whose diff against n is what the Studio shows."""
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        if report.state == ReportState.APPROVED:
            return {"success": False, "message": "An approved report keeps the facts version it was approved against.", "error_code": "INVALID_TRANSITION"}
        meta = {"facts": "regenerate", "from_version": report.current_facts_version}
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type=_REPORT_ENTITY, entity_id=report.id, metadata=meta, ip=ip)
        ReportService._enqueue_facts_build(report)
        report.refresh_from_db()
        return {"success": True, "message": "Facts assembly queued.", "http_status": 202, "data": ReportService._detail(requester, report)}

    @staticmethod
    def _enqueue_facts_build(report: ReportInstance) -> None:
        """Mark the instance queued and hand the build to Celery; with no broker
        reachable, run it inline so the flow still completes (the export-job
        precedent)."""
        ReportInstance.objects.filter(id=report.id).update(
            facts_state=FactsState.PENDING,
            facts_error="",
            # `queued_at` is what makes a build that no worker ever runs detectable —
            # `started_at` is only stamped once a worker actually picks the task up.
            facts_progress={"step": 0, "steps_total": 0, "step_label": "Queued", "queued_at": _now().isoformat(), "started_at": None, "finished_at": None},
        )
        from .tasks import build_report_facts

        try:
            build_report_facts.delay(str(report.id))
        except Exception:  # noqa: BLE001 — no broker: build now rather than leave it queued forever
            logger.warning("Could not enqueue facts build for report %s; building inline", report.id)
            ReportService.run_facts_build(report.id)

    @staticmethod
    def run_facts_build(report_id: Any) -> dict:
        """Task entry point: assemble facts and write the next version.

        The builder runs with the **author's** scope, not the clicking user's, so
        the same report always assembles the same document no matter who presses
        regenerate (geo scope is an input to the builder, and a report's facts must
        not depend on who refreshed them).
        """
        report = ReportInstance.objects.filter(id=report_id).first()
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}

        from . import facts as facts_mod

        started = _now()

        queued_at = (report.facts_progress or {}).get("queued_at")

        def progress(step: int, steps_total: int, label: str) -> None:
            ReportInstance.objects.filter(id=report.id).update(
                facts_state=FactsState.BUILDING,
                facts_progress={"step": step, "steps_total": steps_total, "step_label": label, "queued_at": queued_at, "started_at": started.isoformat(), "finished_at": None},
            )

        ReportInstance.objects.filter(id=report.id).update(facts_state=FactsState.BUILDING, facts_error="")
        try:
            document, builder_version = facts_mod.build_document(
                report.template,
                report.created_by,
                project_id=report.project_id,
                period_start=report.period_start,
                period_end=report.period_end,
                scope=report.scope or {},
                progress=progress,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Facts build failed for report %s", report_id)
            ReportInstance.objects.filter(id=report.id).update(facts_state=FactsState.FAILED, facts_error=str(exc)[:500])
            return {"success": False, "message": "Facts assembly failed.", "error_code": "INTERNAL_ERROR"}

        with transaction.atomic():
            report = ReportInstance.objects.select_for_update().get(id=report_id)
            version = report.current_facts_version + 1
            ReportFacts.objects.create(report=report, version=version, builder_version=builder_version, built_at=_now(), document=document)
            report.current_facts_version = version
            report.facts_state = FactsState.READY
            report.facts_error = ""
            report.facts_progress = {
                "step": facts_mod.FACTS_BUILDERS[report.template].steps_total,
                "steps_total": facts_mod.FACTS_BUILDERS[report.template].steps_total,
                "step_label": "Ready",
                "started_at": started.isoformat(),
                "finished_at": _now().isoformat(),
            }
            # Regeneration re-evaluates prose flags: a numeral grounded by the old
            # facts may not be grounded by the new ones.
            ReportService._recheck(report, document=document)
            ReportService._seed_anchored_evidence(report, document)
            report.save()

        AuditService.record(actor=report.created_by, verb=AuditVerb.CREATE, entity_type="reporting.ReportFacts", entity_id=report.id, metadata={"version": version, "builder_version": builder_version})
        return {"success": True, "message": "Facts assembled.", "data": {"version": version, "builder_version": builder_version}}

    @staticmethod
    def facts_diff(requester: Any, report_id: Any, from_version: Optional[int] = None, to_version: Optional[int] = None, template: str = "") -> dict:
        """The visible diff between two facts versions (W-REP-002). Defaults to the
        previous → current pair, which is what the post-regeneration banner shows."""
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")

        from . import templates_registry
        from .facts import diff_documents

        to_v = int(to_version) if to_version else report.current_facts_version
        from_v = int(from_version) if from_version else max(to_v - 1, 0)
        if to_v < 1:
            return {"success": False, "message": "This report has no facts versions yet.", "error_code": "NOT_FOUND"}
        newer = ReportFacts.objects.filter(report=report, version=to_v).first()
        if not newer:
            return {"success": False, "message": f"Facts version {to_v} not found.", "error_code": "NOT_FOUND"}
        older = ReportFacts.objects.filter(report=report, version=from_v).first() if from_v >= 1 else None

        diff = diff_documents(older.document if older else {}, newer.document)
        spec = templates_registry.spec(report.template)
        prefill_paths = {e.path for e in (spec.prefill if spec else ())}
        return {
            "success": True,
            "message": "Facts diff.",
            "data": {
                "from_version": from_v if older else None,
                "to_version": to_v,
                **diff,
                # Which prefilled elements the regeneration moved — the values the
                # editor highlights (FR-W-070 alternate flow).
                "affected_prefill_paths": sorted(p for p in diff["changed_paths"] if any(p == path or p.startswith(f"{path}.") for path in prefill_paths)),
            },
        }

    # -- AI drafting (SAD §7.3, FR-W-070 step 3) ---------------------------- #
    # Reporting calls *down* into `ai_gateway`; the gateway never calls back, so it
    # cannot write a draft into a report. Collection is therefore reporting's job,
    # and that is the honest shape: a machine draft is a suggestion, and the thing
    # that decides whether it lands is the thing holding the permission check, the
    # numeric post-check and the review gate.
    @staticmethod
    def draft_section(requester: Any, report_id: Any, section_key: str, ip=None, template: str = "") -> dict:
        """Queue a facts-grounded draft for one prose section.

        Deliberately **not** wrapped in a transaction around the gateway call: the
        AIDraftJob row must be committed before a worker can dequeue it, the same
        constraint the facts build already lives under.
        """
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        # Checked first, and before anything about this particular report: with the
        # tier absent the answer must be the same every time, not "your facts are
        # not ready" for a feature the instance does not have.
        if not draft_enabled():
            return {"success": False, "message": "AI drafting is not enabled on this instance.", "error_code": "SERVICE_UNAVAILABLE"}
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        if report.state == ReportState.APPROVED:
            return {"success": False, "message": "An approved report can no longer be edited.", "error_code": "INVALID_TRANSITION"}

        from . import templates_registry

        spec = templates_registry.spec(report.template)
        section = next((s for s in spec.sections if s.key == section_key), None)
        if section is None:
            return {"success": False, "message": f"Unknown section '{section_key}'.", "error_code": "VALIDATION_ERROR"}
        if not section.ai_draftable:
            return {"success": False, "message": f"“{section.label}” is not drafted from facts.", "error_code": "VALIDATION_ERROR"}
        # The whole contract is that the model writes only what the facts contain, so
        # there is nothing to draft from until the facts exist (W-REP-003).
        if report.facts_state != FactsState.READY or report.current_facts_version < 1:
            return {"success": False, "message": "The facts are still assembling — a draft is written from them.", "error_code": "VALIDATION_ERROR"}

        body = {**templates_registry.blank_section_body(), **(report.sections.get(section_key) or {})}
        job_state = (body.get("ai_job") or {}).get("status")
        if job_state in (DraftStatus.PENDING, DraftStatus.RUNNING):
            return {"success": True, "message": "A draft for this section is already running.", "data": ReportService._detail(requester, report)}

        result = AIGatewayService.draft_section(
            requester,
            permission=Permission.MANAGE_REPORTS,
            subject_id=report.id,
            report_template=report.template,
            # The entire payload: the facts document, and the three fields of the
            # section brief. Nothing about the report, the project, the author or the
            # underlying submissions reaches the model (the gateway whitelists this
            # again on its side — the guardrail does not rely on this caller).
            section_spec={"key": section.key, "label": section.label, "help_text": section.help_text},
            facts_document=ReportService._current_document(report),
            facts_version=report.current_facts_version,
            ip=ip,
        )
        if not result["success"]:
            return result

        job = result["data"]
        with transaction.atomic():
            report = ReportInstance.objects.select_for_update().get(id=report.id)
            sections = dict(report.sections or {})
            body = {**templates_registry.blank_section_body(), **(sections.get(section_key) or {})}
            body["ai_job"] = {"id": job["id"], "status": DraftStatus.PENDING, "requested_at": _now().isoformat(), "error": ""}
            # A worker normally finishes long after this returns and the Studio
            # collects by polling — but the inline fallback (no broker) hands back a
            # job that is already done, so land it here rather than making the
            # caller poll for something that has already happened.
            finished = job["status"] in (DraftStatus.DONE, DraftStatus.FAILED)
            sections[section_key] = ReportService._land_draft(body, job, approved=False) if finished else body
            report.sections = sections
            if finished:
                ReportService._recheck(report)
            report.save(update_fields=["sections", "updated_at"])
            AuditService.record(
                actor=requester,
                verb=AuditVerb.UPDATE,
                entity_type=_REPORT_ENTITY,
                entity_id=report.id,
                metadata={"ai_draft_requested": {"section": section_key, "job": job["id"], **{k: job[k] for k in ("model_tag", "prompt_version", "facts_version")}}},
                ip=ip,
            )
        return {"success": True, "message": f"Drafting “{section.label}”.", "http_status": 202, "data": ReportService._detail(requester, report)}

    @staticmethod
    def draft_all_sections(requester: Any, report_id: Any, ip=None, template: str = "") -> dict:
        """Queue a draft for every draftable section that is not already running
        (W-REP-011 — the synthesis report's "Draft all"). Each section goes through
        `draft_section`, so nothing about the guardrails changes; this only saves the
        author seven clicks."""
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        from . import templates_registry

        spec = templates_registry.spec(report.template)
        queued, skipped = [], []
        for section in spec.sections:
            if not section.ai_draftable:
                skipped.append(section.key)
                continue
            result = ReportService.draft_section(requester, report.id, section.key, ip=ip, template=template)
            if result["success"] and result.get("http_status") == 202:
                queued.append(section.key)
            elif result["success"]:
                skipped.append(section.key)  # already running
            else:
                return result
        report.refresh_from_db()
        return {
            "success": True,
            "message": f"Drafting {len(queued)} section{'s' if len(queued) != 1 else ''}.",
            "http_status": 202,
            "data": {**ReportService._detail(requester, report), "queued": queued, "skipped": skipped},
        }

    # -- W-REP-011: the enhanced narrative of a field report ------------------ #
    @staticmethod
    def enhance_report(requester: Any, report_id: Any, ip=None, template: str = "") -> dict:
        """Queue an AI "enhanced narrative" for every section the field officer wrote.

        The officer's text rides in the section brief's `help_text` (the one
        whitelisted free-text channel into the gateway) under an `enhance.<template>`
        prompt; the result lands in `ReportInstance.enhancement`, **never** in
        `sections` — the author's words stay the report's text until a reviewer
        chooses otherwise. The numeric post-check runs over the enhanced text on
        collection exactly as over a draft.
        """
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        if not draft_enabled():
            return {"success": False, "message": "AI drafting is not enabled on this instance.", "error_code": "SERVICE_UNAVAILABLE"}
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        if report.source != ReportSource.FIELD:
            return {"success": False, "message": "Only a report filed from the field has an officer's text to enhance.", "error_code": "VALIDATION_ERROR"}
        if report.state == ReportState.SUPERSEDED:
            return {"success": False, "message": "This report was superseded by a correction.", "error_code": "INVALID_TRANSITION"}
        if report.facts_state != FactsState.READY or report.current_facts_version < 1:
            return {"success": False, "message": "The facts are still assembling — the enhancement is grounded in them.", "error_code": "VALIDATION_ERROR"}
        current = report.enhancement or {}
        if current.get("status") in ("pending", "running"):
            return {"success": True, "message": "An enhancement is already running.", "data": ReportService._detail(requester, report)}

        from . import templates_registry

        spec = templates_registry.spec(report.template)
        document = ReportService._current_document(report)
        sections_out: dict = {}
        finished: list = []
        for section in spec.sections:
            body = report.sections.get(section.key) or {}
            plain = _plain_text(body.get("text") or "")
            if not plain or not section.ai_draftable:
                continue
            result = AIGatewayService.draft_section(
                requester,
                permission=Permission.MANAGE_REPORTS,
                subject_id=report.id,
                report_template=f"enhance.{report.template}",
                section_spec={"key": section.key, "label": section.label, "help_text": f"{section.help_text}\n\nFIELD OFFICER'S TEXT:\n{plain}"},
                facts_document=document,
                facts_version=report.current_facts_version,
                surface="report_enhance",
                ip=ip,
            )
            if not result["success"]:
                return result
            job = result["data"]
            sections_out[section.key] = {"job_id": job["id"], "status": job["status"], "text": "", "flags": [], "edited": False, "error": ""}
            if job["status"] in (DraftStatus.DONE, DraftStatus.FAILED):
                finished.append((section.key, job))
        if not sections_out:
            return {"success": False, "message": "This report has no section text to enhance.", "error_code": "VALIDATION_ERROR"}

        with transaction.atomic():
            report = ReportInstance.objects.select_for_update().get(id=report.id)
            report.enhancement = {
                "status": "pending",
                "requested_by": _actor_name(requester),
                "requested_at": _now().isoformat(),
                "model_tag": next(iter(finished), (None, {}))[1].get("model_tag") or AIGatewayService.capability_map().get("model_tag", ""),
                "prompt_version": "",
                "facts_version": report.current_facts_version,
                "generated_at": None,
                "sections": sections_out,
            }
            for key, job in finished:
                ReportService._land_enhancement(report, key, job, document)
            ReportService._settle_enhancement(report)
            report.save(update_fields=["enhancement", "updated_at"])
            AuditService.record(
                actor=requester,
                verb=AuditVerb.UPDATE,
                entity_type=_REPORT_ENTITY,
                entity_id=report.id,
                metadata={"enhancement_requested": {"sections": sorted(sections_out), "facts_version": report.current_facts_version}},
                ip=ip,
            )
        return {"success": True, "message": "Enhancing the narrative.", "http_status": 202, "data": ReportService._detail(requester, report)}

    @staticmethod
    def collect_enhancement(requester: Any, report_id: Any, ip=None, template: str = "") -> dict:
        """Poll the in-flight enhancement jobs and land the finished ones with their
        numeric flags (the `collect_ai_drafts` shape)."""
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        enhancement = report.enhancement or {}
        live = {v["job_id"]: k for k, v in (enhancement.get("sections") or {}).items() if v.get("status") in (DraftStatus.PENDING, DraftStatus.RUNNING)}
        changed: list = []
        if live:
            fetched = AIGatewayService.jobs(requester, permission=Permission.MANAGE_REPORTS, job_ids=list(live))
            by_id = {job["id"]: job for job in (fetched.get("data") or {}).get("jobs", [])} if fetched["success"] else {}
            with transaction.atomic():
                report = ReportInstance.objects.select_for_update().get(id=report.id)
                document = ReportService._current_document(report)
                for job_id, key in live.items():
                    job = by_id.get(job_id)
                    if job is None or job["status"] in (DraftStatus.PENDING, DraftStatus.RUNNING):
                        continue
                    ReportService._land_enhancement(report, key, job, document)
                    changed.append(key)
                if changed:
                    ReportService._settle_enhancement(report)
                    report.save(update_fields=["enhancement", "updated_at"])
                    AuditService.record(
                        actor=requester,
                        verb=AuditVerb.UPDATE,
                        entity_type=_REPORT_ENTITY,
                        entity_id=report.id,
                        metadata={"enhancement_landed": changed, "status": report.enhancement.get("status")},
                        ip=ip,
                    )
            report.refresh_from_db()
        enhancement = report.enhancement or {}
        jobs = [{"section": k, "id": v.get("job_id"), "status": v.get("status"), "error": v.get("error", "")} for k, v in (enhancement.get("sections") or {}).items()]
        running = sum(1 for j in jobs if j["status"] in (DraftStatus.PENDING, DraftStatus.RUNNING))
        return {"success": True, "message": "Enhancement jobs.", "data": {"jobs": jobs, "running": running, "changed": changed, "enhancement": enhancement}}

    @staticmethod
    def _land_enhancement(report: ReportInstance, key: str, job: dict, document: dict) -> None:
        entry = dict((report.enhancement.get("sections") or {}).get(key) or {})
        entry["status"] = job["status"]
        entry["error"] = job.get("error", "")
        if job["status"] == DraftStatus.DONE:
            entry["text"] = _prose_html(job.get("draft_text") or "")
            checked = numeric_check.check_sections({key: {"text": entry["text"]}}, document, extra_allowed=ReportService._override_numerals(report))
            entry["flags"] = checked.get(key) or []
        report.enhancement = {
            **report.enhancement,
            "model_tag": job.get("model_tag") or report.enhancement.get("model_tag", ""),
            "prompt_version": job.get("prompt_version") or report.enhancement.get("prompt_version", ""),
            "sections": {**(report.enhancement.get("sections") or {}), key: entry},
        }

    @staticmethod
    def _settle_enhancement(report: ReportInstance) -> None:
        """Derive the overall status from the sections: pending while any job runs,
        ready when all landed, partial when some failed, failed when all did."""
        sections = (report.enhancement or {}).get("sections") or {}
        statuses = [v.get("status") for v in sections.values()]
        if any(st in (DraftStatus.PENDING, DraftStatus.RUNNING) for st in statuses):
            status = "running" if any(st == DraftStatus.RUNNING for st in statuses) else "pending"
        elif statuses and all(st == DraftStatus.FAILED for st in statuses):
            status = "failed"
        elif any(st == DraftStatus.FAILED for st in statuses):
            status = "partial"
        else:
            status = "ready"
        report.enhancement = {**report.enhancement, "status": status, "generated_at": _now().isoformat() if status in ("ready", "partial", "failed") else None}

    @staticmethod
    @transaction.atomic
    def update_enhancement(requester: Any, report_id: Any, data: dict, ip=None, template: str = "") -> dict:
        """A reviewer fixes a flagged numeral in the enhanced text; flags are recomputed."""
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template, lock=True)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        enhancement = report.enhancement or {}
        if not enhancement.get("sections"):
            return {"success": False, "message": "This report has no enhanced narrative.", "error_code": "NOT_FOUND"}
        document = ReportService._current_document(report)
        changed = []
        for key, patch in (data.get("sections") or {}).items():
            if key not in enhancement["sections"]:
                return {"success": False, "message": f"'{key}' has no enhanced text.", "error_code": "VALIDATION_ERROR"}
            entry = dict(enhancement["sections"][key])
            entry["text"] = (patch or {}).get("text") or ""
            entry["edited"] = True
            checked = numeric_check.check_sections({key: {"text": entry["text"]}}, document, extra_allowed=ReportService._override_numerals(report))
            entry["flags"] = checked.get(key) or []
            enhancement["sections"][key] = entry
            changed.append(key)
        report.enhancement = enhancement
        report.save(update_fields=["enhancement", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type=_REPORT_ENTITY, entity_id=report.id, metadata={"enhancement_edited": changed}, ip=ip)
        return {"success": True, "message": "Enhanced narrative saved.", "data": ReportService._detail(requester, report)}

    @staticmethod
    @transaction.atomic
    def discard_enhancement(requester: Any, report_id: Any, ip=None, template: str = "") -> dict:
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template, lock=True)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        had = bool(report.enhancement)
        report.enhancement = {}
        report.save(update_fields=["enhancement", "updated_at"])
        if had:
            AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type=_REPORT_ENTITY, entity_id=report.id, metadata={"enhancement_discarded": True}, ip=ip)
        return {"success": True, "message": "Enhanced narrative discarded.", "data": ReportService._detail(requester, report)}

    @staticmethod
    def collect_ai_drafts(requester: Any, report_id: Any, ip=None, template: str = "") -> dict:
        """Poll the gateway for this report's in-flight drafts and land the finished
        ones (FR-W-070 step 3).

        Applying a draft runs it straight into the numeric post-check — the same
        `_recheck` a typed sentence goes through. That is what makes W-REP-003
        mechanical enforcement on machine prose rather than an instruction the model
        is trusted to have followed: a numeral the facts do not contain is flagged
        the moment the draft lands, and approval is blocked until it is corrected or
        justified.
        """
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")

        live = {(body.get("ai_job") or {}).get("id"): key for key, body in (report.sections or {}).items() if (body.get("ai_job") or {}).get("status") in (DraftStatus.PENDING, DraftStatus.RUNNING)}
        landed: list[dict] = []
        if live:
            fetched = AIGatewayService.jobs(requester, permission=Permission.MANAGE_REPORTS, job_ids=list(live))
            by_id = {job["id"]: job for job in (fetched.get("data") or {}).get("jobs", [])} if fetched["success"] else {}
            with transaction.atomic():
                report = ReportInstance.objects.select_for_update().get(id=report.id)
                sections = dict(report.sections or {})
                for job_id, section_key in live.items():
                    job = by_id.get(job_id)
                    if job is None or job["status"] in (DraftStatus.PENDING, DraftStatus.RUNNING):
                        continue
                    sections[section_key] = ReportService._land_draft(sections.get(section_key) or {}, job, approved=report.state == ReportState.APPROVED)
                    landed.append({"section": section_key, **job})
                if landed:
                    report.sections = sections
                    ReportService._recheck(report)
                    report.save(update_fields=["sections", "updated_at"])
            for entry in landed:
                AuditService.record(
                    actor=requester,
                    verb=AuditVerb.UPDATE,
                    entity_type=_REPORT_ENTITY,
                    entity_id=report.id,
                    metadata={"ai_draft": {"section": entry["section"], "job": entry["id"], **{k: entry[k] for k in ("status", "model_tag", "prompt_version", "facts_version", "error")}}},
                    ip=ip,
                )
            report.refresh_from_db()

        jobs = [{"section": key, **(body.get("ai_job") or {})} for key, body in (report.sections or {}).items() if body.get("ai_job")]
        return {
            "success": True,
            "message": "Draft jobs.",
            "data": {
                "jobs": jobs,
                "running": sum(1 for job in jobs if job.get("status") in (DraftStatus.PENDING, DraftStatus.RUNNING)),
                # Which sections changed on this poll — what the editor reloads.
                "changed": [entry["section"] for entry in landed],
            },
        }

    @staticmethod
    def _land_draft(body: dict, job: dict, *, approved: bool) -> dict:
        """One finished job folded into its section body.

        A draft that comes back for a report someone approved in the meantime is
        **discarded, not applied** — an approved report is the official-pool artifact
        and nothing rewrites it (W-REP-004). The job's provenance is kept either way.
        """
        from . import templates_registry

        merged = {**templates_registry.blank_section_body(), **(body or {})}
        stamp = {"id": job["id"], "status": job["status"], "requested_at": (body or {}).get("ai_job", {}).get("requested_at", ""), "error": job.get("error", "")}
        if job["status"] != DraftStatus.DONE:
            merged["ai_job"] = stamp
            return merged
        if approved:
            return {**merged, "ai_job": {**stamp, "status": "discarded", "error": "The report was approved before this draft landed."}}

        merged.update(
            {
                "text": job.get("draft_text") or "",
                "ai_drafted": True,
                "model_tag": job["model_tag"],
                "prompt_version": job["prompt_version"],
                "facts_version": job["facts_version"],
                "drafted_at": job.get("finished_at") or "",
                # A fresh draft has not been touched by a human yet, whatever the
                # previous draft's history was.
                "edited_after_draft": False,
                "ai_job": {**stamp, "status": "applied"},
            }
        )
        return merged

    @staticmethod
    def _ai_provenance(report: ReportInstance) -> list:
        """Every machine-drafted section with what wrote it — the provenance the
        approval stamp and the approval audit carry (P-QA-7)."""
        return [
            {
                "section": key,
                "model_tag": body.get("model_tag", ""),
                "prompt_version": body.get("prompt_version", ""),
                "facts_version": body.get("facts_version", 0),
                "edited_after_draft": bool(body.get("edited_after_draft")),
            }
            for key, body in sorted((report.sections or {}).items())
            if body.get("ai_drafted")
        ]

    # -- state machine (W-REP-004) ------------------------------------------ #
    @staticmethod
    @transaction.atomic
    def submit_for_review(requester: Any, report_id: Any, ip=None, template: str = "") -> dict:
        auth = authorize(requester, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template, lock=True)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        if report.state != ReportState.DRAFTING:
            return {"success": False, "message": f"A report in '{report.get_state_display()}' cannot be submitted for review.", "error_code": "INVALID_TRANSITION"}
        if report.current_facts_version < 1:
            return {"success": False, "message": "Facts are still assembling — a report is reviewed against its facts.", "error_code": "VALIDATION_ERROR"}

        from . import templates_registry

        spec = templates_registry.spec(report.template)
        document = ReportService._current_document(report)
        for grid_path in spec.requires_grid_rows:
            grid = next((g for g in spec.grids if g.path == grid_path), None)
            if not (dig(document, grid_path) or []):
                label = (grid.label if grid else grid_path).lower()
                return {"success": False, "message": f"This report needs at least one entry under {label} before it can be reviewed.", "error_code": "VALIDATION_ERROR"}

        report.state = ReportState.IN_REVIEW
        report.save(update_fields=["state", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.REVIEW, entity_type=_REPORT_ENTITY, entity_id=report.id, metadata={"state": ReportState.IN_REVIEW}, ip=ip)
        # Approvers are told a report is waiting for them (phase 56 notifications).
        events.publish("report.submitted", {"report": str(report.id), "source": report.source, "actor": _actor_id(requester)})
        return {"success": True, "message": "Report submitted for review.", "data": ReportService._detail(requester, report)}

    @staticmethod
    @transaction.atomic
    def approve(requester: Any, report_id: Any, gate: str = "", ip=None, template: str = "", signatory: Optional[dict] = None) -> dict:
        """Record a sign-off gate; the instance flips to approved once every gate
        the template declares is recorded (W-REP-004 — weekly is single-gate,
        Handover needs both signatories). Each gate stamps the approver and the
        facts version they approved against (P-QA-7 provenance).

        `signatory` carries the name and role the sign-off block prints (REP-02
        `sign_off`: name, role, date). It defaults to the acting user's own name —
        the stamp is an audited action, never an uploaded signature image.
        """
        auth = authorize(requester, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template, lock=True)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        if report.state != ReportState.IN_REVIEW:
            return {"success": False, "message": f"Only a report in review can be approved (this one is '{report.get_state_display()}').", "error_code": "INVALID_TRANSITION"}

        open_flags = numeric_check.open_flag_count(report.sections)
        if open_flags:
            return {
                "success": False,
                "message": f"{open_flags} number{'s' if open_flags > 1 else ''} in the prose {'are' if open_flags > 1 else 'is'} not in the facts. Correct or justify each one before approving.",
                "error_code": "VALIDATION_ERROR",
            }

        from . import templates_registry

        spec = templates_registry.spec(report.template)
        gates = [g.key for g in spec.gates]
        recorded = {a["gate"] for a in report.approvals or []}
        gate = (gate or "").strip() or next((g for g in gates if g not in recorded), "")
        if gate not in gates:
            return {"success": False, "message": "Unknown approval gate for this template.", "error_code": "VALIDATION_ERROR"}
        if gate in recorded:
            return {"success": False, "message": "That gate is already signed off.", "error_code": "VALIDATION_ERROR"}

        signatory = signatory or {}
        # P-QA-7: an approval must account for everything that wrote the document.
        # For prose a human typed that is the approver and the facts version; for
        # prose a model drafted it is also the model tag and the prompt-template
        # version, per section. Stamped onto the approval itself, not only into the
        # audit stream, so the report carries its own provenance wherever it goes.
        ai_provenance = ReportService._ai_provenance(report)
        stamp = {
            "gate": gate,
            "user": str(requester.pk) if getattr(requester, "pk", None) else None,
            "user_name": _actor_name(requester),
            # What the printed sign-off block shows; the acting user is the default so
            # a gate always names somebody even when the FE sends nothing.
            "signatory_name": (signatory.get("name") or "").strip() or _actor_name(requester),
            "signatory_role": (signatory.get("role") or "").strip(),
            "at": _now().isoformat(),
            "facts_version": report.current_facts_version,
            "ai_drafted_sections": ai_provenance,
        }
        report.approvals = [*(report.approvals or []), stamp]
        recorded.add(gate)
        fully_approved = all(g in recorded for g in gates)
        if fully_approved:
            report.state = ReportState.APPROVED
        report.save(update_fields=["approvals", "state", "updated_at"])
        AuditService.record(
            actor=requester,
            verb=AuditVerb.REVIEW,
            entity_type=_REPORT_ENTITY,
            entity_id=report.id,
            metadata={"approval": stamp, "state": report.state, "facts_version": report.current_facts_version, "ai_drafted_sections": ai_provenance},
            ip=ip,
        )
        if fully_approved and report.source == ReportSource.FIELD and report.submission_id:
            # The handset learns the verdict through the submission it pushed (§7.12):
            # the report's approval is the record's approval, in the same transaction.
            from workflow.enums import SubmissionState
            from workflow.services import WorkflowService

            from .ingest import REASON_APPROVED

            mirrored = WorkflowService.advance_owned_submission(requester, report.submission_id, SubmissionState.APPROVED, reason_code=REASON_APPROVED, ip=ip, surface_ref={"report": str(report.id)})
            if not mirrored["success"] and mirrored.get("error_code") != "NOT_FOUND":
                transaction.set_rollback(True)
                return {"success": False, "message": f"The field record could not be closed: {mirrored['message']}", "error_code": mirrored.get("error_code", "INVALID_TRANSITION")}
        if fully_approved:
            # The report has entered the official pool — announce it for the outbound
            # webhook registry (phase 24). Only the last gate fires: a half-signed
            # Handover is not an approved report and must not read as one downstream.
            events.publish(
                "report.approved",
                {
                    "report": str(report.id),
                    "template": report.template,
                    "project": str(report.project_id) if report.project_id else None,
                    "period_start": str(report.period_start),
                    "period_end": str(report.period_end),
                    "facts_version": report.current_facts_version,
                    "approved_at": stamp["at"],
                },
            )
        else:
            # A multi-gate template (Handover) still needs its other signatories.
            events.publish("report.gate_signed", {"report": str(report.id), "gate": gate, "actor": _actor_id(requester)})
        message = "Report approved." if fully_approved else "Sign-off recorded; the remaining gates are still open."
        return {"success": True, "message": message, "data": ReportService._detail(requester, report)}

    # -- public API seam (phase 24) ----------------------------------------- #
    @staticmethod
    def approved_facts_delta(requester: Any, *, since_ts=None, since_id: str = "", limit: int = 100, template: str = "", project=None) -> dict:
        """Approved reports with their stamped facts document, after the (updated_at,
        id) cursor — the `facts:read` surface of the DHIS2 seam (ADD-REP §6).

        The document returned is the *approved* version, not the newest: a report
        regenerated after sign-off keeps its stamped `current_facts_version`, and
        that immutable row is exactly what the approver read (W-REP-002). Drafts and
        in-review instances are absent by construction (§7.5) — prose that nobody has
        signed cannot leave the platform.
        """
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        from common.cursors import delta_q

        qs = ReportInstance.objects.select_related("project").filter(state=ReportState.APPROVED)
        if template:
            if template not in ReportTemplate.values:
                return {"success": False, "message": "Unknown report template.", "error_code": "NOT_FOUND"}
            qs = qs.filter(template=template)
        if project:
            qs = qs.filter(project_id=project)
        reports = list(qs.filter(delta_q(since_ts, since_id)).order_by("updated_at", "id")[: max(1, min(int(limit or 100), 200))])
        facts_rows = {(f.report_id, f.version): f for f in ReportFacts.objects.filter(report_id__in=[r.id for r in reports], version__in={r.current_facts_version for r in reports} or {0})}
        items = []
        for report in reports:
            facts = facts_rows.get((report.id, report.current_facts_version))
            approvals = report.approvals or []
            items.append(
                {
                    "id": str(report.id),
                    "template": report.template,
                    "title": report.title,
                    "project": str(report.project_id) if report.project_id else None,
                    "project_name": report.project.name if report.project_id else "",
                    "scope": report.scope or {},
                    "period_start": str(report.period_start),
                    "period_end": str(report.period_end),
                    "facts_version": report.current_facts_version,
                    "builder_version": facts.builder_version if facts else "",
                    "built_at": facts.built_at.isoformat() if facts else None,
                    "document": facts.document if facts else {},
                    "approved_at": approvals[-1].get("at", "") if approvals else "",
                    "updated_at": report.updated_at.isoformat() if report.updated_at else None,
                }
            )
        return {"success": True, "message": "Approved report facts.", "data": items}

    # -- PDF (approved only) ------------------------------------------------ #
    @staticmethod
    def _render_context(requester: Any, report: ReportInstance, *, variant: str = "official", org: Optional[dict] = None, logo: Optional[bytes] = None) -> tuple:
        """The one context both the PDF template and the .docx renderer read, so the
        two formats cannot drift (the community-profile precedent). Returns
        `(context, spec)`, or `(None, error)`.

        `variant="enhanced"` prints the AI-enhanced narrative (W-REP-011) in place of
        the author's text where one exists and is clean, with a provenance line — and
        only for an approved report whose enhancement is ready.
        """
        from . import templates_registry

        spec = templates_registry.spec(report.template)
        org = org if org is not None else (OrganizationService.get_profile(requester).get("data") or {})
        document = ReportService._current_document(report)
        enhancement = report.enhancement or {}
        enhanced_sections = enhancement.get("sections") or {}
        if variant == "enhanced":
            if enhancement.get("status") not in ("ready", "partial"):
                return None, {"success": False, "message": "This report has no finished enhanced narrative to export.", "error_code": "VALIDATION_ERROR"}
            if any((body.get("flags") or []) and any(f.get("status") == "open" for f in body["flags"]) for body in enhanced_sections.values()):
                return None, {"success": False, "message": "The enhanced narrative still has unresolved numbers; fix or discard them first.", "error_code": "VALIDATION_ERROR"}

        sections = []
        for s in spec.sections:
            body = report.sections.get(s.key) or {}
            text = body.get("text", "")
            enhanced = (enhanced_sections.get(s.key) or {}).get("text", "") if variant == "enhanced" else ""
            sections.append(
                {
                    "key": s.key,
                    "label": s.label,
                    "text": enhanced or text,
                    "ai_drafted": body.get("ai_drafted", False),
                    "field_authored": body.get("field_authored", False),
                    "edited_after_submission": body.get("edited_after_submission", False),
                    "enhanced": bool(enhanced),
                }
            )
        approvals = report.approvals or []
        last = approvals[-1] if approvals else {}
        provenance = []
        if report.source == ReportSource.FIELD:
            who = _actor_name(report.submitted_by) if report.submitted_by_id else report.prepared_by
            provenance.append(f"Filed from the field by {who or 'a field officer'}" + (f" for {report.community.settlement_name}" if report.community_id else "") + ".")
        if variant == "enhanced":
            model = enhancement.get("model_tag") or "the AI tier"
            prompt = enhancement.get("prompt_version") or "—"
            facts_v = enhancement.get("facts_version", report.current_facts_version)
            reviewer = last.get("signatory_name") or last.get("user_name") or "—"
            provenance.append(f"Narrative enhanced by {model} (prompt {prompt}) from the field officer's text against facts v{facts_v}; reviewed by {reviewer}.")
        if last:
            approver = last.get("signatory_name") or last.get("user_name") or "—"
            provenance.append(f"Approved by {approver} on {str(last.get('at', ''))[:10]} against facts v{last.get('facts_version', report.current_facts_version)}.")
        scope_label = (report.scope or {}).get("label") or ""
        if spec.rollup and report.source == ReportSource.WEB:
            n = int((document.get("sources") or {}).get("report_count") or 0)
            provenance.insert(0, f"Rolled up from {n} approved activity report{'s' if n != 1 else ''} — {scope_label or 'whole project'} (facts v{report.current_facts_version}).")
        where = report.community.settlement_name if report.community_id else (scope_label if scope_label and scope_label != "Whole project" else report.project.name)
        # Resolved here rather than inside `_selected_evidence`, which also answers the
        # API: a screen wants the ids, only an export wants the bytes.
        evidence = ReportService._selected_evidence(report, spec, document=document)
        _attach_sheet_images(evidence)
        context = {
            "org": org,
            "org_logo_bytes": logo,
            "report": ReportService._summary(report),
            "variant": variant,
            "title": report.title or f"{spec.label} — {report.period_start} to {report.period_end}",
            "sections": sections,
            "prefill": [_printable_prefill(row) for row in ReportService._prefill_rows(report, spec, document)],
            "grids": [_printable_grid(grid) for grid in ReportService._grid_rows(report, spec, document)],
            "field_grids": ReportService._field_grid_rows(report, spec),
            "approvals": approvals,
            "facts_version": report.current_facts_version,
            "locations": (document.get("locations_covered") or {}).get("names") or [],
            "activities": ((document.get("activities") or {}).get("rows") or []),
            # Only the MOVs the author picked — never the whole candidate list.
            "evidence": evidence,
            # The field officer's pictures of the activity itself (phase 49), embedded.
            "activity_photos": ActivityPhotoService.for_report_images(report) if report.template == ReportTemplate.ACTIVITY else [],
            "community": _community_ref(report),
            "scope_label": scope_label if spec.rollup else "",
            "submitted_by": _user_ref(report.submitted_by) if report.submitted_by_id else None,
            "provenance_lines": provenance,
            "footer_label": " · ".join(x for x in [spec.label, where, f"{report.period_start} – {report.period_end}"] if x),
        }
        return context, spec

    @staticmethod
    def _exportable(requester: Any, report_id: Any, template: str) -> tuple:
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return None, auth
        report = _load_report(report_id, template)
        if not report:
            return None, {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return None, project_forbidden("You do not have permission to view this report.")
        if report.state != ReportState.APPROVED:
            return None, {"success": False, "message": "Only an approved report can be exported.", "error_code": "VALIDATION_ERROR"}
        return report, None

    @staticmethod
    def export_pdf(requester: Any, report_id: Any, ip=None, template: str = "", variant: str = "official") -> dict:
        """Branded PDF of an approved report (ADD-REP §1.1 'official pool · PDF
        export (letterhead+logo)'). Drafts are not exportable: a PDF leaves the
        platform, and only reviewed numbers may do that (§7.5)."""
        report, error = ReportService._exportable(requester, report_id, template)
        if error:
            return error
        context, spec = ReportService._render_context(requester, report, variant=variant)
        if context is None:
            return spec
        html = render_to_string("reporting/report.html", context)
        pdf = _weasy_pdf(html)
        if pdf is None:
            return {"success": False, "message": "PDF rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        AuditService.record(
            actor=requester,
            verb=AuditVerb.EXPORT,
            entity_type=_REPORT_ENTITY,
            entity_id=report.id,
            metadata={"format": "pdf", "variant": variant, "facts_version": report.current_facts_version},
            ip=ip,
        )
        # A report citing a payment sheet carries bank details out of the platform, so
        # the export is audited in the financial-PII class as well (W-REP-015.1).
        _audit_payment_evidence(requester, report, context.get("evidence"), verb=AuditVerb.EXPORT, ip=ip, format="pdf", variant=variant)
        return {"success": True, "message": "Report PDF rendered.", "data": {"bytes": pdf, "content_type": "application/pdf", "filename": f"{_report_filename(report, spec, variant)}.pdf"}}

    @staticmethod
    def export_docx(requester: Any, report_id: Any, ip=None, template: str = "", variant: str = "official") -> dict:
        """The same approved report as a Word document (W-REP-010) — letterhead with the
        organization's logo, project and period, page X of Y, approval stamp."""
        report, error = ReportService._exportable(requester, report_id, template)
        if error:
            return error
        org = OrganizationService.get_profile(requester).get("data") or {}
        context, spec = ReportService._render_context(requester, report, variant=variant, org=org, logo=_org_logo_bytes(org))
        if context is None:
            return spec
        data = _report_docx(context)
        if data is None:
            return {"success": False, "message": "Word rendering is unavailable on this server.", "error_code": "SERVICE_UNAVAILABLE"}
        AuditService.record(
            actor=requester,
            verb=AuditVerb.EXPORT,
            entity_type=_REPORT_ENTITY,
            entity_id=report.id,
            metadata={"format": "docx", "variant": variant, "facts_version": report.current_facts_version},
            ip=ip,
        )
        # A report citing a payment sheet carries bank details out of the platform, so
        # the export is audited in the financial-PII class as well (W-REP-015.1).
        _audit_payment_evidence(requester, report, context.get("evidence"), verb=AuditVerb.EXPORT, ip=ip, format="docx", variant=variant)
        payload = {"bytes": data, "content_type": _CONTENT_TYPE[ExportFormat.DOCX], "filename": f"{_report_filename(report, spec, variant)}.docx"}
        return {"success": True, "message": "Report Word document rendered.", "data": payload}

    # -- W-REP-010: the bulk zip of field reports --------------------------- #
    @staticmethod
    def _bundle_qs(requester: Any, filters: dict):
        """Approved field reports in the selection (`ids`) or the filter — the same
        queryset the list shows, narrowed to what may leave the platform."""
        qs, error = ReportService._field_reports_qs(requester, {**filters, "report_state": "all"})
        if error:
            return None, None, error
        approved = qs.filter(state=ReportState.APPROVED)
        return qs, approved, None

    @staticmethod
    def bundle_summary(requester: Any, filters: Optional[dict] = None) -> dict:
        """`{included, skipped_unapproved, capped, refused?}` for a bundle request —
        what the client is told before and after the zip is built."""
        qs, approved, error = ReportService._bundle_qs(requester, filters or {})
        if error:
            return {"included": 0, "skipped_unapproved": 0, "capped": False, "refused": error["message"]}
        total, included = qs.count(), approved.count()
        summary = {"included": included, "skipped_unapproved": total - included, "capped": included > settings.FIELD_REPORT_ZIP_MAX}
        if included == 0:
            summary["refused"] = "None of the selected reports is approved yet; only approved reports can be exported." if total else "No reports match this selection."
        elif summary["capped"]:
            summary["refused"] = f"That is {included} reports; a single download is capped at {settings.FIELD_REPORT_ZIP_MAX}. Narrow the filter."
        return summary

    @staticmethod
    def bundle_count(requester: Any, filters: Optional[dict] = None) -> int:
        _qs, approved, error = ReportService._bundle_qs(requester, filters or {})
        return 0 if error else approved.count()

    @staticmethod
    def build_field_report_bundle(requester: Any, filters: Optional[dict] = None) -> tuple:
        """The zip: one .docx per approved report plus `manifest.csv`. Returns
        `(bytes, meta)`; raises if Word rendering is unavailable (the export job
        records the failure). The organization logo is fetched once for the whole zip."""
        import zipfile

        _qs, approved, error = ReportService._bundle_qs(requester, filters or {})
        if error:
            raise ValueError(error["message"])
        summary = ReportService.bundle_summary(requester, filters or {})
        if summary.get("refused"):
            raise ValueError(summary["refused"])
        org = OrganizationService.get_profile(requester).get("data") or {}
        logo = _org_logo_bytes(org)

        buffer = io.BytesIO()
        names: set = set()
        manifest = io.StringIO()
        writer = csv.writer(manifest)
        writer.writerow(["id", "template", "project", "community", "lga", "state", "period_start", "period_end", "submitted_by", "approved_at", "facts_version", "filename"])
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for report in approved.order_by("-period_start", "-created_at", "-id"):
                context, spec = ReportService._render_context(requester, report, org=org, logo=logo)
                if context is None:
                    continue
                data = _report_docx(context)
                if data is None:
                    raise RuntimeError("Word rendering is unavailable on this server.")
                base = _report_filename(report, spec, "official")
                name, n = f"{base}.docx", 2
                while name in names:
                    name, n = f"{base}-{n}.docx", n + 1
                names.add(name)
                archive.writestr(name, data)
                last = (report.approvals or [{}])[-1]
                community = _community_ref(report) or {}
                writer.writerow(
                    [
                        str(report.id),
                        report.template,
                        report.project.name if report.project_id else "",
                        community.get("name", ""),
                        community.get("lga_name", ""),
                        community.get("state_name", ""),
                        str(report.period_start),
                        str(report.period_end),
                        _actor_name(report.submitted_by) if report.submitted_by_id else report.prepared_by,
                        str(last.get("at", ""))[:19],
                        report.current_facts_version,
                        name,
                    ]
                )
            archive.writestr("manifest.csv", manifest.getvalue())
        AuditService.record(
            actor=requester,
            verb=AuditVerb.EXPORT,
            entity_type=_REPORT_ENTITY,
            entity_id=None,
            metadata={"format": "zip", "included": summary["included"], "skipped_unapproved": summary["skipped_unapproved"], "filters": {k: v for k, v in (filters or {}).items() if k != "ids"}},
        )
        return buffer.getvalue(), {k: v for k, v in summary.items() if k != "refused"}

    # -- serialization ------------------------------------------------------ #
    @staticmethod
    def _current_document(report: ReportInstance) -> dict:
        facts = ReportFacts.objects.filter(report=report, version=report.current_facts_version).first()
        return facts.document if facts else {}

    @staticmethod
    def _prefill_rows(report: ReportInstance, spec, document: dict) -> list:
        """Prefilled elements as the editor sees them: the deterministic value from
        the facts document, the manager's edit if any, and why (W-REP-005). The
        deterministic value is never overwritten — it is re-read from facts here."""
        overrides = {o["path"]: o for o in (report.prefill_overrides or [])}
        rows = []
        for element in spec.prefill:
            deterministic = dig(document, element.path)
            override = overrides.get(element.path)
            value = override["edited_value"] if override else deterministic
            extra = {}
            if element.kind == "evidence":
                # An evidence element's value is the *selection*, and its deterministic
                # side is the candidate menu — not a figure the report departs from. An
                # unchosen element reads as an empty selection, so nothing is cited
                # until somebody cites it.
                candidates = _evidence_candidates(document, element.path)
                value = ReportService._evidence_selection(report, element.path) or []
                deterministic = candidates
                extra = {"candidates": candidates, "selected_count": len(value)}
            rows.append(
                {
                    "path": element.path,
                    "label": element.label,
                    "kind": element.kind,
                    "manual": element.manual,
                    "minimum": element.minimum,
                    "justification_required": element.justify and not element.manual,
                    "deterministic_value": deterministic,
                    "value": value,
                    **extra,
                    "edited": override is not None,
                    "justification": (override or {}).get("justification", ""),
                    "actor": (override or {}).get("actor_name", ""),
                    "at": (override or {}).get("at", ""),
                    # What the value was when the edit was made — a later facts version
                    # may have moved on, which is exactly what the reviewer must see.
                    "deterministic_value_at_edit": (override or {}).get("deterministic_value"),
                    "readonly": False,
                }
            )
        rows.extend(_derived_rows(spec, rows))
        return rows

    @staticmethod
    def _evidence_selection(report: ReportInstance, path: str) -> Optional[list]:
        """The author's chosen MOVs for one evidence element, or None when they have
        never chosen — an empty list means 'deliberately none' and is not the same
        thing (a report may legitimately cite no evidence: REP-02 `photos_materials`
        is ≥0)."""
        override = next((o for o in (report.prefill_overrides or []) if o.get("path") == path), None)
        if override is None:
            return None
        selection = override.get("edited_value")
        return selection if isinstance(selection, list) else []

    @staticmethod
    def _seed_anchored_evidence(report: ReportInstance, document: dict) -> None:
        """Pre-select the MOVs that are **anchored** to this report's activity.

        An attendance session that names this report's plan row is not a candidate
        the author has to go and find — it is the attendance for the activity the
        report is about (W-MON-04-040). Leaving it unticked meant the commonest MOV
        in the product was one nobody remembered to cite, and the Word export's
        attendance table would print for nothing.

        Two rules keep this from overriding a person:

          * it only ever fires when the author has **never chosen** for that element.
            An empty selection is a decision (`_evidence_selection` returns `[]` for
            it, `None` for "never asked"), so a report deliberately citing nothing
            stays that way through every regeneration.
          * it writes an ordinary prefill override, so it appears in the picker as a
            normal selection the author can untick, and it carries `actor_name`
            "Platform" rather than impersonating them in the provenance trail.
        """
        from . import templates_registry

        template_spec = templates_registry.spec(report.template)
        if not template_spec:
            return
        for element in template_spec.evidence_elements:
            if ReportService._evidence_selection(report, element.path) is not None:
                continue
            anchored = [c for c in _evidence_candidates(document, element.path) if c.get("anchored")]
            if not anchored:
                continue
            snapshots = [{"kind": c["kind"], "id": c["id"], "label": c.get("label") or "", "date": c.get("date")} for c in anchored]
            overrides = [o for o in (report.prefill_overrides or []) if o.get("path") != element.path]
            overrides.append(
                {
                    "path": element.path,
                    "deterministic_value": None,
                    "edited_value": snapshots,
                    "justification": "Pre-selected: the sheets filed for this activity.",
                    "actor": None,
                    "actor_name": "Platform",
                    "at": _now().isoformat(),
                }
            )
            report.prefill_overrides = sorted(overrides, key=lambda o: o.get("path", ""))

    @staticmethod
    def _selected_evidence(report: ReportInstance, spec, *, document: Optional[dict] = None) -> list:
        """Every evidence element's selection, flattened — what the report cites.

        Deliberately not "every candidate in the facts document": printing all of them
        (what the PDF did before the picker existed) asserts that the report verifies
        itself with every session in its period, which no author ever claimed.

        Given a `document`, a cited attendance session also carries its **attendee
        rows**, and a cited payment sheet its **payee rows**, so the Word and PDF
        exports can print each sheet as a table rather than a single line saying a
        sheet exists. Both are read from the facts document, which was built with the
        author's scope: a renderer has no requester to scope a fresh query with, and
        going back to `monitoring` or to the payments tables at render time would make
        the printed table depend on who pressed Export.

        A session cited but no longer in the candidate list (the facts moved on, and a
        snapshot deliberately survives that) simply prints without its table — the
        same graceful degradation the label snapshot already gives.
        """
        rosters, sheets, payees = {}, {}, {}
        for element in spec.evidence_elements:
            for candidate in _evidence_candidates(document or {}, element.path):
                key = _evidence_key(candidate)
                if candidate.get("attendee_rows"):
                    rosters[key] = [_printable_attendee(row) for row in candidate["attendee_rows"]]
                if candidate.get("payee_rows"):
                    payees[key] = {
                        "payee_rows": [_printable_payee(row) for row in candidate["payee_rows"]],
                        "total_amount": candidate.get("total_amount") or 0,
                        "total_amount_label": _naira(candidate.get("total_amount")),
                        "excluded_count": candidate.get("excluded_count") or 0,
                    }
                if candidate.get("sheet_images"):
                    sheets[key] = candidate["sheet_images"]
        items: list = []
        for element in spec.evidence_elements:
            for item in ReportService._evidence_selection(report, element.path) or []:
                entry = {**item, "kind_label": _EVIDENCE_KIND_LABELS.get(item.get("kind"), item.get("kind") or "")}
                roster = rosters.get(_evidence_key(item))
                if roster:
                    entry["attendee_rows"] = roster
                payee = payees.get(_evidence_key(item))
                if payee:
                    entry.update(payee)
                sheet = sheets.get(_evidence_key(item))
                if sheet:
                    entry["sheet_images"] = sheet
                items.append(entry)
        return items

    @staticmethod
    def evidence_options(requester: Any, report_id: Any, template: str = "", ip=None) -> dict:
        """The picker's payload: candidate MOVs per evidence element, each flagged with
        whether this report cites it (W-MON-04-020 — the phase-17 MOV machinery is the
        candidate source, through the facts document).
        """
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")

        from . import templates_registry

        spec = templates_registry.spec(report.template)
        document = ReportService._current_document(report)
        elements = []
        for element in spec.evidence_elements:
            candidates = _evidence_candidates(document, element.path)
            candidate_keys = {_evidence_key(c) for c in candidates}
            selection = ReportService._evidence_selection(report, element.path)
            selected_keys = {_evidence_key(i) for i in (selection or [])}
            shown = [{**c, "selected": _evidence_key(c) in selected_keys} for c in candidates]
            attached = [i for i in (selection or []) if _evidence_key(i) not in candidate_keys]
            # Signed here rather than in the facts document: a URL expires, and a facts
            # version is stored forever.
            _attach_sheet_urls(shown)
            _attach_sheet_urls(attached)
            elements.append(
                {
                    "path": element.path,
                    "label": element.label,
                    "candidates": shown,
                    # Selected items the current facts document no longer offers —
                    # uploaded files, or a record that fell out of the period on a
                    # rebuild. Shown as still-cited rather than silently dropped.
                    "attached": attached,
                    "selected_count": len(selection or []),
                    "chosen": selection is not None,
                }
            )
        # Offering a payment sheet here puts its payees' bank details on a screen, so
        # the picker read is audited in the financial-PII class (W-REP-015.1).
        _audit_payment_evidence(requester, report, [i for e in elements for i in e["candidates"] + e["attached"]], verb=AuditVerb.VIEW, ip=ip, view="report_evidence")
        photos = ActivityPhotoService.for_report_urls(report) if report.template == ReportTemplate.ACTIVITY else []
        return {"success": True, "message": "Evidence options.", "data": {"elements": elements, "facts_version": report.current_facts_version, "activity_photos": photos}}

    @staticmethod
    def _grid_rows(report: ReportInstance, spec, document: dict) -> list:
        """Prefill-grids as the editor sees them (REP-02 `activities_table`,
        `program_performance`).

        Cells resolve from the facts document by dotted path exactly like scalar
        elements, with any override laid over the top — so an edited cell keeps its
        computed value alongside, and a facts regeneration re-resolves every cell
        nobody touched.
        """
        overrides = {o["path"]: o for o in (report.prefill_overrides or [])}
        grids = []
        for grid in spec.grids:
            source_rows = dig(document, grid.path) or []
            rows = []
            for index, source in enumerate(source_rows):
                cells = {}
                for column in grid.columns:
                    path = f"{grid.path}.{index}.{column.key}"
                    deterministic = (source or {}).get(column.key)
                    override = overrides.get(path)
                    cells[column.key] = {
                        "path": path,
                        "deterministic_value": deterministic,
                        "value": override["edited_value"] if override else deterministic,
                        "edited": override is not None,
                        "justification": (override or {}).get("justification", ""),
                        "actor": (override or {}).get("actor_name", ""),
                    }
                rows.append({"index": index, "label": (source or {}).get(grid.row_label_key) or f"Row {index + 1}", "cells": cells})
            grids.append(
                {
                    "path": grid.path,
                    "label": grid.label,
                    "help_text": grid.help_text,
                    "columns": [{"key": c.key, "label": c.label, "kind": c.kind, "manual": c.manual, "justification_required": c.justify and not c.manual} for c in grid.columns],
                    "rows": rows,
                }
            )
        return grids

    @staticmethod
    def _override_numerals(report: ReportInstance) -> set:
        """Canonical numerals the justified prefill overrides add to the allowed
        set: once an edit is justified and audited, it IS the report's figure, so
        quoting it in prose must not read as ungrounded (W-REP-003 ∩ W-REP-005)."""
        allowed: set = set()
        for override in report.prefill_overrides or []:
            allowed |= numeric_check.value_numerals(override.get("edited_value"))
        return allowed

    @staticmethod
    def _recheck(report: ReportInstance, *, document: Optional[dict] = None) -> None:
        """Recompute every section's flags in place (no save — the caller saves)."""
        document = ReportService._current_document(report) if document is None else document
        flags = numeric_check.check_sections(report.sections or {}, document, extra_allowed=ReportService._override_numerals(report))
        sections = dict(report.sections or {})
        for key, section_flags in flags.items():
            sections[key] = {**(sections.get(key) or {}), "flags": section_flags}
        report.sections = sections

    @staticmethod
    def _summary(report: ReportInstance) -> dict:
        return {
            "id": str(report.id),
            "template": report.template,
            "template_label": report.get_template_display(),
            "project": str(report.project_id),
            "project_name": report.project.name if report.project_id else "",
            "period_start": str(report.period_start),
            "period_end": str(report.period_end),
            "scope": report.scope or {},
            "state": report.state,
            "state_label": report.get_state_display(),
            "title": report.title,
            "prepared_by": report.prepared_by,
            "facts_state": report.facts_state,
            "facts_stalled": _facts_build_stalled(report),
            "facts_version": report.current_facts_version,
            "open_flags": numeric_check.open_flag_count(report.sections),
            "approvals": report.approvals or [],
            "created_at": report.created_at.isoformat(),
            "updated_at": report.updated_at.isoformat() if report.updated_at else None,
            # W-REP-008/009: where the report came from and who filed it.
            "source": report.source,
            "community": _community_ref(report),
            "submitted_by": _user_ref(report.submitted_by) if report.submitted_by_id else None,
            "submission_id": str(report.submission_id) if report.submission_id else None,
            "comment_count": getattr(report, "comment_count", None) if getattr(report, "comment_count", None) is not None else report.comments.filter(deleted_at__isnull=True).count(),
            "has_enhancement": bool((report.enhancement or {}).get("status")),
        }

    @staticmethod
    def _detail(requester: Any, report: ReportInstance) -> dict:
        from . import templates_registry

        spec = templates_registry.spec(report.template)
        document = ReportService._current_document(report)
        recorded = {a["gate"]: a for a in report.approvals or []}
        open_flags = numeric_check.open_flag_count(report.sections)
        can_approve = report.state == ReportState.IN_REVIEW and open_flags == 0

        data = ReportService._summary(report)
        data.update(
            {
                "facts_progress": report.facts_progress or {},
                "facts_error": report.facts_error,
                "facts": {
                    "version": report.current_facts_version,
                    "document": document,
                    "versions": [
                        {"version": f.version, "builder_version": f.builder_version, "built_at": f.built_at.isoformat()} for f in ReportFacts.objects.filter(report=report).order_by("-version")
                    ],
                },
                "sections": [
                    {
                        "key": s.key,
                        "label": s.label,
                        "help_text": s.help_text,
                        "ai_draftable": s.ai_draftable,
                        # Under the blank body: a section the template gained after this
                        # row was written (REP-05 grew two in phase 35) has no stored
                        # body, and the editor reads `flags` on every section.
                        **{k: v for k, v in {**templates_registry.blank_section_body(), **(report.sections.get(s.key) or {})}.items()},
                    }
                    for s in spec.sections
                ],
                "prefill": ReportService._prefill_rows(report, spec, document),
                "grids": ReportService._grid_rows(report, spec, document),
                "gates": [{"key": g.key, "label": g.label, "recorded": g.key in recorded, "approval": recorded.get(g.key)} for g in spec.gates],
                # What a sign-off is about to attest to (P-QA-7) — empty on every
                # instance without the tier, and on every report nobody drafted.
                "ai_drafted_sections": ReportService._ai_provenance(report),
                "can_approve": can_approve,
                "approval_blocked_reason": (f"{open_flags} flagged number{'s' if open_flags > 1 else ''} to resolve" if (report.state == ReportState.IN_REVIEW and open_flags) else ""),
                # W-REP-008/009: the worker's own grids, the thread, and the mirrored submission.
                "field_grids": ReportService._field_grid_rows(report, spec),
                "comments": [_comment_dict(c, requester) for c in report.comments.filter(deleted_at__isnull=True).select_related("author").order_by("created_at", "id")],
                "enhancement": report.enhancement or {},
                "submission": ReportService._submission_ref(report),
                # W-REP-012: activity reports approved since these facts were built.
                "sources_current": ReportService._sources_current(report),
                "permissions": {
                    "can_edit": report.state not in (ReportState.APPROVED, ReportState.SUPERSEDED) and authorize(requester, Permission.MANAGE_REPORTS)["success"],
                    "can_approve": authorize(requester, Permission.APPROVE_REPORTS)["success"],
                    "can_comment": report.state != ReportState.SUPERSEDED and _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)["success"],
                    "can_export": report.state == ReportState.APPROVED and _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)["success"],
                    "can_enhance": report.source == ReportSource.FIELD and report.state != ReportState.SUPERSEDED and draft_enabled() and authorize(requester, Permission.MANAGE_REPORTS)["success"],
                },
            }
        )
        return data

    @staticmethod
    def _sources_current(report: ReportInstance) -> Optional[dict]:
        """For a generated roll-up still in the pipeline: how many approved activity
        reports its scope matches *now* against how many its facts digested, so the
        editor can say "3 approved since these facts were built — regenerate" (W-REP-012).
        One count query; None for every other report. The digest's budget can omit
        reports, so ids the facts lack are new only beyond that omission."""
        from . import templates_registry
        from .facts import approved_reports_qs

        spec = templates_registry.spec(report.template)
        if not spec or not spec.rollup or report.source != ReportSource.WEB or report.facts_state != FactsState.READY or report.state in (ReportState.APPROVED, ReportState.SUPERSEDED):
            return None
        document = ReportService._current_document(report)
        known = {e.get("id") for e in (document.get("reports") or [])}
        omitted = int((document.get("sources") or {}).get("reports_omitted") or 0)
        qs = approved_reports_qs(
            report.created_by,
            project_id=report.project_id,
            period_start=report.period_start,
            period_end=report.period_end,
            templates=[ReportTemplate.ACTIVITY],
            scope=report.scope or {},
            sources=[ReportSource.FIELD, ReportSource.WEB],
        )
        ids = [str(i) for i in qs.values_list("id", flat=True)]
        unseen = [i for i in ids if i not in known]
        return {"matched": len(ids), "in_facts": len(known), "new": max(len(unseen) - omitted, 0)}

    @staticmethod
    def _field_grid_rows(report: ReportInstance, spec) -> list:
        """The author-typed grids, declared columns first (W-REP-008)."""
        out = []
        for grid in spec.field_grids:
            rows = (report.field_grids or {}).get(grid.key) or []
            out.append(
                {
                    "key": grid.key,
                    "label": grid.label,
                    "help_text": grid.help_text,
                    "columns": [{"key": c.key, "label": c.label, "kind": c.kind} for c in grid.columns],
                    "rows": [{c.key: row.get(c.key) for c in grid.columns} for row in rows if isinstance(row, dict)],
                }
            )
        return out

    @staticmethod
    def _submission_ref(report: ReportInstance) -> Optional[dict]:
        if not report.submission_id:
            return None
        from workflow.services import WorkflowService

        return {"id": str(report.submission_id), "state": WorkflowService.submission_state(report.submission_id)}

    # -- W-REP-009: the Field Reports list --------------------------------- #
    @staticmethod
    def _field_reports_qs(requester: Any, filters: dict):
        """Field reports the caller may see, filtered. Returns `(qs, error | None)`."""
        qs = ReportInstance.objects.filter(source=ReportSource.FIELD).select_related("project", "community", "community__state", "community__lga", "submitted_by")
        state = (str(filters.get("report_state") or "")).strip()
        if state and state != "all":
            if state not in ReportState.values:
                return None, {"success": False, "message": "Unknown report state.", "error_code": "VALIDATION_ERROR"}
            qs = qs.filter(state=state)
        elif state != "all":
            qs = qs.exclude(state=ReportState.SUPERSEDED)
        template = (str(filters.get("template") or "")).strip()
        if template:
            if template not in ReportTemplate.values:
                return None, {"success": False, "message": "Unknown report template.", "error_code": "NOT_FOUND"}
            qs = qs.filter(template=template)
        if filters.get("project"):
            qs = qs.filter(project_id=filters["project"])
        if filters.get("state"):
            qs = qs.filter(community__state_id=filters["state"])
        if filters.get("lga"):
            qs = qs.filter(community__lga_id=filters["lga"])
        if filters.get("community"):
            qs = qs.filter(community_id=filters["community"])
        if filters.get("submitted_by"):
            qs = qs.filter(submitted_by_id=filters["submitted_by"])
        ids = filters.get("ids")
        if isinstance(ids, (list, tuple)):
            qs = qs.filter(id__in=[str(i) for i in ids if i])
        window, error = _period_window(filters)
        if error:
            return None, error
        if window:
            start, end = window
            # Overlap, not containment — "reports covering week 35" means any report
            # whose period touches that week (the official pool's reasoning).
            qs = qs.filter(period_end__gte=start, period_start__lte=end)
        qs = scope_queryset(requester, qs, state_field="community__state_id", lga_field="community__lga_id", ward_field="community__ward_id", project_field="project_id")
        return qs, None

    @staticmethod
    def list_field_reports(requester: Any, filters: Optional[dict] = None) -> dict:
        """One page of field reports, newest period first (W-REP-009, FR-W-073).

        Filters: `template`, `project`, `report_state` (default: everything but
        superseded; `all` includes it), geo `state` / `lga` / `community`,
        `submitted_by`, and one period window expressed as `week` (`2026-W35`),
        `week_from`/`week_to`, `month` (`2026-08`), `month_from`/`month_to`, `year`,
        or `period_from`/`period_to`. Geo-scoped like the review queue; `limit`/`offset`
        paginated like it too.
        """
        from django.db.models import Count, Q

        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        filters = filters or {}
        qs, error = ReportService._field_reports_qs(requester, filters)
        if error:
            return error
        qs = qs.annotate(comment_count=Count("comments", filter=Q(comments__deleted_at__isnull=True)))
        limit = _bounded_int(filters.get("limit"), default=25, low=1, high=200)
        offset = _bounded_int(filters.get("offset"), default=0, low=0, high=None)
        total = qs.count()
        rows = list(qs.order_by("-period_start", "-created_at", "-id")[offset : offset + limit])
        return {
            "success": True,
            "message": "Field reports.",
            "data": {"results": [ReportService._summary(r) for r in rows], "count": total, "limit": limit, "offset": offset},
        }

    @staticmethod
    def field_report_submitters(requester: Any, filters: Optional[dict] = None) -> dict:
        """Who has filed reports matching every filter but `submitted_by` — the
        filter bar's submitter menu (W-REP-009)."""
        from django.db.models import Count

        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        filters = {k: v for k, v in (filters or {}).items() if k != "submitted_by"}
        qs, error = ReportService._field_reports_qs(requester, filters)
        if error:
            return error
        User = get_user_model()
        counts = {row["submitted_by"]: row["n"] for row in qs.filter(submitted_by__isnull=False).values("submitted_by").annotate(n=Count("id"))}
        users = User.objects.filter(id__in=list(counts)).order_by("first_name", "last_name", "email")
        return {"success": True, "message": "Submitters.", "data": [{**_user_ref(u), "count": counts[u.id]} for u in users]}

    @staticmethod
    def field_report_communities(requester: Any, filters: Optional[dict] = None) -> dict:
        """Communities with reports matching every filter but `community`."""
        from django.db.models import Count

        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        filters = {k: v for k, v in (filters or {}).items() if k != "community"}
        qs, error = ReportService._field_reports_qs(requester, filters)
        if error:
            return error
        rows = qs.filter(community__isnull=False).values("community_id", "community__settlement_name", "community__lga__name_en", "community__state__name_en").annotate(n=Count("id"))
        out = [
            {"id": str(r["community_id"]), "name": r["community__settlement_name"], "lga_name": r["community__lga__name_en"] or "", "state_name": r["community__state__name_en"] or "", "count": r["n"]}
            for r in rows
        ]
        return {"success": True, "message": "Communities.", "data": sorted(out, key=lambda c: (c["state_name"], c["lga_name"], c["name"]))}

    # -- W-REP-009: comments ------------------------------------------------ #
    @staticmethod
    def list_comments(requester: Any, report_id: Any, template: str = "") -> dict:
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        comments = report.comments.filter(deleted_at__isnull=True).select_related("author").order_by("created_at", "id")
        return {"success": True, "message": "Comments.", "data": [_comment_dict(c, requester) for c in comments]}

    @staticmethod
    @transaction.atomic
    def add_comment(requester: Any, report_id: Any, data: dict, ip=None, template: str = "") -> dict:
        """A remark on the report or on one of its sections (W-REP-009). Discussion,
        not mutation — allowed on an approved report; refused on a superseded one.
        On a field report still in review, the first comment claims the mirrored
        submission (§7.6 window closes)."""
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template, lock=True)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        if report.state == ReportState.SUPERSEDED:
            return {"success": False, "message": "This report was superseded by a correction; comment on the replacement.", "error_code": "INVALID_TRANSITION"}
        body = (data.get("body") or "").strip()
        if not body:
            return {"success": False, "message": "A comment needs some text.", "error_code": "VALIDATION_ERROR"}
        from . import templates_registry

        spec = templates_registry.spec(report.template)
        section_key = (data.get("section_key") or "").strip()
        if section_key and section_key not in spec.section_keys:
            return {"success": False, "message": f"Unknown section '{section_key}'.", "error_code": "VALIDATION_ERROR"}
        comment = ReportComment.objects.create(
            report=report,
            author=requester if getattr(requester, "pk", None) else None,
            body=body,
            section_key=section_key,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type=_COMMENT_ENTITY,
            entity_id=comment.id,
            metadata={"report": str(report.id), "section": section_key, "body": body[:500]},
            ip=ip,
        )
        events.publish("report.comment_added", {"report": str(report.id), "comment": str(comment.id), "actor": _actor_id(requester)})
        claimed = ReportService._claim_field_submission(requester, report, ip=ip)
        if claimed and not claimed["success"]:
            return claimed
        return {"success": True, "message": "Comment added.", "http_status": 201, "data": _comment_dict(comment, requester)}

    @staticmethod
    @transaction.atomic
    def delete_comment(requester: Any, report_id: Any, comment_id: Any, ip=None, template: str = "") -> dict:
        """Soft-delete one's own comment. The thread keeps its shape; the audit keeps the body."""
        auth = _authorize_any(requester, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS)
        if not auth["success"]:
            return auth
        report = _load_report(report_id, template)
        if not report:
            return {"success": False, "message": "Report not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, report.project_id):
            return project_forbidden("You do not have permission to view this report.")
        comment = ReportComment.objects.filter(id=comment_id, report=report, deleted_at__isnull=True).first()
        if not comment:
            return {"success": False, "message": "Comment not found.", "error_code": "NOT_FOUND"}
        if not getattr(requester, "pk", None) or comment.author_id != requester.pk:
            return {"success": False, "message": "Only the author can remove a comment.", "error_code": "FORBIDDEN"}
        comment.deleted_at = _now()
        comment.save(update_fields=["deleted_at", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type=_COMMENT_ENTITY, entity_id=comment.id, metadata={"report": str(report.id), "body": comment.body[:500]}, ip=ip)
        return {"success": True, "message": "Comment removed.", "data": {"id": str(comment.id), "deleted": True}}

    @staticmethod
    def _claim_field_submission(requester: Any, report: ReportInstance, ip=None) -> Optional[dict]:
        """A reviewer's first edit or comment on a field report claims the mirrored
        submission (`synced → under_review`), so a correction from the handset can no
        longer land under their hands (sync contract §7.6 / §7.12). Idempotent; None
        when there is nothing to claim."""
        if report.source != ReportSource.FIELD or not report.submission_id or report.state != ReportState.IN_REVIEW:
            return None
        from workflow.enums import SubmissionState
        from workflow.services import WorkflowService

        from .ingest import REASON_CLAIMED

        result = WorkflowService.advance_owned_submission(requester, report.submission_id, SubmissionState.UNDER_REVIEW, reason_code=REASON_CLAIMED, ip=ip, surface_ref={"report": str(report.id)})
        if not result["success"] and result.get("error_code") == "NOT_FOUND":
            return None  # the mirrored record is gone; the report still stands
        return result


# --------------------------------------------------------------------------- #
# REP-03 Payment Sheet — the financial-PII tool (W-REP-006, FR-W-071)
# --------------------------------------------------------------------------- #
# The isolated corner of the platform. Three controls hold it, and all three live
# here rather than in a view or a template:
#
#   * `manage_payments` gates the tool — creating, editing, finalizing, exporting,
#     and seeing an account number at all;
#   * masking is applied in `_serialize_row`, the single serialization path, so no
#     endpoint shape can hand a full account number to a caller without the role;
#   * every list view, every detail view and every export writes an audit event —
#     the financial-PII class W-REP-006 asks for ("every view and export audited").
#
# An attendee is never deleted from a sheet: unpaid means excluded-with-a-reason, so
# the sheet stays a complete account of the session it was prefilled from.
_PAYMENT_ENTITY = "reporting.PaymentSheet"

# Fields a caller may patch on a row. The activity header and the attendee's name /
# designation are absent on purpose: they are prefilled from the session (REP-03
# "auto from session") and a disbursement record does not get to rewrite them.
_ROW_FIELDS = ("phone", "account_name", "account_number", "bank_name", "amount", "signature_present", "excluded", "exclusion_reason")

# What a paid row must carry before the sheet can be finalized (REP-03 "account
# fields required per paid row").
_REQUIRED_PAID_FIELDS = (("account_name", "account name"), ("account_number", "account number"), ("bank_name", "bank name"))


def _mask_tail(value: str, keep: int = 4) -> str:
    """A financial-PII value with everything but its tail replaced.

    Enough to reconcile a row against a bank advice, never enough to pay anyone.
    """
    value = value or ""
    if len(value) <= keep:
        return "•" * len(value)
    return "•" * (len(value) - keep) + value[-keep:]


def _date_str(value: Any) -> Optional[str]:
    return str(value) if value else None


class PaymentService:
    """REP-03 payment sheets (W-REP-006).

    Read access is two-tier, and the split is the design: `manage_payments` is the
    finance tool, while a report author (`manage_reports`) may see *that* a sheet
    exists and what it totals — with every account number and phone masked — so the
    programme side can reconcile an activity without ever holding bank details.
    Exports and every mutation are finance-only.
    """

    # -- the field leg's plumbing (W-REP-013) --------------------------------- #
    @staticmethod
    def _stamp() -> str:
        return _now().isoformat()

    @staticmethod
    def _not_draft_message(sheet: PaymentSheet) -> str:
        if sheet.status == PaymentSheetStatus.AWAITING_ATTENDANCE:
            return "This sheet is still waiting for the attendance for its activity, so it cannot be finalized yet."
        if sheet.status == PaymentSheetStatus.REJECTED:
            return "This sheet's payees do not match its activity's attendance, so it cannot be finalized."
        return f"A payment sheet in state '{sheet.status}' cannot be finalized."

    @staticmethod
    def _advance_field_submission(sheet: PaymentSheet, actor: Any, target: str, *, reason_code: str = "", reason: str = "", ip=None) -> Optional[dict]:
        """Mirror a verdict onto the submission a **field** sheet arrived on.

        Returns None when there is nothing to mirror — a web-built sheet has no
        submission, and that is the normal case rather than an error.
        """
        if sheet.source != PaymentSheetSource.FIELD or not sheet.submission_id:
            return None
        from workflow.services import WorkflowService

        return WorkflowService.advance_owned_submission(
            actor,
            sheet.submission_id,
            target,
            reason_code=reason_code,
            reason=reason,
            ip=ip,
            surface_ref={"payment_sheet": str(sheet.id)},
        )

    @staticmethod
    def _claim_field_submission(sheet: PaymentSheet, actor: Any, ip=None) -> None:
        """Claim a field sheet's submission on finance's first edit.

        Best-effort by design: a failure to move a mirror must never stop finance
        working on the sheet in front of them.
        """
        from workflow.enums import SubmissionState

        try:
            PaymentService._advance_field_submission(sheet, actor, SubmissionState.UNDER_REVIEW, reason_code=REASON_CLAIMED_IN_PAYMENTS, ip=ip)
        except Exception:  # noqa: BLE001
            logger.exception("Claiming the submission behind payment sheet %s failed", sheet.id)

    @staticmethod
    def _sheets_awaiting(event: dict) -> list:
        """The held sheets a newly committed session might satisfy.

        Matched by the **activity anchor**, exactly as `sessions_for_activity` matches
        in the other direction: a plan row's id for a planned activity, and the
        community + normalized title for an unplanned one. Anything else would pay a
        sheet from the attendance of a different activity.
        """
        from monitoring.enums import PLANNED_ACTIVITY_SOURCES
        from monitoring.services import title_key

        source = event.get("activity_source")
        qs = PaymentSheet.objects.filter(status=PaymentSheetStatus.AWAITING_ATTENDANCE, activity_source=source)
        if source in PLANNED_ACTIVITY_SOURCES:
            if not event.get("activity_row_id"):
                return []
            return list(qs.filter(activity_row_id=event["activity_row_id"]))
        if not event.get("community"):
            return []
        wanted = title_key(event.get("activity_title"))
        if not wanted:
            return []
        return [sheet for sheet in qs.filter(community_id=event["community"]) if title_key(sheet.activity_title) == wanted]

    @staticmethod
    def _validate_against_session(sheet: PaymentSheet, session_id: Any, actor: Any, ip=None) -> dict:
        """Check a held (or rejected) sheet against one attendance session.

        The control the programme asked for: **every payee must be on the attendance
        sheet, and the sheet may not pay more people than attended.** On success the
        sheet becomes a `draft` with each row linked to the attendee it pays; on
        failure it becomes `rejected`, keeps the reasons, and its submission carries
        the same verdict back to the worker.

        No `authorize()` here on purpose: the two callers are the event subscriber
        (running as whoever committed the session — a rule reaching a verdict, with
        nobody in the room) and `revalidate`, which authorizes `manage_payments`
        itself. What keeps this from being a bypass is that it grants no read and
        writes only this sheet.
        """
        from monitoring.services import AttendanceService
        from workflow.enums import SubmissionState

        from .payment_matching import match_payees, unmatched_detail

        found = AttendanceService.get_session(actor or sheet.created_by, session_id)
        if not found["success"]:
            return {"success": False, "message": "That attendance session was not found.", "error_code": "NOT_FOUND"}
        session = found["data"]
        attendees = session.get("attendees") or []

        rows = list(sheet.rows.all().order_by("position", "created_at"))
        payees = [
            {
                "full_name": row.full_name,
                "phone": row.phone,
                "designation": row.designation,
            }
            for row in rows
        ]
        result = match_payees(payees, attendees)
        base = {
            "checked_at": PaymentService._stamp(),
            "session": session["id"],
            "payee_count": result["counts"]["payees"],
            "attendee_count": result["counts"]["attendees"],
            "matched": result["counts"]["matched"],
        }

        if result["errors"]:
            sheet.status = PaymentSheetStatus.REJECTED
            sheet.validation = {**base, "outcome": "rejected", "unmatched": unmatched_detail(payees, result)}
            sheet.save(update_fields=["status", "validation", "updated_at"])
            AuditService.record(
                actor=actor,
                verb=AuditVerb.UPDATE,
                entity_type=_PAYMENT_ENTITY,
                entity_id=sheet.id,
                metadata={"status": sheet.status, "outcome": "rejected", "unmatched": len(sheet.validation["unmatched"]), "session": session["id"]},
                ip=ip,
            )
            detail = sheet.validation["unmatched"]
            names = [row["full_name"] or f"row {row['position']}" for row in detail[:3]]
            extra = len(detail) - len(names)
            reason = ", ".join(names) + (f" and {extra} more" if extra > 0 else "")
            # One name takes "is"; several take "are". The worker reads this sentence
            # in their outcomes, and it is the whole explanation they get.
            verb = "is" if len(detail) == 1 else "are"
            PaymentService._advance_field_submission(
                sheet,
                actor,
                SubmissionState.REJECTED,
                reason_code=REASON_PAYEES_NOT_ON_ATTENDANCE,
                reason=(f"{reason} {verb}" if reason else "Some payees are") + " not on the attendance sheet for this activity.",
                ip=ip,
            )
            return {"success": False, "message": "The payees do not match this activity's attendance.", "error_code": "VALIDATION_ERROR", "data": {"errors": result["errors"]}}

        by_index = {m["index"]: m for m in result["rows"]}
        for index, row in enumerate(rows):
            matched = (by_index.get(index) or {}).get("attendee_id")
            if matched and str(row.attendee_id or "") != str(matched):
                row.attendee_id = matched
                row.save(update_fields=["attendee_id", "updated_at"])
        recovered = sheet.status == PaymentSheetStatus.REJECTED
        sheet.status = PaymentSheetStatus.DRAFT
        sheet.attendance_session_id = session["id"]
        sheet.validation = {**base, "outcome": "matched", "unmatched": [], **({"recovered_from_rejection": True} if recovered else {})}
        sheet.save(update_fields=["status", "attendance_session_id", "validation", "updated_at"])
        AuditService.record(
            actor=actor,
            verb=AuditVerb.UPDATE,
            entity_type=_PAYMENT_ENTITY,
            entity_id=sheet.id,
            metadata={"status": sheet.status, "outcome": "matched", "session": session["id"], "matched": result["counts"]["matched"]},
            ip=ip,
        )
        return {"success": True, "message": "The payees match this activity's attendance.", "data": PaymentService._serialize(sheet, unmasked=True, detail=True)}

    @staticmethod
    @transaction.atomic
    def revalidate(requester: Any, sheet_id: Any, ip=None) -> dict:
        """Re-run the attendance check by hand (finance).

        The manual counterpart to the event: a sheet held while the attendance was
        still in Tier-B review, or rejected against the wrong sitting, can be
        re-checked without anybody re-filing.

        A recovered `rejected` sheet reopens to `draft` while its **submission stays
        rejected** — `rejected` is terminal in the submission state machine, and
        re-opening it would tell the worker to expect a second verdict that is not
        coming. `validation.recovered_from_rejection` records the asymmetry.
        """
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        sheet = PaymentSheet.objects.select_for_update().filter(id=sheet_id).first()
        if not sheet:
            return {"success": False, "message": "Payment sheet not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, sheet.project_id):
            return project_forbidden("You do not have permission to view this payment sheet.")
        if sheet.status not in (PaymentSheetStatus.AWAITING_ATTENDANCE, PaymentSheetStatus.REJECTED):
            return {"success": False, "message": f"A payment sheet in state '{sheet.status}' has nothing to re-check.", "error_code": "INVALID_TRANSITION"}

        from monitoring.services import AttendanceService

        sessions = (
            AttendanceService.sessions_for_activity(
                requester,
                sheet.community_id,
                sheet.activity_source,
                activity_row_id=str(sheet.activity_row_id) if sheet.activity_row_id else None,
                activity_title=sheet.activity_title,
                start=sheet.activity_start,
                end=sheet.activity_end,
            ).get("data")
            or []
        )
        taken = {
            str(x)
            for x in PaymentSheet.objects.filter(attendance_session_id__in=[s["id"] for s in sessions]).exclude(id=sheet.id).values_list("attendance_session_id", flat=True)
        }
        open_sessions = [s for s in sessions if s["id"] not in taken]
        if not open_sessions:
            return {
                "success": False,
                "message": "There is still no unpaid attendance sheet for this activity.",
                "error_code": "NOT_FOUND",
                "data": PaymentService._serialize(sheet, unmasked=True, detail=True),
            }

        last = None
        for session in open_sessions:
            last = PaymentService._validate_against_session(sheet, session["id"], requester, ip=ip)
            if last["success"]:
                return last
        return last

    # -- read ---------------------------------------------------------------- #
    @staticmethod
    def _unmasked(requester: Any) -> bool:
        return authorize(requester, Permission.MANAGE_PAYMENTS)["success"]

    @staticmethod
    def _row_gaps(row: PaymentRow) -> list:
        """Which required fields a payable row is still missing (REP-03)."""
        if row.excluded:
            return []
        gaps = [label for field, label in _REQUIRED_PAID_FIELDS if not (getattr(row, field) or "").strip()]
        if row.amount <= 0:
            gaps.append("amount")
        return gaps

    @staticmethod
    def _serialize_row(row: PaymentRow, *, unmasked: bool) -> dict:
        return {
            "id": str(row.id),
            "attendee": str(row.attendee_id) if row.attendee_id else None,
            "position": row.position,
            "full_name": row.full_name,
            "sex": row.sex,
            "designation": row.designation,
            "phone": row.phone if unmasked else _mask_tail(row.phone, 3),
            "account_name": row.account_name,
            "account_number": row.account_number if unmasked else _mask_tail(row.account_number),
            "bank_name": row.bank_name,
            "amount": row.amount,
            "signature_present": row.signature_present,
            "excluded": row.excluded,
            "exclusion_reason": row.exclusion_reason,
            "masked": not unmasked,
            "missing_fields": PaymentService._row_gaps(row),
        }

    @staticmethod
    def _serialize(sheet: PaymentSheet, *, unmasked: bool, detail: bool = False) -> dict:
        rows = list(sheet.rows.all())
        payable = [r for r in rows if not r.excluded]
        data = {
            "id": str(sheet.id),
            # Null while a field sheet waits for its attendance (W-REP-013).
            "attendance_session": str(sheet.attendance_session_id) if sheet.attendance_session_id else None,
            "project": str(sheet.project_id) if sheet.project_id else None,
            "community": str(sheet.community_id) if sheet.community_id else None,
            "activity_title": sheet.activity_title,
            "activity_location": sheet.activity_location,
            "activity_start": _date_str(sheet.activity_start),
            "activity_end": _date_str(sheet.activity_end),
            "activity_source": sheet.activity_source,
            "activity_row_id": str(sheet.activity_row_id) if sheet.activity_row_id else None,
            "status": sheet.status,
            "status_label": sheet.get_status_display(),
            "source": sheet.source,
            "submission": str(sheet.submission_id) if sheet.submission_id else None,
            # Why the sheet is in the state it is in — finance reads a reason, not a
            # status (`unmatched` names the people, never their bank details).
            "validation": sheet.validation or {},
            # The server's answer to "may I freeze this?", so a disabled button and
            # the endpoint's refusal can never disagree.
            "can_finalize": sheet.status == PaymentSheetStatus.DRAFT,
            "notes": sheet.notes,
            "finalized_by": sheet.finalized_by or {},
            "row_count": len(rows),
            "paid_count": len(payable),
            "excluded_count": len(rows) - len(payable),
            # Totals are computed, never stored — a stored total is a number that can
            # disagree with the rows it claims to sum.
            "total_amount": sum(r.amount for r in payable),
            "signatures_present": sum(1 for r in payable if r.signature_present),
            "incomplete_count": sum(1 for r in payable if PaymentService._row_gaps(r)),
            "masked": not unmasked,
            "created_at": sheet.created_at.isoformat(),
            "updated_at": sheet.updated_at.isoformat() if sheet.updated_at else None,
        }
        if detail:
            data["rows"] = [PaymentService._serialize_row(r, unmasked=unmasked) for r in rows]
        return data

    @staticmethod
    def list_sheets(requester: Any, filters: Optional[dict] = None, ip=None) -> dict:
        """The sheet list. Audited: a list of who was paid for what is itself a
        financial-PII view (W-REP-006)."""
        auth = _authorize_any(requester, Permission.MANAGE_PAYMENTS, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        filters = filters or {}
        qs = scope_to_projects(requester, PaymentSheet.objects.all().prefetch_related("rows"))
        if filters.get("project"):
            qs = qs.filter(project_id=filters["project"])
        # `community_id` is a soft UUID reference, not an FK — `projects` sits below
        # `reporting`, and the sheet already copies its activity header rather than
        # joining for it (see PaymentSheet). Filtering on the stored id needs no join
        # and no import.
        if filters.get("community"):
            qs = qs.filter(community_id=filters["community"])
        if filters.get("status"):
            qs = qs.filter(status=filters["status"])
        if filters.get("session"):
            qs = qs.filter(attendance_session_id=filters["session"])
        if filters.get("search"):
            from common.search import search_q

            # Phase 52: the activity a sheet paid for, where, and a payee's name — never
            # a bank detail, so a search box cannot become an account-number lookup.
            qs = qs.filter(search_q(filters["search"], ["activity_title", "activity_location", "rows__full_name"])).distinct()
        unmasked = PaymentService._unmasked(requester)
        sheets = [PaymentService._serialize(s, unmasked=unmasked) for s in qs]
        AuditService.record(
            actor=requester,
            verb=AuditVerb.VIEW,
            entity_type=_PAYMENT_ENTITY,
            entity_id="",
            metadata={"view": "list", "count": len(sheets), "masked": not unmasked, "filters": {k: str(v) for k, v in filters.items() if v}},
            ip=ip,
        )
        return {"success": True, "message": "Payment sheets.", "data": sheets}

    @staticmethod
    def get_sheet(requester: Any, sheet_id: Any, ip=None) -> dict:
        auth = _authorize_any(requester, Permission.MANAGE_PAYMENTS, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        sheet = PaymentSheet.objects.filter(id=sheet_id).prefetch_related("rows").first()
        if not sheet:
            return {"success": False, "message": "Payment sheet not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, sheet.project_id):
            return project_forbidden("You do not have permission to view this payment sheet.")
        unmasked = PaymentService._unmasked(requester)
        AuditService.record(
            actor=requester,
            verb=AuditVerb.VIEW,
            entity_type=_PAYMENT_ENTITY,
            entity_id=sheet.id,
            metadata={"view": "detail", "rows": sheet.rows.count(), "masked": not unmasked},
            ip=ip,
        )
        return {"success": True, "message": "Payment sheet.", "data": PaymentService._serialize(sheet, unmasked=unmasked, detail=True)}

    @staticmethod
    def session_options(requester: Any, project_id: Any = None) -> dict:
        """Committed attendance sessions the finance user may build a sheet from
        (FR-W-071 trigger), each carrying the sheet it already has if any.

        A session that already has a sheet is listed rather than hidden — the useful
        answer to "where is the payment sheet for this activity?" is a link to it, not
        an absence.
        """
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        from monitoring.services import AttendanceService

        listed = AttendanceService.committed_sessions(requester, project_id=project_id)
        if not listed["success"]:
            return listed
        existing = {str(s.attendance_session_id): str(s.id) for s in PaymentSheet.objects.all()}
        options = [
            {
                "id": session["id"],
                "activity_title": session["activity_title"],
                "activity_location": session["activity_location"],
                "activity_start": session["activity_start"],
                "activity_end": session["activity_end"],
                "community": session["community"],
                "community_name": session.get("community_name", ""),
                "project": session["project"],
                "source": session["source"],
                "attendee_count": session["attendee_count"],
                "payment_sheet": existing.get(session["id"]),
            }
            for session in listed["data"]
        ]
        return {"success": True, "message": "Committed sessions.", "data": options}

    # -- create -------------------------------------------------------------- #
    @staticmethod
    def create_from_session(requester: Any, data: dict, ip=None) -> dict:
        """One row per attendee of the selected committed session (FR-W-071 step 1).

        A session row *is* the commitment — web entry, mobile venue capture and the
        Tier-B paper path each create one only once the capture is confirmed — so
        "committed" is checked as: the session resolves through monitoring's seam, and
        it has attendees to pay. An empty session is refused rather than producing a
        sheet with nothing on it.
        """
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        session_id = data.get("attendance_session")
        if not session_id:
            return {"success": False, "message": "An attendance session is required.", "error_code": "VALIDATION_ERROR"}

        from monitoring.services import AttendanceService

        found = AttendanceService.get_session(requester, session_id)
        if not found["success"]:
            return {"success": False, "message": "That attendance session was not found.", "error_code": "NOT_FOUND"}
        session = found["data"]
        attendees = session.get("attendees") or []
        if not attendees:
            return {"success": False, "message": "That session has no attendees, so there is nothing to pay.", "error_code": "VALIDATION_ERROR"}
        if PaymentSheet.objects.filter(attendance_session_id=session["id"]).exists():
            return {"success": False, "message": "A payment sheet already exists for that session.", "error_code": "VALIDATION_ERROR"}

        with transaction.atomic():
            sheet = PaymentSheet.objects.create(
                attendance_session_id=session["id"],
                project_id=session.get("project"),
                community_id=session.get("community"),
                activity_title=session["activity_title"],
                activity_location=session.get("activity_location") or "",
                activity_start=session.get("activity_start") or None,
                activity_end=session.get("activity_end") or None,
                # The session's own anchor, so a web-built sheet and a field-filed one
                # describe the activity they pay for the same way.
                activity_source=session.get("activity_source") or ActivitySource.UNPLANNED,
                activity_row_id=session.get("activity_row_id") or None,
                source=PaymentSheetSource.WEB,
                validation={
                    "outcome": "prefilled",
                    "checked_at": PaymentService._stamp(),
                    "session": session["id"],
                    "payee_count": len(attendees),
                    "attendee_count": len(attendees),
                    "matched": len(attendees),
                    "unmatched": [],
                },
                notes=(data.get("notes") or "").strip(),
                created_by=requester if getattr(requester, "pk", None) else None,
            )
            PaymentRow.objects.bulk_create(
                [
                    PaymentRow(
                        sheet=sheet,
                        attendee_id=attendee["id"],
                        position=index,
                        full_name=attendee.get("full_name") or "",
                        # The attendance row already holds the option code, so a sheet
                        # built from a session carries the same GESI datum a
                        # photographed one now reads off the form's Gender column.
                        sex=attendee.get("sex") or "",
                        designation=attendee.get("designation") or "",
                        # The attendance sheet's phone is the participant's own; it seeds
                        # the payment row and stays editable (a bank contact may differ).
                        phone=attendee.get("phone") or "",
                        signature_present=bool(attendee.get("signature_present")),
                        created_by=requester if getattr(requester, "pk", None) else None,
                    )
                    for index, attendee in enumerate(attendees)
                ]
            )
            AuditService.record(
                actor=requester,
                verb=AuditVerb.CREATE,
                entity_type=_PAYMENT_ENTITY,
                entity_id=sheet.id,
                metadata={"attendance_session": session["id"], "rows": len(attendees)},
                ip=ip,
            )
        sheet.refresh_from_db()
        return {"success": True, "message": "Payment sheet created from the session's attendees.", "http_status": 201, "data": PaymentService._serialize(sheet, unmasked=True, detail=True)}

    # -- edit ---------------------------------------------------------------- #
    @staticmethod
    @transaction.atomic
    def update_sheet(requester: Any, sheet_id: Any, data: dict, ip=None) -> dict:
        """Fill in bank fields and amounts, or exclude an attendee with a reason.

        Validation is per field and per row: an account number is either blank or ten
        digits (`validate_nuban`), an amount is a whole number of naira, and excluding
        a row demands a reason. The audit metadata records *which* fields changed on
        which rows and never their values — an audit log that quotes account numbers
        has copied the PII it exists to protect.
        """
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        sheet = PaymentSheet.objects.select_for_update().filter(id=sheet_id).first()
        if not sheet:
            return {"success": False, "message": "Payment sheet not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, sheet.project_id):
            return project_forbidden("You do not have permission to view this payment sheet.")
        if sheet.status == PaymentSheetStatus.FINALIZED:
            return {"success": False, "message": "A finalized payment sheet is the disbursement record and can no longer be edited.", "error_code": "INVALID_TRANSITION"}
        if sheet.status == PaymentSheetStatus.REJECTED:
            # Editing a rejected sheet into a payable one would launder the refusal:
            # the payees still are not on the attendance. Re-check it, or have the
            # field send a corrected record.
            return {
                "success": False,
                "message": "This sheet's payees do not match its attendance. Re-check it against the attendance, or ask the field officer to send a corrected sheet.",
                "error_code": "INVALID_TRANSITION",
            }
        # A field sheet finance has started working on is claimed, so the worker sees
        # their record is in hand rather than still merely delivered (§7.13).
        PaymentService._claim_field_submission(sheet, requester)

        changed: dict[str, list] = {}
        if "notes" in data:
            sheet.notes = (data.get("notes") or "").strip()[:500]
            sheet.save(update_fields=["notes", "updated_at"])
            changed["sheet"] = ["notes"]

        rows = {str(r.id): r for r in sheet.rows.all()}
        for patch in data.get("rows") or []:
            row = rows.get(str(patch.get("id")))
            if row is None:
                return {"success": False, "message": "That row is not on this payment sheet.", "error_code": "VALIDATION_ERROR"}
            applied, error = PaymentService._apply_row_patch(row, patch)
            if error:
                return error
            if applied:
                row.save(update_fields=[*applied, "updated_at"])
                changed[str(row.id)] = applied

        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type=_PAYMENT_ENTITY, entity_id=sheet.id, metadata={"changed": {k: sorted(v) for k, v in changed.items()}}, ip=ip)
        sheet.refresh_from_db()
        return {"success": True, "message": "Payment sheet saved.", "data": PaymentService._serialize(sheet, unmasked=True, detail=True)}

    @staticmethod
    def _apply_row_patch(row: PaymentRow, patch: dict) -> tuple:
        """Validate and apply one row patch → `(changed field names, error | None)`."""
        from django.core.exceptions import ValidationError as DjangoValidationError

        from common.validators import validate_ng_phone_number, validate_nuban

        applied: list[str] = []
        for field in _ROW_FIELDS:
            if field not in patch:
                continue
            value = patch.get(field)
            if field == "amount":
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    return applied, {"success": False, "message": "An amount is a whole number of naira, zero or more.", "error_code": "VALIDATION_ERROR"}
            elif field in ("signature_present", "excluded"):
                value = bool(value)
            else:
                value = (value or "").strip()
                if field == "account_number" and value:
                    try:
                        validate_nuban(value)
                    except DjangoValidationError as exc:
                        return applied, {"success": False, "message": exc.messages[0], "error_code": "VALIDATION_ERROR"}
                if field == "phone" and value:
                    try:
                        validate_ng_phone_number(value)
                    except DjangoValidationError as exc:
                        return applied, {"success": False, "message": exc.messages[0], "error_code": "VALIDATION_ERROR"}
            if getattr(row, field) != value:
                setattr(row, field, value)
                applied.append(field)

        # Excluding an attendee must say why (FR-W-071 alternate flow) and cannot leave
        # an amount behind — an excluded attendee is not paid, so the sheet's total
        # must not count them.
        if row.excluded:
            if not (row.exclusion_reason or "").strip():
                return applied, {"success": False, "message": f"Say why {row.full_name or 'this attendee'} is not being paid — the row is kept, not deleted.", "error_code": "VALIDATION_ERROR"}
            if row.amount:
                row.amount = 0
                if "amount" not in applied:
                    applied.append("amount")
        elif row.exclusion_reason:
            row.exclusion_reason = ""
            if "exclusion_reason" not in applied:
                applied.append("exclusion_reason")
        return applied, None

    # -- lifecycle ----------------------------------------------------------- #
    @staticmethod
    @transaction.atomic
    def finalize(requester: Any, sheet_id: Any, ip=None) -> dict:
        """Freeze the sheet as the disbursement record.

        Single-role for v1 (ADD-REP Open Item 3): the finance holder who filled the
        sheet in may also finalize it. Every payable row must be complete first —
        finalizing a sheet with a missing account number would publish an unpayable
        record as an authoritative one.
        """
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        sheet = PaymentSheet.objects.select_for_update().filter(id=sheet_id).first()
        if not sheet:
            return {"success": False, "message": "Payment sheet not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, sheet.project_id):
            return project_forbidden("You do not have permission to view this payment sheet.")
        if sheet.status == PaymentSheetStatus.FINALIZED:
            return {"success": False, "message": "That payment sheet is already finalized.", "error_code": "INVALID_TRANSITION"}
        if sheet.status != PaymentSheetStatus.DRAFT:
            # `awaiting_attendance` and `rejected` are both "not checked against an
            # attendance sheet yet", and freezing one would make an unverified sheet
            # the disbursement record.
            return {"success": False, "message": PaymentService._not_draft_message(sheet), "error_code": "INVALID_TRANSITION"}

        rows = list(sheet.rows.all())
        payable = [r for r in rows if not r.excluded]
        if not payable:
            return {"success": False, "message": "Every attendee on this sheet is excluded — there is nothing to disburse.", "error_code": "VALIDATION_ERROR"}
        incomplete = [(r.full_name or "an attendee", PaymentService._row_gaps(r)) for r in payable if PaymentService._row_gaps(r)]
        if incomplete:
            name, gaps = incomplete[0]
            more = f" (and {len(incomplete) - 1} other row{'s' if len(incomplete) > 2 else ''})" if len(incomplete) > 1 else ""
            return {"success": False, "message": f"{name} is missing {', '.join(gaps)}{more}.", "error_code": "VALIDATION_ERROR"}

        sheet.status = PaymentSheetStatus.FINALIZED
        sheet.finalized_by = {
            "user": str(requester.pk) if getattr(requester, "pk", None) else None,
            "user_name": _actor_name(requester),
            "at": _now().isoformat(),
            "total_amount": sum(r.amount for r in payable),
            "paid_count": len(payable),
        }
        sheet.save(update_fields=["status", "finalized_by", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.REVIEW, entity_type=_PAYMENT_ENTITY, entity_id=sheet.id, metadata={"status": sheet.status, **sheet.finalized_by}, ip=ip)
        # A field sheet's submission mirrors the sheet (§7.13): finalizing is the
        # verdict the worker is waiting for. Rolled back on a real failure, the same
        # rule `ReportService.approve` follows — a frozen sheet whose record still
        # reads "delivered" is two answers to one question.
        from workflow.enums import SubmissionState

        advanced = PaymentService._advance_field_submission(sheet, requester, SubmissionState.APPROVED, reason_code=REASON_FINALIZED_IN_PAYMENTS)
        if advanced is not None and not advanced["success"] and advanced.get("error_code") != "NOT_FOUND":
            transaction.set_rollback(True)
            return advanced
        return {"success": True, "message": "Payment sheet finalized.", "data": PaymentService._serialize(sheet, unmasked=True, detail=True)}

    @staticmethod
    @transaction.atomic
    def delete_sheet(requester: Any, sheet_id: Any, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        sheet = PaymentSheet.objects.filter(id=sheet_id).first()
        if not sheet:
            return {"success": False, "message": "Payment sheet not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, sheet.project_id):
            return project_forbidden("You do not have permission to view this payment sheet.")
        if sheet.status == PaymentSheetStatus.FINALIZED:
            return {"success": False, "message": "A finalized payment sheet cannot be deleted.", "error_code": "INVALID_TRANSITION"}
        meta = {"attendance_session": str(sheet.attendance_session_id) if sheet.attendance_session_id else None, "rows": sheet.rows.count(), "status": sheet.status}
        sheet.delete()
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type=_PAYMENT_ENTITY, entity_id=sheet_id, metadata=meta, ip=ip)
        return {"success": True, "message": "Payment sheet deleted.", "data": None}

    # -- export seam --------------------------------------------------------- #
    @staticmethod
    def export_context(requester: Any, sheet_id: Any) -> dict:
        """Unmasked sheet data for the XLSX/PDF renderers — finance only.

        The one path that returns full account numbers, and it is not reachable
        without `manage_payments`: a masked export would be a document that looks
        authoritative and cannot be banked (W-REP-006).
        """
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        sheet = PaymentSheet.objects.filter(id=sheet_id).prefetch_related("rows").first()
        if not sheet:
            return {"success": False, "message": "Payment sheet not found.", "error_code": "NOT_FOUND"}
        if not can_see_project(requester, sheet.project_id):
            return project_forbidden("You do not have permission to view this payment sheet.")
        return {"success": True, "message": "Payment sheet export context.", "data": PaymentService._serialize(sheet, unmasked=True, detail=True)}


# --------------------------------------------------------------------------- #
# REP-03 path (c) — the photographed payment sheet (W-REP-014, M-REP-009)
# --------------------------------------------------------------------------- #
_PAYMENT_EXTRACT_ENTITY = "reporting.PaymentExtract"


def _payment_now() -> str:
    return _now().isoformat()


def _payment_extract_contract() -> dict:
    """The column contract handed to the gateway.

    Built here because the semantics are reporting's: the gateway is told there are
    eight columns of these types, two header totals, and nothing else about them — no
    community, no activity, and above all no expected roster (SAD §5.5). A model shown
    who it ought to find reproduces it, and a transcription that could see the answer
    would be worthless as the evidence it exists to be.
    """
    from ai_gateway.services import table_contract

    return table_contract(
        columns=[dict(column) for column in PAYMENT_EXTRACT_COLUMNS],
        header_fields=[dict(field) for field in PAYMENT_EXTRACT_HEADER_FIELDS],
        row_label="payment row",
    )


def _normalized_payee_sex(value) -> str:
    """A transcribed Gender cell → the `sex` option code, or blank.

    `monitoring._normalized_sex`, mirrored — reporting cannot import a private helper
    from monitoring (W-BE-001), and the two lists must agree because a payee's gender
    and an attendee's are the same datum on two pieces of paper. Anything unrecognized
    commits blank rather than guessed.
    """
    raw = str(value or "").strip().lower()
    if raw in ("m", "male"):
        return "male"
    if raw in ("f", "female"):
        return "female"
    return ""


def _payment_bundle_images(data: dict) -> tuple[list, Optional[dict]]:
    """The page images a capture request is handing in, in order (phase 41).

    Accepts `source_images` (the bundle) **and** `source_image` (one id, what every
    shipped handset sends): a device that has not been updated must keep working, or a
    field officer's app silently stops handing in sheets the day the server deploys.

    Every id is checked before anything is created, so a bundle with a bad page 9 is
    refused whole rather than parked with a hole in it — and on a payment sheet a hole
    is ten people who are not on the disbursement.
    """
    raw = data.get("source_images") or ([data["source_image"]] if data.get("source_image") else [])
    if not raw:
        return [], {"success": False, "message": "A photograph of the sheet is required.", "error_code": "VALIDATION_ERROR", "data": {"path": "source_images"}}

    ids, seen = [], set()
    for position, candidate in enumerate(raw, start=1):
        image = MediaService.describe(candidate)
        if not image["success"]:
            return [], {"success": False, "message": f"Upload the photograph first — the image for page {position} was not found.", "error_code": "VALIDATION_ERROR"}
        if not str(image["data"].get("mime") or "").startswith("image/"):
            return [], {"success": False, "message": f"A photograph of the sheet is required (JPEG, PNG or WebP) — page {position} is not an image.", "error_code": "VALIDATION_ERROR"}
        media_id = str(image["data"]["id"])
        # The same photograph twice is a slip of the capture screen, not two pages, and
        # letting it through would pay ten people twice.
        if media_id in seen:
            return [], {"success": False, "message": f"Page {position} is the same photograph as an earlier page. Remove the duplicate before handing the bundle in.", "error_code": "VALIDATION_ERROR"}
        seen.add(media_id)
        ids.append(media_id)
    return ids, None


def _payment_extract_out_of_scope(requester: Any, extract: PaymentExtract) -> bool:
    """The attendance sheet's scope rule, for the payment sheet (phase 50): a
    photographed payment sheet from outside the caller's area reads as not found."""
    if not extract.community_id:
        return False
    from projects.services import CommunityService

    return not CommunityService.in_scope(requester, extract.community_id)


class PaymentExtractService:
    """Upload → extract → review → commit, for a payment sheet filled in on paper.

    The mirror of `monitoring.AttendanceExtractService`, with one difference that runs
    through every method: **the cells are bank details.** So the same three properties
    hold, and the third one harder:

      1. **The model never writes a payment.** It writes onto a `PaymentExtract`; a
         reviewer's commit writes the `PaymentSheet`, through the same service finance
         uses by hand. Downstream cannot tell the difference except by provenance.
      2. **The commit is locked until the sheet has been reviewed** — every row and
         every flag visited (P-ADR-007). Confidence highlights; it never decides. On
         this sheet it barely even highlights: phase 23 measured the placeholder VLM
         reporting 1.00 on cells it read wrong, so the arithmetic and format
         validators are the defence and the human is the backstop.
      3. **The sheet is still matched against the attendance.** A paper route must not
         be a way around the control the field leg established (W-REP-013): a payee
         who was never at the activity is not paid because somebody photographed a
         page. The subset rule flags per row during review and refuses at commit.

    Gated on `MANAGE_PAYMENTS` throughout, except `park` — the field worker handing in
    the paper is not finance, and parking evidence is not a finance action.
    """

    # -- serialization ------------------------------------------------------- #
    @staticmethod
    def _serialize(extract: PaymentExtract, *, detail: bool = False, requester=None, unmasked: bool = False) -> dict:
        rows = extract.cells or []
        flags = extract.flags or []
        unvisited_rows = [row["row_id"] for row in rows if not row.get("visited_at")]
        unvisited_flags = [flag["id"] for flag in flags if not flag.get("visited_at")]
        blocking = [flag["id"] for flag in flags if flag.get("code") == PaymentExtractFlagCode.MISSING_REQUIRED]
        data = {
            "id": str(extract.id),
            "community": str(extract.community_id) if extract.community_id else None,
            "project": str(extract.project_id) if extract.project_id else None,
            "activity_title": extract.activity_title,
            "activity_location": extract.activity_location,
            "activity_start": _date_str(extract.activity_start),
            "activity_end": _date_str(extract.activity_end),
            "activity_source": extract.activity_source,
            "activity_row_id": str(extract.activity_row_id) if extract.activity_row_id else None,
            "state": extract.state,
            "state_label": extract.get_state_display(),
            "row_count": len(rows),
            # Annotated by the list query (`_page_count`) so a queue of fifty bundles is
            # one COUNT rather than fifty; the detail read falls back to the relation.
            "page_count": getattr(extract, "_page_count", None) if getattr(extract, "_page_count", None) is not None else extract.pages.count(),
            "flag_count": len(flags),
            "unvisited_row_count": len(unvisited_rows),
            "unvisited_flag_count": len(unvisited_flags),
            # The server's own answer to "may I commit?", so a disabled button and a
            # refused request can never disagree.
            "can_commit": extract.state == PaymentExtractState.READY_FOR_REVIEW and not unvisited_rows and not unvisited_flags and not blocking and bool(rows),
            "model_tag": extract.model_tag,
            "prompt_version": extract.prompt_version,
            "error": extract.error,
            "rejection_reason": extract.rejection_reason,
            "committed_sheet": str(extract.committed_sheet_id) if extract.committed_sheet_id else None,
            "created_at": extract.created_at.isoformat(),
        }
        if detail:
            data.update(
                {
                    # Masked for a reader without `manage_payments`, exactly as a
                    # committed sheet is (W-REP-006). A transcription is not a lesser
                    # record for masking purposes — it holds the same account numbers.
                    "rows": rows if unmasked else [PaymentExtractService._mask_row(row) for row in rows],
                    "header": extract.header or {},
                    "flags": flags,
                    "columns": [dict(column) for column in PAYMENT_EXTRACT_COLUMNS],
                    "header_fields": [dict(field) for field in PAYMENT_EXTRACT_HEADER_FIELDS],
                    "reviewed_by": extract.reviewed_by or {},
                    "commit_diff": extract.commit_diff or {},
                    "preprocessing": extract.preprocessing or {},
                    "review_blockers": blocking,
                    "unvisited_rows": unvisited_rows,
                    "unvisited_flags": unvisited_flags,
                    "masked": not unmasked,
                    "pages": PaymentExtractService._pages(extract),
                }
            )
        return data

    @staticmethod
    def _mask_row(row: dict) -> dict:
        """One review row with its financial PII masked.

        The account number and phone are masked in the *cell value*, which means a
        masked reader also cannot see what the model read — and that is right: the
        `extracted` value is the account number too.
        """
        cells = {}
        for column, cell in (row.get("cells") or {}).items():
            cell = dict(cell or {})
            if column in ("account_number", "phone"):
                keep = 4 if column == "account_number" else 3
                cell["value"] = _mask_tail(str(cell.get("value") or ""), keep)
                cell["extracted"] = _mask_tail(str(cell.get("extracted") or ""), keep)
            cells[column] = cell
        return {**row, "cells": cells}

    @staticmethod
    def _pages(extract: PaymentExtract) -> list:
        """The bundle's pages, each with a ≤15-min signed GET (P-ADR-008), minted per read.

        The review screen is useless without the images — it exists to compare a
        transcription against a page — so this is not an optional convenience. One
        signing call for the bundle: sixteen round trips for one screen is a real cost
        on a real sheet.
        """
        pages = list(extract.pages.all())
        if not pages:
            return []
        found = MediaService.resolve_download_urls([page.source_image_id for page in pages])
        urls = found if isinstance(found, dict) else {}
        counts: dict = {}
        for row in extract.cells or []:
            key = str(row.get("page") or "")
            counts[key] = counts.get(key, 0) + 1
        return [
            {
                "id": str(page.id),
                "page_number": page.page_number,
                "state": page.state,
                "state_label": page.get_state_display(),
                "row_count": counts.get(str(page.id), 0),
                "model_tag": page.model_tag,
                "prompt_version": page.prompt_version,
                "error": page.error,
                "source_image_url": urls.get(str(page.source_image_id), ""),
            }
            for page in pages
        ]

    # -- park (the device's half) -------------------------------------------- #
    @staticmethod
    @transaction.atomic
    def park(requester: Any, data: dict, ip=None) -> dict:
        """A handset hands in a photographed payment sheet (M-REP-009, FR-M-055).

        `IsAuthenticated` only, and deliberately not `MANAGE_PAYMENTS` or a Tier-B
        check — the same reasoning as MON-04's `park`:

          * the person holding the paper is the field officer who paid people, not
            finance. Requiring the finance permission here would mean the evidence
            could only be handed in by somebody who was not there;
          * parking evidence is not an AI action. An instance with Tier B off must
            still accept the photograph, and a reviewer types it in.

        What it does *not* grant is any read: `list_extracts` and `get` both require
        the finance permission, so an officer cannot see the sheet they handed in —
        the same rule the field leg follows (W-REP-013).
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}

        from monitoring.services import resolve_activity_anchor
        from projects.services import CommunityService

        community_id = str(data.get("community") or "") or None
        if not community_id:
            return {"success": False, "message": "A payment sheet needs the community the activity happened in.", "error_code": "VALIDATION_ERROR", "data": {"path": "community"}}
        if not CommunityService.in_scope(requester, community_id):
            return {"success": False, "message": "That community is outside your assigned area.", "error_code": "FORBIDDEN"}

        anchor, anchor_error = resolve_activity_anchor(requester, data.get("project"), community_id, data.get("activity_source"), data.get("activity_row_id"))
        if anchor_error:
            return anchor_error

        images, image_error = _payment_bundle_images(data)
        if image_error:
            return image_error

        extract = PaymentExtract.objects.create(
            project_id=data.get("project"),
            community_id=community_id,
            activity_title=data["activity_title"],
            activity_location=data.get("activity_location", ""),
            activity_start=data.get("activity_start") or None,
            activity_end=data.get("activity_end") or None,
            activity_source=anchor["activity_source"],
            activity_row_id=anchor["activity_row_id"],
            state=PaymentExtractState.UPLOADED,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        PaymentExtractService._create_pages(requester, extract, images)
        # The financial-PII audit class covers the photographs too (W-REP-006): pages
        # of account numbers arriving on the instance is a financial-PII event, even
        # before anybody has read them.
        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type=_PAYMENT_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={"source_images": images, "page_count": len(images), "parked_by_device": True, "activity_source": extract.activity_source},
            ip=ip,
        )
        message = "Sheet received. Finance will enter it." if len(images) == 1 else f"All {len(images)} pages received. Finance will enter them."
        return {"success": True, "message": message, "http_status": 201, "data": PaymentExtractService._serialize(extract, detail=True, unmasked=True)}

    # -- read ---------------------------------------------------------------- #
    @staticmethod
    def list_extracts(requester: Any, community_id=None, state: str = "", ip=None) -> dict:
        auth = _authorize_any(requester, Permission.MANAGE_PAYMENTS, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        qs = PaymentExtract.objects.annotate(_page_count=Count("pages"))
        if community_id:
            qs = qs.filter(community_id=community_id)
        if state:
            qs = qs.filter(state=state)
        from django.db.models import Q

        from projects.services import CommunityService

        anchored = {str(c) for c in qs.exclude(community_id__isnull=True).values_list("community_id", flat=True).distinct()}
        qs = qs.filter(Q(community_id__isnull=True) | Q(community_id__in=CommunityService.in_scope_ids(requester, anchored)))
        extracts = list(qs)
        # Collecting on the list too, since this is where finance waits: a job that
        # finished — or failed — must show it here, or a failed read says "extracting"
        # for ever. A bundle whose late page is mid-read is picked up by `_collect`'s
        # own state check (phase 41).
        for extract in extracts:
            PaymentExtractService._collect(requester, extract)
        AuditService.record(
            actor=requester,
            verb=AuditVerb.VIEW,
            entity_type=_PAYMENT_EXTRACT_ENTITY,
            entity_id="",
            metadata={"view": "list", "count": len(extracts)},
            ip=ip,
        )
        return {"success": True, "message": "Payment sheet transcriptions.", "data": [PaymentExtractService._serialize(e) for e in extracts]}

    @staticmethod
    def get(requester: Any, extract_id: Any, ip=None) -> dict:
        auth = _authorize_any(requester, Permission.MANAGE_PAYMENTS, Permission.MANAGE_REPORTS)
        if not auth["success"]:
            return auth
        extract = PaymentExtract.objects.filter(id=extract_id).first()
        if not extract or _payment_extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Payment sheet transcription not found.", "error_code": "NOT_FOUND"}
        PaymentExtractService._collect(requester, extract)
        extract.refresh_from_db()
        unmasked = authorize(requester, Permission.MANAGE_PAYMENTS)["success"]
        AuditService.record(
            actor=requester,
            verb=AuditVerb.VIEW,
            entity_type=_PAYMENT_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={"view": "detail", "masked": not unmasked},
            ip=ip,
        )
        return {"success": True, "message": "Payment sheet transcription.", "data": PaymentExtractService._serialize(extract, detail=True, requester=requester, unmasked=unmasked)}

    # -- digitize ------------------------------------------------------------ #
    @staticmethod
    def digitize(requester: Any, extract_id: Any, ip=None) -> dict:
        """Ask the model to read a parked sheet (W-REP-014).

        Tier B gated: with the tier off this answers `SERVICE_UNAVAILABLE` and the
        reviewer types the rows instead (`save_review` on an `uploaded` extract), so
        turning the tier off removes the offer and never strands a photograph.
        """
        from ai_gateway.services import vision_enabled

        if not vision_enabled():
            return {"success": False, "message": "Paper-sheet digitization is not enabled on this instance.", "error_code": "SERVICE_UNAVAILABLE"}
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth

        # A short lock of its own, **not** `@transaction.atomic` on the method — the same
        # reasoning as `monitoring.AttendanceExtractService.digitize`, which carries the
        # full note: `select_for_update` needs a transaction (it had none, and no test
        # could catch that because pytest-django runs inside one), while wrapping the
        # whole method would enqueue the Celery task before its job row commits, since
        # `_enqueue_extraction` calls `.delay()` rather than `transaction.on_commit`.
        with transaction.atomic():
            extract = PaymentExtract.objects.select_for_update().filter(id=extract_id).first()
            if not extract or _payment_extract_out_of_scope(requester, extract):
                return {"success": False, "message": "Payment sheet transcription not found.", "error_code": "NOT_FOUND"}
            # A bundle under review may have gained a page (phase 41), and that page has
            # to be readable — otherwise "add page 16" is an action with no way to finish
            # it. `_queue_pages` refuses when nothing is actually unread, so this only
            # has to exclude the two terminal states and a read already in flight.
            if extract.state in (PaymentExtractState.COMMITTED, PaymentExtractState.REJECTED, PaymentExtractState.EXTRACTING):
                return {"success": False, "message": f"This sheet is {extract.get_state_display().lower()} — it cannot be sent for reading again.", "error_code": "INVALID_TRANSITION"}

        queued = PaymentExtractService._queue_pages(requester, extract, ip=ip)
        if not queued["success"]:
            # The row stays, carrying the reason. A page somebody photographed must
            # not vanish because the sidecar was down.
            extract.refresh_from_db()
            return {**queued, "data": PaymentExtractService._serialize(extract, detail=True, unmasked=True)}

        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type=_PAYMENT_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata=queued["data"],
            ip=ip,
        )
        extract.refresh_from_db()
        # The inline fallback (no broker) hands back finished jobs, so land them now.
        PaymentExtractService._collect(requester, extract)
        extract.refresh_from_db()
        pages = queued["data"]["pages_queued"]
        return {
            "success": True,
            "message": "Reading the sheet." if pages == 1 else f"Reading all {pages} pages.",
            "http_status": 202,
            "data": PaymentExtractService._serialize(extract, detail=True, unmasked=True),
        }

    # -- pages --------------------------------------------------------------- #
    @staticmethod
    def _create_pages(requester: Any, extract: PaymentExtract, images: list, *, start_at: int = 1) -> list:
        """The bundle's page rows, numbered in the order they were handed in."""
        return PaymentExtractPage.objects.bulk_create(
            [
                PaymentExtractPage(
                    extract=extract,
                    page_number=start_at + offset,
                    source_image_id=media_id,
                    state=PaymentExtractPageState.UPLOADED,
                    created_by=requester if getattr(requester, "pk", None) else None,
                )
                for offset, media_id in enumerate(images)
            ]
        )

    @staticmethod
    def _queue_pages(requester: Any, extract: PaymentExtract, ip=None) -> dict:
        """One vision job **per page** (phase 41).

        Sixteen small strict-JSON reads rather than one impossible one. Not only a token
        budget: a model asked for 160 rows in one response is being asked for the
        request most likely to be truncated halfway down — in the feature where a
        silently short answer means people do not get paid. Per page, a truncated
        answer is one page that failed, visibly, and it is re-read on its own.
        """
        from ai_gateway.services import AIGatewayService

        pages = [page for page in extract.pages.all() if page.state in (PaymentExtractPageState.UPLOADED, PaymentExtractPageState.FAILED)]
        if not pages:
            return {"success": False, "message": "Every page of this bundle has already been read.", "error_code": "INVALID_TRANSITION"}

        contract = _payment_extract_contract()
        queued, failures = [], []
        for page in pages:
            result = AIGatewayService.extract_table(
                requester,
                permission=Permission.MANAGE_PAYMENTS,
                # The **extract** is the subject: the reviewable thing is the bundle,
                # and that is what a provenance question is asked about.
                subject_id=extract.id,
                media_id=page.source_image_id,
                contract=contract,
                ip=ip,
            )
            if not result["success"]:
                page.state = PaymentExtractPageState.FAILED
                page.error = result["message"][:500]
                page.save(update_fields=["state", "error", "updated_at"])
                failures.append(result)
                continue
            job = result["data"]
            page.state = PaymentExtractPageState.EXTRACTING
            page.job_id = job["id"]
            page.model_tag = job["model_tag"]
            page.prompt_version = job["prompt_version"]
            page.error = ""
            page.save(update_fields=["state", "job_id", "model_tag", "prompt_version", "error", "updated_at"])
            queued.append(job)

        if not queued:
            first = failures[0]
            PaymentExtract.objects.filter(id=extract.id).update(state=PaymentExtractState.FAILED, error=first["message"][:500])
            return first

        # A bundle that already holds rows stays **reviewable** while a late page reads.
        # Moving it to `extracting` would lock `save_review` and throw finance out of
        # the fifteen pages of account numbers they were part-way through.
        fields = {"job_id": queued[0]["id"], "model_tag": queued[0]["model_tag"], "prompt_version": queued[0]["prompt_version"], "error": ""}
        if not (extract.cells or []):
            fields["state"] = PaymentExtractState.EXTRACTING
        PaymentExtract.objects.filter(id=extract.id).update(**fields)
        return {
            "success": True,
            "message": "Reading the sheet.",
            "data": {
                "pages_queued": len(queued),
                "pages_failed": len(failures),
                "jobs": [job["id"] for job in queued],
                "model_tag": queued[0]["model_tag"],
                "prompt_version": queued[0]["prompt_version"],
            },
        }

    @staticmethod
    @transaction.atomic
    def add_page(requester: Any, extract_id: Any, data: dict, ip=None) -> dict:
        """Append a page to a bundle already handed in (phase 41).

        **Two callers.** Finance may add a page any time before the bundle is settled.
        So may **the device that parked it**, but only while the bundle is still
        `uploaded` — nobody has begun transcribing. That second caller is what makes the
        offline story work: `park` deliberately needs no finance permission, because the
        person holding sixteen sheets of paper is the officer who paid people, so
        demanding that permission to *finish* the same bundle would mean a handset that
        lost signal after fifteen pages could never hand in the sixteenth. Once finance
        is working on the bundle the officer is out — a page arriving under somebody
        mid-review changes who gets paid, and that is finance's call.
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        extract = PaymentExtract.objects.select_for_update().filter(id=extract_id).first()
        if not extract or _payment_extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Payment sheet transcription not found.", "error_code": "NOT_FOUND"}
        settled = PaymentExtractService._refuse_if_settled(extract, "add a page to")
        if settled:
            return settled

        owner = bool(getattr(requester, "pk", None)) and extract.created_by_id == requester.pk and extract.state == PaymentExtractState.UPLOADED
        if not owner:
            auth = authorize(requester, Permission.MANAGE_PAYMENTS)
            if not auth["success"]:
                return auth

        images, image_error = _payment_bundle_images(data)
        if image_error:
            return image_error
        existing = {str(page.source_image_id) for page in extract.pages.all()}
        if [media_id for media_id in images if media_id in existing]:
            return {"success": False, "message": "That photograph is already a page of this bundle.", "error_code": "VALIDATION_ERROR"}

        last = extract.pages.order_by("-page_number").first()
        PaymentExtractService._create_pages(requester, extract, images, start_at=(last.page_number + 1) if last else 1)
        PaymentExtractService._revalidate(requester, extract)
        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type=_PAYMENT_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={"pages_added": len(images), "source_images": images, "by_device": owner},
            ip=ip,
        )
        extract.refresh_from_db()
        return {
            "success": True,
            "message": f"{len(images)} page(s) added. Send the bundle for reading, or type the new page in.",
            "data": PaymentExtractService._serialize(extract, detail=True, requester=requester, unmasked=True),
        }

    @staticmethod
    @transaction.atomic
    def replace_page_image(requester: Any, extract_id: Any, page_id: Any, data: dict, ip=None) -> dict:
        """Re-photograph one page, keeping every other page's transcription.

        This is the method the page table exists for. A thumb over the corner of page 7
        of sixteen must cost page 7 — not the six pages of account numbers already
        checked above it and the nine below.
        """
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        extract = PaymentExtract.objects.select_for_update().filter(id=extract_id).first()
        if not extract or _payment_extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Payment sheet transcription not found.", "error_code": "NOT_FOUND"}
        settled = PaymentExtractService._refuse_if_settled(extract, "re-photograph a page of")
        if settled:
            return settled
        page = extract.pages.filter(id=page_id).first()
        if not page:
            return {"success": False, "message": "That page is not part of this bundle.", "error_code": "NOT_FOUND"}

        images, image_error = _payment_bundle_images(data)
        if image_error:
            return image_error
        if len(images) != 1:
            return {"success": False, "message": "Replacing a page takes exactly one photograph.", "error_code": "VALIDATION_ERROR", "data": {"path": "source_image"}}

        page.source_image_id = images[0]
        page.state = PaymentExtractPageState.UPLOADED
        page.job_id = None
        page.model_tag = ""
        page.prompt_version = ""
        page.preprocessing = {}
        page.error = ""
        page.save(update_fields=["source_image_id", "state", "job_id", "model_tag", "prompt_version", "preprocessing", "error", "updated_at"])
        PaymentExtractService._drop_page_rows(requester, extract, page)
        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type=_PAYMENT_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={"page": str(page.id), "page_number": page.page_number, "source_image": images[0], "rephotographed": True},
            ip=ip,
        )
        extract.refresh_from_db()
        return {
            "success": True,
            "message": f"Page {page.page_number} replaced. Send it for reading, or type it in.",
            "data": PaymentExtractService._serialize(extract, detail=True, requester=requester, unmasked=True),
        }

    @staticmethod
    @transaction.atomic
    def remove_page(requester: Any, extract_id: Any, page_id: Any, ip=None) -> dict:
        """Drop a page — the same sheet photographed twice, most often, which on a
        payment bundle would otherwise pay ten people twice.

        The pages after it are renumbered so the bundle stays 1..n: the numbers are the
        bundle's own order, and a hole in them reads as a missing page to every
        validator and every reviewer.
        """
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        extract = PaymentExtract.objects.select_for_update().filter(id=extract_id).first()
        if not extract or _payment_extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Payment sheet transcription not found.", "error_code": "NOT_FOUND"}
        settled = PaymentExtractService._refuse_if_settled(extract, "remove a page from")
        if settled:
            return settled
        page = extract.pages.filter(id=page_id).first()
        if not page:
            return {"success": False, "message": "That page is not part of this bundle.", "error_code": "NOT_FOUND"}
        if extract.pages.count() == 1:
            return {"success": False, "message": "A bundle cannot lose its only page. Reject the sheet instead, so the reason is kept.", "error_code": "VALIDATION_ERROR"}

        number = page.page_number
        PaymentExtractService._drop_page_rows(requester, extract, page, revalidate=False)
        page.delete()
        # Renumber in two passes: page numbers are unique per extract, so shifting 8→7
        # while 7 still exists would trip the constraint.
        following = list(extract.pages.filter(page_number__gt=number).order_by("page_number"))
        for offset, later in enumerate(following):
            later.page_number = 10_000 + offset
            later.save(update_fields=["page_number", "updated_at"])
        for offset, later in enumerate(following):
            later.page_number = number + offset
            later.save(update_fields=["page_number", "updated_at"])
        PaymentExtractService._renumber_rows(requester, extract)
        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type=_PAYMENT_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={"page_removed": str(page_id), "page_number": number, "pages_renumbered": len(following)},
            ip=ip,
        )
        extract.refresh_from_db()
        return {"success": True, "message": f"Page {number} removed.", "data": PaymentExtractService._serialize(extract, detail=True, requester=requester, unmasked=True)}

    @staticmethod
    def _refuse_if_settled(extract: PaymentExtract, verb: str) -> Optional[dict]:
        """A committed or rejected bundle is history and its pages are its provenance."""
        if extract.state in (PaymentExtractState.COMMITTED, PaymentExtractState.REJECTED):
            return {"success": False, "message": f"This sheet is {extract.get_state_display().lower()} — you cannot {verb} it.", "error_code": "INVALID_TRANSITION"}
        return None

    @staticmethod
    def _drop_page_rows(requester: Any, extract: PaymentExtract, page: PaymentExtractPage, *, revalidate: bool = True) -> None:
        """Forget one page's rows, keeping every other page's rows and visits."""
        rows = [row for row in (extract.cells or []) if str(row.get("page") or "") != str(page.id)]
        extract.cells = PaymentExtractService._ordered(rows)
        fields = ["cells", "updated_at"]
        if revalidate:
            extract.flags = PaymentExtractService._validate(requester, extract)
            fields.insert(1, "flags")
        extract.save(update_fields=fields)

    @staticmethod
    def _renumber_rows(requester: Any, extract: PaymentExtract) -> None:
        """Re-stamp `page_number` on the rows after a page was removed, then re-validate."""
        numbers = {str(page.id): page.page_number for page in extract.pages.all()}
        rows = [{**row, "page_number": numbers.get(str(row.get("page") or ""), row.get("page_number") or 1)} for row in (extract.cells or [])]
        extract.cells = PaymentExtractService._ordered(rows)
        extract.flags = PaymentExtractService._validate(requester, extract)
        extract.save(update_fields=["cells", "flags", "updated_at"])

    @staticmethod
    def _revalidate(requester: Any, extract: PaymentExtract) -> None:
        extract.flags = PaymentExtractService._validate(requester, extract)
        extract.save(update_fields=["flags", "updated_at"])

    @staticmethod
    def _validate(requester: Any, extract: PaymentExtract) -> list:
        """Every rule, against the bundle as it stands."""
        return payment_extracts.validate(
            extract.cells or [],
            extract.header or {},
            previous=extract.flags or [],
            attendees=PaymentExtractService._attendance_names(requester, extract),
            pages=PaymentExtractService._page_summaries(extract),
        )

    @staticmethod
    def _page_summaries(extract: PaymentExtract) -> list:
        return [{"page_number": page.page_number, "state": page.state} for page in extract.pages.all()]

    @staticmethod
    def _ordered(rows: list) -> list:
        """The bundle front to back — page order, then the model's order within a page.

        `index` is the **bundle's** display position, so it matches what a reviewer
        counts down the screen and what a flag's message refers to.
        """
        ordered = sorted(rows, key=lambda row: (int(row.get("page_number") or 1), int(row.get("page_row_index") or 0)))
        return [{**row, "index": position} for position, row in enumerate(ordered)]

    # -- collect ------------------------------------------------------------- #
    @staticmethod
    @transaction.atomic
    def _collect(requester: Any, extract: PaymentExtract) -> None:
        """Land every finished page job onto the extract row (phase 41).

        The gateway cannot push — it holds no reference to anything above it — so the
        caller collects, on every read. Per page rather than per bundle, which is what
        makes a partly-read bundle useful: fifteen pages that landed are reviewable
        while page 9 is retried.

        A page's rows **replace only that page's rows**, so the reviewer's visits and
        corrections on the other pages stay exactly where they were.
        """
        from ai_gateway.services import AIGatewayService

        # `ready_for_review` is included since phase 41: a bundle under review can have
        # a late page still being read, and its rows have to land like any other.
        if extract.state not in (PaymentExtractState.UPLOADED, PaymentExtractState.EXTRACTING, PaymentExtractState.READY_FOR_REVIEW):
            return
        pending = [page for page in extract.pages.all() if page.state == PaymentExtractPageState.EXTRACTING and page.job_id]
        if pending:
            found = AIGatewayService.jobs(requester, permission=Permission.MANAGE_PAYMENTS, job_ids=[page.job_id for page in pending])
            if not found["success"]:
                return
            jobs = {str(job["id"]): job for job in (found["data"]["jobs"] or [])}
            locked = PaymentExtract.objects.select_for_update().filter(id=extract.id).first()
            if not locked:
                return
            landed = False
            for page in pending:
                job = jobs.get(str(page.job_id))
                if not job or job.get("status") not in (DraftStatus.DONE, DraftStatus.FAILED):
                    continue
                PaymentExtractService._land_page(locked, page, job)
                landed = True
            if landed:
                PaymentExtractService._settle(requester, locked)
            extract.refresh_from_db()
            return
        # No page is out. Settle anyway: a bundle whose last page failed to queue has to
        # stop reading as "extracting", or it waits for a job that will never land.
        if extract.pages.exists() and not extract.pages.filter(state__in=(PaymentExtractPageState.UPLOADED, PaymentExtractPageState.EXTRACTING)).exists():
            PaymentExtractService._settle(requester, extract)
            extract.refresh_from_db()

    @staticmethod
    def _land_page(extract: PaymentExtract, page: PaymentExtractPage, job: dict) -> None:
        """One finished page job → that page's rows on the bundle."""
        page.preprocessing = job.get("preprocessing") or {}
        page.model_tag = job.get("model_tag") or page.model_tag
        page.prompt_version = job.get("prompt_version") or page.prompt_version
        if job.get("status") == DraftStatus.FAILED:
            page.state = PaymentExtractPageState.FAILED
            page.error = str(job.get("error") or "The model could not read this image.")[:500]
            page.save(update_fields=["state", "error", "preprocessing", "model_tag", "prompt_version", "updated_at"])
            return

        result = job.get("result") or {}
        fresh = [PaymentExtractService._row_from_extraction(row, page, position) for position, row in enumerate(result.get("rows") or [])]
        kept = [row for row in (extract.cells or []) if str(row.get("page") or "") != str(page.id)]
        extract.cells = PaymentExtractService._ordered([*kept, *fresh])
        extract.header = PaymentExtractService._merge_header(extract.header or {}, result.get("header") or {}, page.page_number)
        page.state = PaymentExtractPageState.EXTRACTED
        page.error = ""
        page.save(update_fields=["state", "error", "preprocessing", "model_tag", "prompt_version", "updated_at"])
        extract.save(update_fields=["cells", "header", "updated_at"])

    @staticmethod
    def _merge_header(current: dict, incoming: dict, page_number: int) -> dict:
        """The bundle's stated totals, gathered across its pages.

        Later pages win: a continuation set that prints a total prints it on the last
        page, and the earlier pages either repeat the header blank or carry a running
        figure — neither of which is the bundle's total. A page that states nothing
        overwrites nothing, which on the Dambam form (no totals on any page) correctly
        leaves the header empty rather than inventing a figure to check against.
        """
        merged = dict(current)
        for key, cell in (incoming or {}).items():
            value = (cell or {}).get("value")
            if value in (None, ""):
                continue
            held = merged.get(key) or {}
            if int(held.get("page_number") or 0) > page_number:
                continue
            merged[key] = {**cell, "page_number": page_number}
        return merged

    @staticmethod
    def _settle(requester: Any, extract: PaymentExtract) -> None:
        """The bundle's state, derived from its pages' states.

        Reviewable when nothing is still out and at least one page was read; failed when
        every page failed, with the first reason on it — anything else leaves a reviewer
        looking at an empty grid with no explanation and no button.
        """
        pages = list(extract.pages.all())
        if not pages:
            return
        if any(page.state in (PaymentExtractPageState.UPLOADED, PaymentExtractPageState.EXTRACTING) for page in pages):
            return
        read = [page for page in pages if page.state == PaymentExtractPageState.EXTRACTED]
        if not read:
            failed = next((page for page in pages if page.error), None)
            PaymentExtract.objects.filter(id=extract.id).update(
                state=PaymentExtractState.FAILED,
                error=(failed.error if failed else "The model could not read this bundle.")[:500],
            )
            return
        PaymentExtract.objects.filter(id=extract.id).update(
            state=PaymentExtractState.READY_FOR_REVIEW,
            cells=extract.cells or [],
            header=extract.header or {},
            flags=PaymentExtractService._validate(requester, extract),
            preprocessing=read[0].preprocessing or {},
            model_tag=read[0].model_tag or extract.model_tag,
            prompt_version=read[0].prompt_version or extract.prompt_version,
            error="",
        )

    @staticmethod
    def _row_from_extraction(row: dict, page: PaymentExtractPage = None, position: int = 0) -> dict:
        """One transcribed row → one review row.

        `extracted` freezes the model's value beside the live one, so every later edit
        overwrites `value` and leaves `extracted` alone — which is what makes the
        commit diff a measurement rather than a guess.

        The page it came off is stamped on it: that is what puts the right photograph in
        front of a reviewer checking the account number on row 137, and what lets the
        sequence validators tell a gap inside a page from a page that went missing.
        """
        cells = {}
        for column in PAYMENT_EXTRACT_COLUMNS:
            key = column["key"]
            cell = (row.get("cells") or {}).get(key) or {}
            cells[key] = {"value": cell.get("value"), "confidence": cell.get("confidence", 0.0), "extracted": cell.get("value"), "edited": False}
        return {
            "row_id": str(uuid7()),
            "index": int(row.get("index") or 0),
            "page": str(page.id) if page else None,
            "page_number": page.page_number if page else 1,
            # The model's own order within the page; `index` is recomputed as the
            # bundle-wide position once every page has landed.
            "page_row_index": int(row.get("index") if row.get("index") is not None else position),
            "cells": cells,
            "visited_at": None,
        }

    @staticmethod
    def _attendance_names(requester: Any, extract: PaymentExtract) -> Optional[list]:
        """The attendance for this extract's activity, or None when there is none yet.

        None and an empty list mean different things to the validator: None suppresses
        the subset flags (there is nothing to compare against), while an empty list
        would flag every row. A sheet photographed before its attendance synced must
        not read as "nobody here attended".
        """
        from monitoring.services import AttendanceService

        found = AttendanceService.sessions_for_activity(
            requester,
            extract.community_id,
            extract.activity_source,
            activity_row_id=str(extract.activity_row_id) if extract.activity_row_id else None,
            activity_title=extract.activity_title,
            start=extract.activity_start,
            end=extract.activity_end,
        )
        sessions = found.get("data") or []
        if not sessions:
            return None
        return [attendee for session in sessions for attendee in (session.get("attendees") or [])]

    # -- review -------------------------------------------------------------- #
    @staticmethod
    @transaction.atomic
    def save_review(requester: Any, extract_id: Any, data: dict, ip=None) -> dict:
        """Apply the reviewer's corrections and visits.

        Rows arrive as the full list in display order: a row the model invented is
        left out, a row it missed arrives without a `row_id`. Blunt on purpose — a
        photographed sheet is reviewed as a whole page, and the row-count validator
        exists precisely because rows go missing.

        **Editing a cell counts as visiting it.** A reviewer who retypes an account
        number has looked at it, and asking them to tick it as well would teach them
        to tick without looking — which is the only failure this screen cannot survive.
        """
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        extract = PaymentExtract.objects.select_for_update().filter(id=extract_id).first()
        if not extract or _payment_extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Payment sheet transcription not found.", "error_code": "NOT_FOUND"}
        if extract.state not in (PaymentExtractState.UPLOADED, PaymentExtractState.READY_FOR_REVIEW):
            return {"success": False, "message": f"A sheet that is {extract.get_state_display().lower()} can no longer be edited.", "error_code": "INVALID_TRANSITION"}

        now = _payment_now()
        existing = {row["row_id"]: row for row in (extract.cells or [])}
        edited_cells: set = set()
        # Which page a hand-typed row belongs to. A row that named no page lands on the
        # bundle's first page, which is the only page a single-page sheet has.
        pages = {str(page.id): page.page_number for page in extract.pages.all()}
        default_page = next(iter(sorted(pages.items(), key=lambda item: item[1])), (None, 1))
        if "rows" in data:
            # Present means "these are the rows now" — a row the model invented is
            # left out, a row it missed arrives without a `row_id`.
            rows = []
            for index, incoming in enumerate(data.get("rows") or []):
                base = existing.get(str(incoming.get("row_id") or ""))
                rows.append(PaymentExtractService._apply_row(base, incoming, index, now, edited_cells, pages, default_page))
            # The posted order *is* the display order, so the position within each page
            # is recounted from it rather than re-sorted into it — a reviewer who
            # deleted a row the model invented on page 3 must not watch the rows below
            # it reshuffle.
            seen_per_page: dict = {}
            for row in rows:
                key = row.get("page")
                row["page_row_index"] = seen_per_page.get(key, 0)
                seen_per_page[key] = row["page_row_index"] + 1
        else:
            # Absent means "I am not talking about the rows". Treating that as an
            # empty list would let a client correcting the sheet's stated total wipe
            # the grid — and on this sheet the grid is who gets paid.
            rows = list(extract.cells or [])

        visited_rows = {str(row_id) for row_id in (data.get("visited_rows") or [])}
        for row in rows:
            if row["row_id"] in visited_rows and not row.get("visited_at"):
                row["visited_at"] = now

        header = dict(extract.header or {})
        for field in PAYMENT_EXTRACT_HEADER_FIELDS:
            key = field["key"]
            if key in data:
                value = data.get(key)
                header[key] = {"value": int(value) if str(value or "").strip().lstrip("-").isdigit() else None, "confidence": (header.get(key) or {}).get("confidence", 0.0)}

        flags = payment_extracts.validate(
            rows,
            header,
            previous=extract.flags or [],
            attendees=PaymentExtractService._attendance_names(requester, extract),
            pages=PaymentExtractService._page_summaries(extract),
        )
        visited_flags = {str(flag_id) for flag_id in (data.get("visited_flags") or [])}
        for flag in flags:
            if flag["id"] in visited_flags and not flag.get("visited_at"):
                flag["visited_at"] = now

        extract.cells = rows
        extract.header = header
        extract.flags = flags
        fields = ["cells", "header", "flags", "updated_at"]
        if extract.state == PaymentExtractState.UPLOADED:
            # The hand-typed route (Tier B off, or a model that could not read it).
            # Reaching the same lock from either direction is the point.
            extract.state = PaymentExtractState.READY_FOR_REVIEW
            fields.append("state")
        extract.save(update_fields=fields)
        if edited_cells:
            AuditService.record(
                actor=requester,
                verb=AuditVerb.UPDATE,
                entity_type=_PAYMENT_EXTRACT_ENTITY,
                entity_id=extract.id,
                # Which cells changed, never their values: an audit log that quotes an
                # account number has copied the PII it exists to protect.
                metadata={"cells_edited": len(edited_cells), "rows": len(rows), "columns": sorted({column for _row, column in edited_cells})},
                ip=ip,
            )
        return {"success": True, "message": "Review saved.", "data": PaymentExtractService._serialize(extract, detail=True, requester=requester, unmasked=True)}

    @staticmethod
    def _apply_row(base, incoming: dict, index: int, now: str, edited_cells: set, pages: dict = None, default_page=(None, 1)) -> dict:
        values = incoming.get("values") or {}
        pages = pages or {}
        # An existing row keeps its page; a new one takes the page it was typed into.
        page = str((base or {}).get("page") or incoming.get("page") or default_page[0] or "") or None
        row = {
            "row_id": (base or {}).get("row_id") or str(uuid7()),
            "index": index,
            "page": page,
            "page_number": pages.get(page, (base or {}).get("page_number") or default_page[1]),
            # Recounted from the posted order by the caller, once every row is built.
            "page_row_index": (base or {}).get("page_row_index", index),
            "cells": {},
            "visited_at": (base or {}).get("visited_at"),
        }
        for column in PAYMENT_EXTRACT_COLUMNS:
            key, kind = column["key"], column["type"]
            cell = dict(((base or {}).get("cells") or {}).get(key) or {"value": None, "confidence": 0.0, "extracted": None, "edited": base is None})
            if key in values:
                new_value = PaymentExtractService._coerce(values[key], kind)
                if not PaymentExtractService._same(new_value, cell.get("value"), kind):
                    cell["value"] = new_value
                    cell["edited"] = True
                    edited_cells.add((row["row_id"], key))
                    row["visited_at"] = row.get("visited_at") or now
            row["cells"][key] = cell
        return row

    @staticmethod
    def _coerce(value, kind: str):
        if kind == "boolean":
            return bool(value)
        if kind == "number":
            text = str(value or "").strip().replace(",", "")
            return int(text) if text.lstrip("-").isdigit() else None
        return str(value or "").strip()

    @staticmethod
    def _same(new_value, current, kind: str) -> bool:
        """Whether a posted cell actually changed anything.

        Round-tripping the whole grid is the normal case — the review screen posts
        every row on every save — so "changed" has to mean changed *on the page*, not
        changed in representation. An untouched empty cell arrives as `""` where the
        model left `null`, and counting that as an edit would auto-visit every row on
        the first save and quietly unlock the commit (the trap phase 23 fell into).
        """
        if kind == "boolean":
            return bool(new_value) == bool(current)
        if kind == "number":
            return new_value == current
        return str(new_value or "").strip() == str(current or "").strip()

    # -- commit -------------------------------------------------------------- #
    @staticmethod
    @transaction.atomic
    def commit(requester: Any, extract_id: Any, ip=None) -> dict:
        """Turn a reviewed transcription into a real payment sheet.

        Two gates, in this order:

          1. **the review gate** — every row and every flag visited, and no missing
             required cell. A nameless row with an amount is not a payment;
          2. **the attendance gate** — the payees must be on the attendance for this
             activity, which is the control the field leg established (W-REP-013). A
             paper route must not be a way around it, so the same matcher runs and a
             sheet whose attendance has not arrived is **held** exactly as a filed one
             is, rather than committed unchecked.
        """
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        extract = PaymentExtract.objects.select_for_update().filter(id=extract_id).first()
        if not extract or _payment_extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Payment sheet transcription not found.", "error_code": "NOT_FOUND"}
        if extract.state != PaymentExtractState.READY_FOR_REVIEW:
            return {"success": False, "message": f"A sheet that is {extract.get_state_display().lower()} cannot be committed.", "error_code": "INVALID_TRANSITION"}

        rows = extract.cells or []
        if not rows:
            return {"success": False, "message": "This transcription has no rows to commit.", "error_code": "VALIDATION_ERROR"}

        gate = PaymentExtractService._review_gate(rows, extract.flags or [])
        if gate:
            return gate

        payees = [PaymentExtractService._payee(row) for row in rows]
        sheet = PaymentSheet.objects.create(
            attendance_session_id=None,
            project_id=extract.project_id,
            community_id=extract.community_id,
            activity_title=extract.activity_title,
            activity_location=extract.activity_location,
            activity_start=extract.activity_start,
            activity_end=extract.activity_end,
            activity_source=extract.activity_source,
            activity_row_id=extract.activity_row_id,
            # `paper` rather than `field`: it arrived from the field, but through the
            # photograph route rather than a typed record, and there is no submission
            # to mirror a verdict onto.
            source=PaymentSheetSource.PAPER,
            status=PaymentSheetStatus.AWAITING_ATTENDANCE,
            validation={"outcome": "awaiting", "checked_at": _payment_now(), "payee_count": len(payees)},
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        PaymentRow.objects.bulk_create(
            [
                PaymentRow(
                    sheet=sheet,
                    position=index,
                    full_name=payee["full_name"],
                    sex=payee.get("sex", ""),
                    designation=payee["designation"],
                    phone=payee["phone"],
                    account_name=payee["account_name"],
                    account_number=payee["account_number"],
                    bank_name=payee["bank_name"],
                    amount=payee["amount"],
                    signature_present=payee["signature_present"],
                    created_by=requester if getattr(requester, "pk", None) else None,
                )
                for index, payee in enumerate(payees)
            ]
        )

        # Now the attendance gate, through the same seam a filed sheet goes through:
        # matched → draft, unmatched → rejected with the rows named, absent → held.
        sessions = PaymentExtractService._open_sessions(requester, extract, sheet)
        for session in sessions:
            outcome = PaymentService._validate_against_session(sheet, session["id"], requester, ip=ip)
            if outcome["success"]:
                break

        diff = PaymentExtractService._commit_diff(rows)
        extract.state = PaymentExtractState.COMMITTED
        extract.committed_sheet = sheet
        extract.commit_diff = diff
        extract.reviewed_by = {
            "user": str(requester.pk) if getattr(requester, "pk", None) else None,
            "user_name": _actor_name(requester),
            "at": _payment_now(),
        }
        extract.save(update_fields=["state", "committed_sheet", "commit_diff", "reviewed_by", "updated_at"])
        sheet.refresh_from_db()
        AuditService.record(
            actor=requester,
            verb=AuditVerb.REVIEW,
            entity_type=_PAYMENT_EXTRACT_ENTITY,
            entity_id=extract.id,
            # The full provenance chain P-ADR-007 asks for — the image, the model, the
            # instructions, the reviewer, and which cells the human changed. Never a value.
            metadata={
                "committed_sheet": str(sheet.id),
                "source_images": [{"page_number": page.page_number, "image": str(page.source_image_id), "job": str(page.job_id) if page.job_id else None} for page in extract.pages.all()],
                "model_tag": extract.model_tag,
                "prompt_version": extract.prompt_version,
                "job": str(extract.job_id) if extract.job_id else None,
                "reviewed_by": extract.reviewed_by,
                "rows_committed": diff["rows_committed"],
                "cells_edited": diff["cells_edited"],
                "sheet_status": sheet.status,
            },
            ip=ip,
        )
        return {
            "success": True,
            "message": "Payment sheet committed.",
            "http_status": 201,
            "data": {"extract": PaymentExtractService._serialize(extract, detail=True, unmasked=True), "sheet": PaymentService._serialize(sheet, unmasked=True, detail=True)},
        }

    @staticmethod
    def _open_sessions(requester: Any, extract: PaymentExtract, sheet: PaymentSheet) -> list:
        """The activity's committed sessions that no other sheet has already paid."""
        from monitoring.services import AttendanceService

        found = AttendanceService.sessions_for_activity(
            requester,
            extract.community_id,
            extract.activity_source,
            activity_row_id=str(extract.activity_row_id) if extract.activity_row_id else None,
            activity_title=extract.activity_title,
            start=extract.activity_start,
            end=extract.activity_end,
        )
        sessions = found.get("data") or []
        taken = {
            str(x)
            for x in PaymentSheet.objects.filter(attendance_session_id__in=[s["id"] for s in sessions]).exclude(id=sheet.id).values_list("attendance_session_id", flat=True)
        }
        return [s for s in sessions if s["id"] not in taken]

    @staticmethod
    def _review_gate(rows: list, flags: list) -> Optional[dict]:
        """The commit lock (P-ADR-007), per **row** and not only per flag.

        The lock is per row because the failure this feature actually has is a
        *confident* misread — phase 23's "Ibrahin" at 0.88 carried no flag at all, and
        on this sheet the equivalent is a transposed account digit. A flag-only lock
        would wave through exactly the error the review exists to catch.

        A missing required cell is refused outright rather than merely flagged: that is
        a deterministic data rule, not a judgement about the reading, and no amount of
        reviewing turns a blank amount into a payment.
        """
        unvisited_rows = [row for row in rows if not row.get("visited_at")]
        unvisited_flags = [flag for flag in flags if not flag.get("visited_at")]
        missing = [flag for flag in flags if flag.get("code") == PaymentExtractFlagCode.MISSING_REQUIRED]
        if missing:
            return {
                "success": False,
                "message": f"{len(missing)} cell(s) that a payment cannot do without are empty. Type what the page says, or remove the row, before committing.",
                "error_code": "VALIDATION_ERROR",
                "data": {"blocking_flags": [flag["id"] for flag in missing]},
            }
        if unvisited_rows or unvisited_flags:
            parts = []
            if unvisited_rows:
                parts.append(f"{len(unvisited_rows)} row(s) not yet reviewed")
            if unvisited_flags:
                parts.append(f"{len(unvisited_flags)} flagged cell(s) not yet visited")
            return {
                "success": False,
                "message": "Every row and every flagged cell must be checked against the photograph before this sheet can be committed — " + ", ".join(parts) + ".",
                "error_code": "REVIEW_INCOMPLETE",
                "data": {
                    "unvisited_rows": [row["row_id"] for row in unvisited_rows],
                    "unvisited_flags": [flag["id"] for flag in unvisited_flags],
                },
            }
        return None

    @staticmethod
    def _payee(row: dict) -> dict:
        """One review row → the payee dict `PaymentRow` is built from."""
        cells = row.get("cells") or {}

        def value(key):
            return (cells.get(key) or {}).get("value")

        return {
            "full_name": str(value("full_name") or "").strip(),
            # Normalized here, at commit, and never in the transcription: the stored
            # cell keeps whatever the page said ("M", "Female", "f") so the reviewer
            # compares like with like against the photograph, while the row gets the
            # option code every other path writes. `s_no` is dropped — it belongs to
            # the page, not the payee.
            "sex": _normalized_payee_sex(value("sex")),
            "designation": str(value("designation") or "").strip(),
            "phone": str(value("phone") or "").strip(),
            "account_name": str(value("account_name") or "").strip(),
            "account_number": str(value("account_number") or "").strip(),
            "bank_name": str(value("bank_name") or "").strip(),
            "amount": payment_extracts.amount_of(row) or 0,
            "signature_present": bool(value("signature_present")),
        }

    @staticmethod
    def _commit_diff(rows: list) -> dict:
        """What the reviewer changed, cell by cell.

        Kept as data on the extract rather than only in the audit metadata, because
        this is the feature's own accuracy measurement — over a few hundred sheets,
        `changes` answers "is assisted transcription of *money* actually safe here"
        (SAD §13.1). Column names and positions, never values.
        """
        changes = []
        for row in rows:
            for column, cell in (row.get("cells") or {}).items():
                if cell.get("edited") and cell.get("extracted") != cell.get("value"):
                    changes.append({"row": row.get("index"), "column": column})
        return {"rows_committed": len(rows), "cells_edited": len(changes), "changes": changes}

    # -- reject -------------------------------------------------------------- #
    @staticmethod
    @transaction.atomic
    def reject(requester: Any, extract_id: Any, reason: str = "", ip=None) -> dict:
        """Refuse a photograph nobody can read, with a reason.

        No sheet is produced. The extract stays on the community's list carrying its
        reason, which is where the person who photographed it finds out — there is no
        notifications subsystem in v1, and when there is, this is the event it delivers.
        """
        auth = authorize(requester, Permission.MANAGE_PAYMENTS)
        if not auth["success"]:
            return auth
        extract = PaymentExtract.objects.select_for_update().filter(id=extract_id).first()
        if not extract or _payment_extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Payment sheet transcription not found.", "error_code": "NOT_FOUND"}
        if extract.state == PaymentExtractState.COMMITTED:
            return {"success": False, "message": "That sheet has already been committed.", "error_code": "INVALID_TRANSITION"}
        extract.state = PaymentExtractState.REJECTED
        extract.rejection_reason = (reason or "").strip()[:500]
        extract.save(update_fields=["state", "rejection_reason", "updated_at"])
        AuditService.record(
            actor=requester,
            verb=AuditVerb.REVIEW,
            entity_type=_PAYMENT_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={"state": extract.state, "reason": extract.rejection_reason},
            ip=ip,
        )
        return {"success": True, "message": "Sheet rejected.", "data": PaymentExtractService._serialize(extract, detail=True, unmasked=True)}


# --------------------------------------------------------------------------- #
# Phase 49 — an activity's own photographs (contract §7.18)
# --------------------------------------------------------------------------- #
_ACTIVITY_PHOTO_ENTITY = "reporting.ActivityPhoto"
ACTIVITY_PHOTO_LIMIT = 20


def _photo_payload(photos: list, urls: dict) -> list:
    out = []
    for photo in photos:
        found = urls.get(str(photo.media_id))
        if not found:
            continue
        out.append(
            {
                "id": str(photo.id),
                "media_id": str(photo.media_id),
                "caption": photo.caption,
                "position": photo.position,
                "taken_at": photo.taken_at.isoformat() if photo.taken_at else None,
                "activity_title": photo.activity_title,
                "report_id": None,
                "url": found.get("url", ""),
                "thumbnail_url": found.get("thumbnail_url") or found.get("url", ""),
                "created_at": photo.created_at.isoformat() if photo.created_at else None,
            }
        )
    return out


class ActivityPhotoService:
    """Pictures of the activity itself, handed in beside an Activity Report (phase 49).

    The device's half mirrors `PaymentExtractService.park`: `IsAuthenticated` plus the
    community in the caller's scope, because the person holding the camera is the field
    officer, and the anchor is validated by the same `resolve_activity_anchor` every
    other piece of activity evidence goes through. Nothing here is reviewed on its own —
    a picture is approved along with the report that prints it, and only an approved
    report can be exported (§7.5).
    """

    @staticmethod
    @transaction.atomic
    def attach(requester: Any, data: dict, ip=None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}

        from monitoring.services import resolve_activity_anchor
        from projects.services import CommunityService
        from workflow.services import WorkflowService

        community_id = str(data.get("community") or "")
        if not CommunityService.in_scope(requester, community_id):
            return {"success": False, "message": "That community is outside your assigned area.", "error_code": "FORBIDDEN"}
        anchor, anchor_error = resolve_activity_anchor(requester, data.get("project"), community_id, data.get("activity_source"), data.get("activity_row_id"))
        if anchor_error:
            return anchor_error

        raw = data.get("media_ids") or ([data["media_id"]] if data.get("media_id") else [])
        if not raw:
            return {"success": False, "message": "At least one photograph is required.", "error_code": "VALIDATION_ERROR", "data": {"path": "media_ids"}}
        if len(raw) > ACTIVITY_PHOTO_LIMIT:
            return {"success": False, "message": f"An activity report carries at most {ACTIVITY_PHOTO_LIMIT} pictures.", "error_code": "VALIDATION_ERROR", "data": {"path": "media_ids"}}
        captions = list(data.get("captions") or [])
        for position, candidate in enumerate(raw, start=1):
            found = MediaService.describe(candidate)
            if not found["success"]:
                return {"success": False, "message": f"Upload the photograph first — picture {position} was not found.", "error_code": "VALIDATION_ERROR"}
            if not str(found["data"].get("mime") or "").startswith("image/"):
                return {"success": False, "message": f"Picture {position} is not an image (JPEG, PNG or WebP).", "error_code": "VALIDATION_ERROR"}

        client_uuid = data.get("report_client_uuid")
        # The push is drained before the photographs, so the record normally exists. A
        # photograph that outruns its record keeps its client_uuid and is linked when the
        # report is read (`for_report` falls back to it).
        submission_id = WorkflowService.submission_for_client(requester, client_uuid) if client_uuid else None
        base = data.get("position_offset") or 0
        created = 0
        for index, media_id in enumerate(raw):
            filters = {"media_id": media_id, "submission_id": submission_id} if submission_id else {"media_id": media_id, "report_client_uuid": client_uuid, "created_by": requester}
            if client_uuid and ActivityPhoto.objects.filter(**filters).exists():
                continue  # a retried upload — idempotent
            ActivityPhoto.objects.create(
                project_id=data.get("project"),
                community_id=community_id,
                media_id=media_id,
                submission_id=submission_id,
                report_client_uuid=client_uuid,
                activity_title=(data.get("activity_title") or "")[:255],
                activity_source=anchor["activity_source"],
                activity_row_id=anchor["activity_row_id"],
                caption=str(captions[index] if index < len(captions) and captions[index] else "")[:500],
                position=base + index,
                taken_at=data.get("taken_at") or None,
                created_by=requester,
            )
            created += 1
        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type=_ACTIVITY_PHOTO_ENTITY,
            entity_id=submission_id or "",
            metadata={"media_ids": [str(m) for m in raw], "created": created, "activity_source": anchor["activity_source"]},
            ip=ip,
        )
        message = "Picture received." if len(raw) == 1 else f"All {len(raw)} pictures received."
        return {"success": True, "message": message, "http_status": 201, "data": {"created": created, "submission_id": submission_id}}

    @staticmethod
    def _for_report_qs(report: ReportInstance):
        from workflow.services import WorkflowService

        if not report.submission_id:
            return ActivityPhoto.objects.none()
        # Pictures that reached the server before their record carry only the
        # client_uuid; link them now, so every later read is a straight lookup.
        if report.submitted_by_id:
            for photo in ActivityPhoto.objects.filter(submission_id__isnull=True, report_client_uuid__isnull=False, created_by_id=report.submitted_by_id):
                found = WorkflowService.submission_for_client(report.submitted_by, photo.report_client_uuid)
                if found:
                    photo.submission_id = found
                    photo.save(update_fields=["submission_id", "updated_at"])
        lineage = WorkflowService.submission_lineage(report.submission_id)
        # A corrected report re-sends its pictures under its own record — print one set:
        # the newest version that has any.
        for submission_id in lineage:
            qs = ActivityPhoto.objects.filter(submission_id=submission_id)
            if qs.exists():
                return qs
        return ActivityPhoto.objects.none()

    @staticmethod
    def for_report_urls(report: ReportInstance) -> list:
        """The report's pictures, signed for display (the Studio's read-only card)."""
        photos = list(ActivityPhotoService._for_report_qs(report))
        urls = MediaService.resolve_display_urls([p.media_id for p in photos])
        out = _photo_payload(photos, urls)
        for item in out:
            item["report_id"] = str(report.id)
        return out

    @staticmethod
    def for_report_images(report: ReportInstance) -> list:
        """The report's pictures as bytes for the Word and PDF renderers — embedded, for
        the reason `_attach_sheet_images` gives: a printed report must not depend on an
        expiring URL. A vanished object costs its own picture, never the export."""
        photos = list(ActivityPhotoService._for_report_qs(report))
        if not photos:
            return []
        meta = MediaService.describe_many([p.media_id for p in photos])
        out = []
        for photo in photos:
            blob = MediaService.read_bytes(photo.media_id)
            if not blob:
                continue
            mime = (meta.get(str(photo.media_id)) or {}).get("mime") or "image/jpeg"
            out.append(
                {
                    "caption": photo.caption,
                    "image_bytes": blob,
                    "data_uri": f"data:{mime};base64," + base64.b64encode(blob).decode("ascii"),
                }
            )
        return out

    @staticmethod
    def for_activity(requester: Any, community_id: Any, activity_source: str, activity_row_ids: list) -> list:
        """Every picture of one planned activity, across every report filed against it,
        newest first. The caller has already scope-checked the community."""
        ids = [str(r) for r in (activity_row_ids or []) if r]
        if not ids:
            return []
        photos = list(ActivityPhoto.objects.filter(community_id=community_id, activity_source=activity_source, activity_row_id__in=ids).order_by("-created_at", "position"))
        urls = MediaService.resolve_display_urls([p.media_id for p in photos])
        out = _photo_payload(photos, urls)
        reports = dict(ReportInstance.objects.filter(submission_id__in=[p.submission_id for p in photos if p.submission_id]).values_list("submission_id", "id"))
        by_media = {str(p.media_id): p for p in photos}
        for item in out:
            photo = by_media.get(item["media_id"])
            report = reports.get(photo.submission_id) if photo and photo.submission_id else None
            item["report_id"] = str(report) if report else None
        return out


# --------------------------------------------------------------------------- #
# Phase 50 — an activity's gallery and its MOVs, opened from a plan row
# --------------------------------------------------------------------------- #
class ActivityEvidenceService:
    """What one planned activity has to show for itself, for the row menus on the plan
    and tracker grids (phase 50).

    Reporting composes it because it is the highest of the modules involved: the
    pictures are its own (`ActivityPhoto`), the attendance sheets are `monitoring`'s,
    the payment sheets are its own again, and every image is signed through
    `media_svc`. Either row id works — the plan's or the tracker's — via
    `MonitoringFactsService.tracker_row_ids_for`.

    Scope is checked here, at the service layer (W-SYS-002): the community must be in
    the caller's area. Payment sheets carry bank details, so they appear only for
    `manage_payments` / `manage_reports` holders (W-REP-006); for anybody else the
    section is absent, not empty, and the response says so.
    """

    @staticmethod
    def _resolve(requester: Any, community_id: Any, activity_source: str, row_id: Any) -> tuple:
        from monitoring.services import MonitoringFactsService
        from projects.services import CommunityService

        if not _authenticated(requester):
            return None, {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not CommunityService.in_scope(requester, community_id):
            return None, {"success": False, "message": "That community is outside your assigned area.", "error_code": "FORBIDDEN"}
        if activity_source not in (ActivitySource.ACTION_PLAN, ActivitySource.TRANSITION_ROADMAP):
            return None, {"success": False, "message": "Only a planned activity has a gallery.", "error_code": "VALIDATION_ERROR"}
        ids = MonitoringFactsService.tracker_row_ids_for(requester, community_id, activity_source, row_id)
        return ids, None

    @staticmethod
    def gallery(requester: Any, community_id: Any, activity_source: str, row_id: Any) -> dict:
        ids, error = ActivityEvidenceService._resolve(requester, community_id, activity_source, row_id)
        if error:
            return error
        photos = ActivityPhotoService.for_activity(requester, community_id, activity_source, ids)
        return {"success": True, "message": "Activity pictures.", "data": {"tracker_row_ids": ids, "photos": photos}}

    @staticmethod
    def movs(requester: Any, community_id: Any, activity_source: str, row_id: Any, ip=None) -> dict:
        from monitoring.services import AttendanceExtractService

        ids, error = ActivityEvidenceService._resolve(requester, community_id, activity_source, row_id)
        if error:
            return error
        attendance = AttendanceExtractService.for_activity(requester, community_id, activity_source, ids)
        if not attendance["success"]:
            return attendance
        attendance_items = attendance["data"]

        can_see_payments = _authorize_any(requester, Permission.MANAGE_PAYMENTS, Permission.MANAGE_REPORTS)["success"]
        payment_items = None
        if can_see_payments:
            payment_items = []
            extracts = list(
                PaymentExtract.objects.filter(community_id=community_id, activity_source=activity_source, activity_row_id__in=ids or [None])
                .exclude(state=PaymentExtractState.REJECTED)
                .order_by("-created_at")
            )
            pages: dict = {}
            for page in PaymentExtractPage.objects.filter(extract_id__in=[e.id for e in extracts]).order_by("page_number").values("extract_id", "page_number", "source_image_id"):
                pages.setdefault(str(page["extract_id"]), []).append({"page_number": page["page_number"], "media_id": str(page["source_image_id"])})
            for e in extracts:
                payment_items.append(
                    {
                        "kind": "payment_extract",
                        "id": str(e.id),
                        "extract_id": str(e.id),
                        "sheet_id": str(e.committed_sheet_id) if e.committed_sheet_id else None,
                        "activity_title": e.activity_title,
                        "date": e.activity_start.isoformat() if e.activity_start else None,
                        "state": e.state,
                        "state_label": e.get_state_display(),
                        "processed": e.state in (PaymentExtractState.READY_FOR_REVIEW, PaymentExtractState.COMMITTED) or bool(e.cells),
                        "pages": pages.get(str(e.id), []),
                    }
                )
            claimed = {e.committed_sheet_id for e in extracts if e.committed_sheet_id}
            for sheet in PaymentSheet.objects.filter(community_id=community_id, activity_source=activity_source, activity_row_id__in=ids or [None]).exclude(id__in=claimed).order_by("-created_at"):
                payment_items.append(
                    {
                        "kind": "payment_sheet",
                        "id": str(sheet.id),
                        "extract_id": None,
                        "sheet_id": str(sheet.id),
                        "activity_title": sheet.activity_title,
                        "date": sheet.activity_start.isoformat() if sheet.activity_start else None,
                        "state": sheet.status,
                        "state_label": sheet.get_status_display(),
                        "processed": True,
                        "pages": [],
                    }
                )
            AuditService.record(
                actor=requester,
                verb=AuditVerb.VIEW,
                entity_type=_PAYMENT_EXTRACT_ENTITY,
                entity_id="",
                metadata={"view": "activity_movs", "count": len(payment_items), "activity_source": activity_source},
                ip=ip,
            )

        _sign_pages(attendance_items + (payment_items or []))
        return {
            "success": True,
            "message": "Means of verification for this activity.",
            "data": {
                "tracker_row_ids": ids,
                "attendance": attendance_items,
                "payments": payment_items,
                "payments_visible": can_see_payments,
            },
        }


def _sign_pages(items: list) -> None:
    """Sign each item's pages for display, in place (the `_attach_sheet_urls` shape)."""
    urls = MediaService.resolve_display_urls([p["media_id"] for item in items for p in item.get("pages") or []])
    for item in items:
        signed = []
        for page in item.get("pages") or []:
            found = urls.get(page["media_id"])
            if found:
                signed.append({**page, "url": found.get("url", ""), "thumbnail_url": found.get("thumbnail_url") or found.get("url", "")})
        item["pages"] = signed


# --------------------------------------------------------------------------- #
# CoMM-R indicator framework (phase 58) — the snapshot the DHIS2 middleware receives
# --------------------------------------------------------------------------- #
def _indicator_org_unit(place: dict, registry: dict) -> Optional[dict]:
    """Where an indicator value is published (phase 61) — the one rule the snapshot
    and the metadata share, so a key the metadata lists is the key a value carries.

    `place` holds `state_code`, `lga_code`, `ward_code`, `settlement_code` and
    `settlement_name`; `registry` is `refdata.settlement_codes_by_name` for its ward.
    A settlement with a registry code (eHA's MLoS, or one an admin registered) is keyed
    on it — permanent. A typed settlement is keyed `<ward code>/<normalized name>`, the
    platform's own one-community-per-ward rule, until it is registered. With no
    settlement the deepest code present wins (a DIP that stops at ward or LGA).
    """
    from refdata.services import normalized_settlement_name

    ward, lga, state = place.get("ward_code") or "", place.get("lga_code") or "", place.get("state_code") or ""
    if ward and place.get("settlement_name"):
        normalized = normalized_settlement_name(place["settlement_name"])
        code = place.get("settlement_code") or registry.get((ward, normalized), "")
        return {
            "level": "settlement",
            "code": code or f"{ward}/{normalized}",
            "name": place["settlement_name"],
            "settlement_code": code,
            "ward_code": ward,
            "lga_code": lga,
            "state_code": state,
        }
    for level, code in (("ward", ward), ("lga", lga)):
        if code:
            return {"level": level, "code": code, "name": "", "settlement_code": "", "ward_code": ward, "lga_code": lga, "state_code": state}
    return None


class IndicatorService:
    """eHA's CoMM-R indicators, computed from approved records only (§7.5).

    `reporting` composes: each owning module reports approved *facts* in its own
    vocabulary (`CommunityService`, `MobilizationIndicatorService`,
    `MonitoringIndicatorService`, and the two facts this module owns); the catalogue
    in `reporting.indicators` routes them onto `CMR-IND-NN` codes. The result is keyed
    on **codes** — LGA and state geo codes, a project id — never on DHIS2 UIDs: the
    crosswalk to data elements, org units and attribute option combos is the
    middleware's mapping catalogue (I-ADR-008), and keeping it there is what lets this
    stay a one-way push (I-ADR-002).

    Periods are DHIS2 monthly identifiers (`yyyyMM`). A snapshot is *complete* for the
    periods it lists: a value absent from it is zero, which is how a rejected or
    un-finalized record leaves DHIS2 again. Full reference: `docs/dhis2-indicator-push.md`.
    """

    MAX_PERIODS = 12
    _PERIOD_RE = r"^\d{4}(0[1-9]|1[0-2])$"

    @staticmethod
    def catalogue() -> list[dict]:
        """The indicator catalogue — public reference data, no record content."""
        from .indicators import catalogue

        return catalogue()

    @staticmethod
    def recent_periods(day=None, months: int = 2) -> list[str]:
        """The `months` monthly periods ending with `day`'s month, newest first."""
        from django.utils import timezone

        day = day or timezone.localdate()
        year, month = day.year, day.month
        out = []
        for _ in range(months):
            out.append(f"{year}{month:02d}")
            year, month = (year - 1, 12) if month == 1 else (year, month - 1)
        return out

    @staticmethod
    def _bounds(period: str) -> tuple:
        import calendar
        import datetime as dt

        year, month = int(period[:4]), int(period[4:])
        return dt.date(year, month, 1), dt.date(year, month, calendar.monthrange(year, month)[1])

    @staticmethod
    def _own_facts(date_from, date_to, community_ids=None) -> list[dict]:
        """REP-05 approved activity reports and REP-03 finalized payees, per community."""
        from .enums import ReportingFact
        from .indicators import UNKNOWN_SEX

        reports = ReportInstance.objects.filter(state=ReportState.APPROVED, template=ReportTemplate.ACTIVITY, community_id__isnull=False)
        reports = reports.filter(period_start__gte=date_from, period_start__lte=date_to)
        payees = PaymentRow.objects.filter(excluded=False, sheet__status=PaymentSheetStatus.FINALIZED, sheet__community_id__isnull=False)
        payees = payees.filter(sheet__activity_start__gte=date_from, sheet__activity_start__lte=date_to)
        if community_ids is not None:
            reports = reports.filter(community_id__in=list(community_ids))
            payees = payees.filter(sheet__community_id__in=list(community_ids))

        def fact(code, community_id, day, value, category=""):
            return {"fact": code, "community_id": str(community_id), "date": day, "category": category, "value": value}

        facts = [fact(ReportingFact.ACTIVITY_REPORT, r["community_id"], r["period_start"], 1) for r in reports.values("community_id", "period_start")]
        for row in payees.values("sheet__community_id", "sheet__activity_start", "sex").annotate(n=Count("id")):
            facts.append(fact(ReportingFact.INDIVIDUAL_PAID, row["sheet__community_id"], row["sheet__activity_start"], row["n"], row["sex"] or UNKNOWN_SEX))
        return facts

    @staticmethod
    def snapshot(periods: list, community_ids=None, requester=None) -> dict:
        """Compute the snapshot for these periods. Internal: the scheduled push calls it
        as a system job over everything; `approved_snapshot` is the gated read and passes
        the caller's `community_ids` and itself (`requester`) to scope the campaign
        tables, which hang off DIP days rather than communities.

        Values are published **per settlement** (catalogue version 2, phase 61): a
        community is a settlement in a ward, and a campaign day names its settlement.
        A settlement in the registry (eHA's MLoS) is keyed on its permanent code; a
        typed one on `<ward code>/<normalized name>` until it is registered. A campaign
        day whose DIP stops above ward level is published at the level it has.
        """
        import datetime as dt

        from django.utils import timezone
        from mobilization.services import MobilizationIndicatorService
        from monitoring.services import MonitoringIndicatorService
        from projects.services import CommunityService, ProjectService
        from refdata.services import settlement_codes_by_name

        from .enums import Aggregation
        from .indicators import CATALOGUE_VERSION, routes

        periods = sorted(set(periods), reverse=True)
        bounds = {p: IndicatorService._bounds(p) for p in periods}
        date_from, date_to = min(b[0] for b in bounds.values()), max(b[1] for b in bounds.values())

        def period_of(day):
            if isinstance(day, dt.datetime):
                day = timezone.localdate(day)
            return next((p for p, (start, end) in bounds.items() if start <= day <= end), None) if day else None

        sources = {
            "projects": lambda a, b: CommunityService.approved_indicator_facts(a, b, community_ids),
            "mobilization": lambda a, b: MobilizationIndicatorService.approved_facts(a, b, community_ids),
            "monitoring": lambda a, b: MonitoringIndicatorService.approved_facts(a, b, community_ids) + MonitoringIndicatorService.approved_campaign_facts(a, b, requester),
            "reporting": lambda a, b: IndicatorService._own_facts(a, b, community_ids),
        }
        table = routes()

        def anchor_of(fact):
            """A community, or — for a campaign fact — the DIP day's place + project."""
            if fact.get("community_id"):
                return ("community", str(fact["community_id"]))
            place = fact["place"]
            return ("place", place["state_code"], place["lga_code"], place["ward_code"], place.get("settlement") or "", fact.get("project_id") or "")

        # Pass 1 — per anchor: `sum` adds, `distinct` keeps one (the largest) value.
        per_anchor: dict = {}
        for module, read in sources.items():
            for fact in read(date_from, date_to):
                targets = table.get(f"{module}.{fact['fact']}")
                period = period_of(fact["date"]) if targets else None
                if not period:
                    continue
                for indicator, category in targets:
                    key = (indicator.code, period, anchor_of(fact), category if category is not None else fact["category"])
                    if indicator.aggregation == Aggregation.DISTINCT:
                        per_anchor[key] = max(per_anchor.get(key, 0), fact["value"])
                    else:
                        per_anchor[key] = per_anchor.get(key, 0) + fact["value"]

        # Pass 2 — resolve every anchor to (org unit, project). A community deleted
        # since is unplaceable and drops out, exactly as its records did.
        anchors = {k[2] for k in per_anchor}
        geo = CommunityService.geo_codes({a[1] for a in anchors if a[0] == "community"})
        places: dict = {}
        for anchor in anchors:
            if anchor[0] == "community":
                g = geo.get(anchor[1])
                if g:
                    places[anchor] = {**g}
            else:
                _, state_code, lga_code, ward_code, settlement_name, project_id = anchor
                places[anchor] = {
                    "state_code": state_code,
                    "lga_code": lga_code,
                    "ward_code": ward_code,
                    "settlement_code": "",
                    "settlement_name": settlement_name,
                    "project_id": project_id,
                    "project_name": "",
                }
        registry = settlement_codes_by_name({p["ward_code"] for p in places.values() if p["ward_code"] and not p["settlement_code"]})
        names = ProjectService.names_by_ids({p["project_id"] for p in places.values() if not p["project_name"]})

        units, totals = {}, {}
        for (code, period, anchor, category), value in per_anchor.items():
            place = places.get(anchor)
            unit = _indicator_org_unit(place, registry) if place else None
            if unit is None:
                continue
            units[unit["code"]] = unit
            key = (period, code, unit["code"], place["project_id"], category)
            totals[key] = totals.get(key, 0) + value
            if place["project_name"]:
                names.setdefault(place["project_id"], place["project_name"])

        values = [
            {
                "indicator": code,
                "period": period,
                "org_unit": units[unit_code],
                "project": {"id": project_id, "name": names.get(project_id, "")},
                "category": category,
                "value": value,
            }
            for (period, code, unit_code, project_id, category), value in sorted(totals.items())
            if value
        ]
        return {
            "snapshot_id": str(uuid7()),
            "generated_at": timezone.now().isoformat(),
            "catalogue_version": CATALOGUE_VERSION,
            "period_type": "MONTHLY",
            "periods": periods,
            "complete": True,
            "count": len(values),
            "values": values,
        }

    @staticmethod
    def approved_snapshot(requester, period_from=None, period_to=None, filters: Optional[dict] = None) -> dict:
        """The snapshot for a period range, cut to the caller's geo + project scope
        (W-SYS-002) — the public pull path the middleware backfills from.

        `filters` (phase 60) narrows it: `indicator` (CMR codes, a list or comma
        string), `project` (id), `state_code`, `lga_code`, `ward_code` (phase 61). A filtered document is not
        the whole period, so it says `complete: false` — the middleware must not zero
        what a filtered pull happens to leave out.
        """
        import re

        auth = authorize(requester, Permission.VIEW_DASHBOARDS)
        if not auth["success"]:
            return auth
        # Nothing asked → what the daily push sends (previous + current month).
        default = IndicatorService.recent_periods()
        if not period_from and not period_to:
            period_from, period_to = default[-1], default[0]
        period_to = str(period_to or default[0])
        period_from = str(period_from or period_to)
        if not (re.match(IndicatorService._PERIOD_RE, period_from) and re.match(IndicatorService._PERIOD_RE, period_to)):
            return {"success": False, "message": "Periods are monthly, as yyyyMM.", "error_code": "VALIDATION_ERROR"}
        if period_from > period_to:
            return {"success": False, "message": "period_from is after period_to.", "error_code": "VALIDATION_ERROR"}
        periods, cursor = [], period_to
        while cursor >= period_from:
            periods.append(cursor)
            if len(periods) > IndicatorService.MAX_PERIODS:
                return {"success": False, "message": f"At most {IndicatorService.MAX_PERIODS} months per request.", "error_code": "VALIDATION_ERROR"}
            year, month = int(cursor[:4]), int(cursor[4:])
            cursor = f"{year - 1}12" if month == 1 else f"{year}{month - 1:02d}"

        from projects.services import CommunityService

        from .indicators import BY_CODE

        filters = {k: v for k, v in (filters or {}).items() if v}
        wanted = filters.get("indicator") or []
        if isinstance(wanted, str):
            wanted = [c.strip() for c in wanted.split(",") if c.strip()]
        unknown = [c for c in wanted if c not in BY_CODE]
        if unknown:
            return {"success": False, "message": f"Unknown indicator code(s): {', '.join(unknown)}.", "error_code": "VALIDATION_ERROR"}

        community_ids = CommunityService.visible_ids(requester)
        project = str(filters.get("project") or "")
        if project:
            community_ids = {cid for cid, place in CommunityService.geo_codes(community_ids).items() if place["project_id"] == project}
        data = IndicatorService.snapshot(periods, community_ids=community_ids, requester=requester)
        if not filters:
            return {"success": True, "message": "CoMM-R indicator snapshot.", "data": data}

        geo = {key: filters.get(key) for key in ("state_code", "lga_code", "ward_code") if filters.get(key)}
        data["values"] = [
            v for v in data["values"] if (not wanted or v["indicator"] in wanted) and (not project or v["project"]["id"] == project) and all(v["org_unit"][key] == code for key, code in geo.items())
        ]
        data["count"] = len(data["values"])
        data["complete"] = False
        data["filters"] = {"indicator": wanted, "project": project, "state_code": geo.get("state_code", ""), "lga_code": geo.get("lga_code", ""), "ward_code": geo.get("ward_code", "")}
        return {"success": True, "message": "CoMM-R indicator snapshot (filtered).", "data": data}

    @staticmethod
    def _metadata_org_units(requester, lga_index, ward_index_codes, settlement_codes_by_name, community_service) -> dict:
        """States, LGAs and wards in full; settlements only where the caller's
        communities are, keyed exactly as their values will be. The full registry is
        ~300k settlements — the middleware meets the rest as campaign days name them."""
        units = lga_index()
        units["wards"] = ward_index_codes()
        places = community_service.settlement_places(requester)
        registry = settlement_codes_by_name({p["ward_code"] for p in places if p["ward_code"]})
        seen: dict = {}
        for place in places:
            unit = _indicator_org_unit(place, registry)
            if unit and unit["level"] == "settlement":
                seen.setdefault(unit["code"], {k: unit[k] for k in ("code", "name", "settlement_code", "ward_code", "lga_code", "state_code")})
        units["settlements"] = sorted(seen.values(), key=lambda u: (u["ward_code"], u["code"]))
        return units

    @staticmethod
    def metadata(requester) -> dict:
        """Everything the middleware needs to build its mapping before a value arrives
        (phase 60): the catalogue, the exact category codes each indicator can carry,
        the option lists behind them, the org-unit codes, and the projects that become
        attribute option combos. Reference data only — no record content.

        `fingerprint` hashes the document (less `generated_at`), so a middleware
        re-reading this daily remaps only when something it maps actually changed.
        """
        import hashlib
        import json

        from django.utils import timezone
        from projects.services import CommunityService, ProjectService
        from refdata.services import lga_index, option_lists_detail, settlement_codes_by_name, ward_index_codes

        from .indicators import CATALOGUE_VERSION, INDICATORS, category_set

        auth = authorize(requester, Permission.VIEW_DASHBOARDS)
        if not auth["success"]:
            return auth
        sets = {i.code: category_set(i) for i in INDICATORS}
        # Every list a category draws on, plus any the catalogue names but cannot emit
        # yet (a gap indicator's), so the mapping can be prepared ahead of the form.
        option_lists = option_lists_detail({s["option_list"] for s in sets.values() if s["option_list"]})

        def options(spec: dict) -> list[dict]:
            if spec["option_list"] is None:
                return [{**o, "active": True} for o in spec["fixed"]]
            listed = [{"code": i["code"], "label": i["label"], "active": i["active"]} for i in option_lists.get(spec["option_list"], {}).get("items", [])]
            return listed + [{**o, "active": True} for o in spec["extra"]]

        category_sets = {spec["name"]: options(spec) for spec in sets.values()}
        indicators = [{**i.as_dict(), "category_set": sets[i.code]["name"], "category_options": category_sets[sets[i.code]["name"]]} for i in INDICATORS]
        listed = ProjectService.list_projects(requester)
        projects = [{"id": p["id"], "name": p["name"], "status": p["status"]} for p in listed.get("data") or []] if listed["success"] else []

        document = {
            "catalogue_version": CATALOGUE_VERSION,
            "period_type": "MONTHLY",
            "indicators": indicators,
            "category_sets": category_sets,
            "option_lists": option_lists,
            "org_units": IndicatorService._metadata_org_units(requester, lga_index, ward_index_codes, settlement_codes_by_name, CommunityService),
            "projects": projects,
        }
        digest = hashlib.sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        data = {"fingerprint": f"sha256:{digest}", "generated_at": timezone.now().isoformat(), **document}
        return {"success": True, "message": "CoMM-R indicator metadata.", "data": data}
