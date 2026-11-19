"""
Reporting API endpoints — thin views only (no business logic).

Pattern: serializer validates → ReportingService does the work → APIResponse.from_service.
The ToR PDF endpoint streams the rendered bytes; tabular exports return a job envelope.
"""

from django.http import HttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse
from common.http import client_ip

from ...serializers import (
    ActivityPhotoAttachSerializer,
    EnhancementPatchSerializer,
    FieldReportBundleSerializer,
    FlagJustifySerializer,
    PaymentExtractPageSerializer,
    PaymentExtractRejectSerializer,
    PaymentExtractRequestSerializer,
    PaymentExtractReviewSerializer,
    PaymentSheetCreateSerializer,
    PaymentSheetUpdateSerializer,
    ReportApproveSerializer,
    ReportCommentSerializer,
    ReportCreateSerializer,
    ReportUpdateSerializer,
    SectionDraftSerializer,
)
from ...services import ActivityEvidenceService, ActivityPhotoService, DashboardService, ExportService, PaymentExtractService, PaymentService, ReportService


class ToRExportView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], request=None, responses={(200, "application/pdf"): bytes})
    def post(self, request):
        result = ExportService.render_tor_pdf(request.user, ip=client_ip(request))
        if not result["success"]:
            return APIResponse.from_service(result)
        response = HttpResponse(result["data"]["pdf"], content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{result["data"]["filename"]}"'
        return response


class TabularExportView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], request=None, responses={200: None})
    def post(self, request, resource):
        fmt = str(request.query_params.get("format") or (request.data.get("format") if isinstance(request.data, dict) else None) or "csv").lower()
        filters = {k: v for k, v in request.query_params.items() if k != "format"}
        if isinstance(request.data, dict):
            filters.update(request.data.get("filters", {}) or {})
            if resource == "field-reports":
                # A bundle may name the exact reports to include (W-REP-010).
                serializer = FieldReportBundleSerializer(data={k: v for k, v in request.data.items() if k in ("ids", "filters")})
                if not serializer.is_valid():
                    return APIResponse.validation_error(serializer.errors)
                if serializer.validated_data.get("ids"):
                    filters["ids"] = [str(i) for i in serializer.validated_data["ids"]]
        return APIResponse.from_service(ExportService.start_export(request.user, resource, fmt, filters, ip=client_ip(request)))


class ExportJobView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={200: None})
    def get(self, request, job_id):
        return APIResponse.from_service(ExportService.get_job(request.user, job_id))


class ExportJobDownloadView(APIView):
    """The finished file itself, served same-origin (W-SYS-031).

    The job payload also carries a presigned MinIO URL, but fetching that is a
    cross-origin request: it needs the media host reachable, its CORS headers
    present, and the page's `connect-src` to name it. When any of those is off the
    fetch simply rejects, and there is nothing to show the user — which is how
    "Export as CSV does nothing" was reported. Streaming through the API depends on
    none of it, and lets the SPA use `downloadBinary`, which carries the in-memory
    access token (a plain `<a href>` cannot).
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={(200, "application/octet-stream"): bytes})
    def get(self, request, job_id):
        return _stream(ExportService.download_job(request.user, job_id))


def _stream(result: dict) -> HttpResponse:
    """Stream a rendered {bytes, content_type, filename} export, or the error envelope."""
    if not result["success"]:
        return APIResponse.from_service(result)
    data = result["data"]
    response = HttpResponse(data["bytes"], content_type=data["content_type"])
    response["Content-Disposition"] = f'attachment; filename="{data["filename"]}"'
    return response


class StakeholderMatrixView(APIView):
    """Influence–Interest matrix: JSON buckets, or a server-rendered JPEG/PDF (W-SYS-032)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={200: None})
    def get(self, request, community_id):
        fmt = str(request.query_params.get("format", "json")).lower()
        result = ExportService.render_stakeholder_matrix(request.user, community_id, fmt, ip=client_ip(request))
        if fmt == "json":
            return APIResponse.from_service(result)
        return _stream(result)


class StakeholderReportView(APIView):
    """Influence–Interest Analysis report PDF for a community (W-MOB05-030)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={(200, "application/pdf"): bytes})
    def get(self, request, community_id):
        return _stream(ExportService.render_stakeholder_report(request.user, community_id, ip=client_ip(request)))


class ScreeningPdfView(APIView):
    """Screening detail PDF (W-MOB02-030)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={(200, "application/pdf"): bytes})
    def get(self, request, screening_id):
        return _stream(ExportService.render_screening_pdf(request.user, screening_id, ip=client_ip(request)))


class DIPExcelView(APIView):
    """DIP planner Excel export."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={(200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"): bytes})
    def get(self, request, dip_id):
        return _stream(ExportService.render_dip_xlsx(request.user, dip_id, ip=client_ip(request)))


class NeedsAssessmentPdfView(APIView):
    """Needs assessment detail PDF (W-MOB09-030)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={(200, "application/pdf"): bytes})
    def get(self, request, assessment_id):
        return _stream(ExportService.render_needs_assessment_pdf(request.user, assessment_id, ip=client_ip(request)))


class ProblemTreeExportView(APIView):
    """Problem tree PNG/PDF export (W-MOB11-030)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={200: None})
    def get(self, request, tree_id):
        fmt = str(request.query_params.get("format", "png")).lower()
        return _stream(ExportService.render_problem_tree(request.user, tree_id, fmt, ip=client_ip(request)))


class CommunityProfileExportView(APIView):
    """The community's own mapping record as a document — ?format=pdf|docx (W-MOB04-050)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={200: None})
    def get(self, request, community_id):
        fmt = str(request.query_params.get("format", "pdf")).lower()
        return _stream(ExportService.render_community_profile(request.user, community_id, fmt, ip=client_ip(request)))


_PLAN_KINDS = {
    "action": "action",
    "resource-mobilization": "resource_mobilization",
    "advocacy": "advocacy",
    "deployment": "deployment",
    "comms": "comms",
    "transition": "transition",
    "sustainability": "sustainability",
}


class PlanPdfView(APIView):
    """Plan PDF export (Action Plan · Resource Mobilization · Advocacy)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={(200, "application/pdf"): bytes})
    def get(self, request, community_id, kind):
        service_kind = _PLAN_KINDS.get(kind)
        if not service_kind:
            return APIResponse.from_service({"success": False, "message": "Unknown plan type.", "error_code": "NOT_FOUND"})
        return _stream(ExportService.render_plan_pdf(request.user, community_id, service_kind, ip=client_ip(request)))


def _truthy(value: str) -> bool:
    return str(value).lower() in ("1", "true", "yes", "on")


def _date(value: str):
    """Parse a YYYY-MM-DD query param to a date, or None (bad input is ignored, not fatal)."""
    from datetime import date

    value = (value or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


class MobilizationDashboardView(APIView):
    """Project overview dashboard (W-DASH-010). ?operational=true → unreviewed pool (managers); ?date_from&date_to window every widget."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dashboards"], responses={200: None})
    def get(self, request, project_id):
        operational = _truthy(request.query_params.get("operational", ""))
        result = DashboardService.mobilization(
            request.user,
            project_id,
            include_unreviewed=operational,
            date_from=_date(request.query_params.get("date_from")),
            date_to=_date(request.query_params.get("date_to")),
        )
        return APIResponse.from_service(result)


class MonitoringDashboardView(APIView):
    """Monitoring widgets (W-DASH): tracker roll-ups, open follow-ups, visits, attendance."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dashboards"], responses={200: None})
    def get(self, request, project_id):
        return APIResponse.from_service(DashboardService.monitoring(request.user, project_id))


class CampaignDashboardView(APIView):
    """Campaign execution (W-REP-007): approved tally aggregates + plan-vs-actual."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dashboards"], responses={200: None})
    def get(self, request, project_id):
        return APIResponse.from_service(DashboardService.campaign(request.user, project_id))


class DashboardTimeseriesView(APIView):
    """Approved-only activity over time (W-DASH-010): ?interval=day|week|month, ?date_from&date_to."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dashboards"], responses={200: None})
    def get(self, request, project_id):
        result = DashboardService.timeseries(
            request.user,
            project_id,
            interval=str(request.query_params.get("interval", "month")).lower(),
            date_from=_date(request.query_params.get("date_from")),
            date_to=_date(request.query_params.get("date_to")),
        )
        return APIResponse.from_service(result)


class DashboardProvenanceView(APIView):
    """Widget drill-down (W-NFR-006): ?widget=<dotted leaf key> → contributing record ids; honours the same date window."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dashboards"], responses={200: None})
    def get(self, request, project_id):
        widget = request.query_params.get("widget", "").strip()
        if not widget:
            return APIResponse.validation_error({"widget": ["This query parameter is required."]})
        result = DashboardService.provenance(
            request.user,
            project_id,
            widget,
            date_from=_date(request.query_params.get("date_from")),
            date_to=_date(request.query_params.get("date_to")),
        )
        return APIResponse.from_service(result)


# --------------------------------------------------------------------------- #
# Reports Studio (W-REP-001..005, FR-W-070)
# --------------------------------------------------------------------------- #
# Route shape follows ADD-REP §2: CRUD /api/v1/reports/{template} plus
# …/{id}/facts, …/facts-diff, …/approve. The `{template}` segment is passed to the
# service so a mismatched URL 404s instead of returning another template's report.
class ReportTemplateGalleryView(APIView):
    """Template gallery (W-REP-001). Lists the whole catalogue; templates without a
    builder yet come back `available: false`."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(ReportService.templates(request.user))


class OfficialPoolView(APIView):
    """The official pool (ADD-REP §1.1): report instances across every template,
    approved-only unless a state filter widens it. Filters: template, project,
    state, period_from, period_to."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request):
        filters = {k: v for k, v in request.query_params.items() if k in ("template", "project", "state", "period_from", "period_to", "community")}
        return APIResponse.from_service(ReportService.official_pool(request.user, filters))


class CommunityDashboardView(APIView):
    """One community's roll-up chips for the hub's Community Profile tab (W-DASH-020)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dashboards"], responses={200: None})
    def get(self, request, community_id):
        return APIResponse.from_service(DashboardService.community(request.user, community_id))


class ReportsDashboardView(APIView):
    """Report chips (instances by template and state); ?project= narrows."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dashboards"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(DashboardService.reports(request.user, request.query_params.get("project")))


class ReportScopeOptionsView(APIView):
    """Selectable values for a template's scope anchors, before an instance exists.

    An Activity Report must be pointed at an implementation-tracker activity at creation
    time, so the create
    dialog needs the candidate list for the chosen project.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request, template):
        return APIResponse.from_service(ReportService.scope_options(request.user, template, request.query_params.get("project")))


class ReportSourcePreviewView(APIView):
    """What a roll-up would be generated from (W-REP-012): approved activity reports
    matching the period and scope, how many are still in review, and which
    communities in scope have reported. Read live by the create dialog."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request, template):
        return APIResponse.from_service(ReportService.source_preview(request.user, template, {k: v for k, v in request.query_params.items() if v != ""}))


class ReportListCreateView(APIView):
    """Instance list per template (state chips) and new-instance creation."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request, template):
        filters = {k: v for k, v in request.query_params.items() if k in ("project", "state", "community", "search")}
        return APIResponse.from_service(ReportService.list_reports(request.user, template, filters))

    @extend_schema(tags=["reports"], request=ReportCreateSerializer, responses={201: None})
    def post(self, request, template):
        serializer = ReportCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        data = {**serializer.validated_data, "project": str(serializer.validated_data["project"])}
        return APIResponse.from_service(ReportService.create_report(request.user, template, data, ip=client_ip(request)))


class ReportDetailView(APIView):
    """Editor payload: instance + current facts document + resolved prefill + flags."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request, template, report_id):
        return APIResponse.from_service(ReportService.get_report(request.user, report_id, template=template))

    @extend_schema(tags=["reports"], request=ReportUpdateSerializer, responses={200: None})
    def patch(self, request, template, report_id):
        serializer = ReportUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(ReportService.update_report(request.user, report_id, serializer.validated_data, ip=client_ip(request), template=template))

    @extend_schema(tags=["reports"], responses={200: None})
    def delete(self, request, template, report_id):
        return APIResponse.from_service(ReportService.delete_report(request.user, report_id, ip=client_ip(request), template=template))


class ReportFactsView(APIView):
    """Regenerate the facts document (W-REP-002) — writes version n+1, async."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], request=None, responses={202: None})
    def post(self, request, template, report_id):
        return APIResponse.from_service(ReportService.regenerate_facts(request.user, report_id, ip=client_ip(request), template=template))


class ReportFactsDiffView(APIView):
    """Diff between two facts versions; defaults to previous → current."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request, template, report_id):
        def _version(name):
            value = request.query_params.get(name)
            return int(value) if (value or "").isdigit() else None

        return APIResponse.from_service(ReportService.facts_diff(request.user, report_id, _version("from"), _version("to"), template=template))


class ReportDraftView(APIView):
    """Per-section AI drafting (FR-W-070 step 3).

    POST queues a draft; GET collects the finished ones. Both answer 503 shaped as
    the standard envelope when the instance has no AI tier, which is what the
    frontend's absent buttons already imply — the check lives here too because a
    hidden button is not an authorization control.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], request=SectionDraftSerializer, responses={202: None})
    def post(self, request, template, report_id):
        serializer = SectionDraftSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        result = ReportService.draft_section(request.user, report_id, serializer.validated_data["section"], ip=client_ip(request), template=template)
        return APIResponse.from_service(result)

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request, template, report_id):
        return APIResponse.from_service(ReportService.collect_ai_drafts(request.user, report_id, ip=client_ip(request), template=template))


class ReportFlagView(APIView):
    """Justify-and-override a flagged numeral (W-REP-003)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], request=FlagJustifySerializer, responses={200: None})
    def post(self, request, template, report_id):
        serializer = FlagJustifySerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        payload = serializer.validated_data
        result = ReportService.justify_flag(
            request.user,
            report_id,
            payload["section"],
            payload["numeral"],
            payload["justification"],
            ip=client_ip(request),
            template=template,
        )
        return APIResponse.from_service(result)


class ReportSubmitView(APIView):
    """drafting → in_review."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], request=None, responses={200: None})
    def post(self, request, template, report_id):
        return APIResponse.from_service(ReportService.submit_for_review(request.user, report_id, ip=client_ip(request), template=template))


class ReportApproveView(APIView):
    """Record a sign-off gate; the instance approves once every gate is recorded (W-REP-004)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], request=ReportApproveSerializer, responses={200: None})
    def post(self, request, template, report_id):
        serializer = ReportApproveSerializer(data=request.data or {})
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        data = serializer.validated_data
        signatory = {"name": data.get("signatory_name", ""), "role": data.get("signatory_role", "")}
        return APIResponse.from_service(ReportService.approve(request.user, report_id, data.get("gate", ""), ip=client_ip(request), template=template, signatory=signatory))


class ReportDraftAllView(APIView):
    """Queue a facts-grounded draft for every draftable section (W-REP-011)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], request=None, responses={202: None})
    def post(self, request, template, report_id):
        return APIResponse.from_service(ReportService.draft_all_sections(request.user, report_id, ip=client_ip(request), template=template))


class ReportEnhanceView(APIView):
    """The AI-enhanced narrative of a field report (W-REP-011): POST queues, GET
    collects, PATCH fixes a flagged numeral, DELETE discards."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], request=None, responses={202: None})
    def post(self, request, template, report_id):
        return APIResponse.from_service(ReportService.enhance_report(request.user, report_id, ip=client_ip(request), template=template))

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request, template, report_id):
        return APIResponse.from_service(ReportService.collect_enhancement(request.user, report_id, ip=client_ip(request), template=template))

    @extend_schema(tags=["reports"], request=EnhancementPatchSerializer, responses={200: None})
    def patch(self, request, template, report_id):
        serializer = EnhancementPatchSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(ReportService.update_enhancement(request.user, report_id, serializer.validated_data, ip=client_ip(request), template=template))

    @extend_schema(tags=["reports"], responses={200: None})
    def delete(self, request, template, report_id):
        return APIResponse.from_service(ReportService.discard_enhancement(request.user, report_id, ip=client_ip(request), template=template))


def _variant(request) -> str:
    return "enhanced" if str(request.query_params.get("variant", "")).lower() == "enhanced" else "official"


class ReportPdfView(APIView):
    """Branded PDF of an approved report (letterhead + logo). `?variant=enhanced`
    prints the AI-enhanced narrative where one is ready (W-REP-011)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={(200, "application/pdf"): bytes})
    def get(self, request, template, report_id):
        return _stream(ReportService.export_pdf(request.user, report_id, ip=client_ip(request), template=template, variant=_variant(request)))


class ReportDocxView(APIView):
    """The same approved report as a Word document (W-REP-010)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={(200, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"): bytes})
    def get(self, request, template, report_id):
        return _stream(ReportService.export_docx(request.user, report_id, ip=client_ip(request), template=template, variant=_variant(request)))


FIELD_REPORT_FILTERS = (
    "template",
    "project",
    "report_state",
    "state",
    "lga",
    "community",
    "submitted_by",
    "week",
    "week_from",
    "week_to",
    "month",
    "month_from",
    "month_to",
    "year",
    "period_from",
    "period_to",
    "limit",
    "offset",
)


def _field_filters(request) -> dict:
    return {k: v for k, v in request.query_params.items() if k in FIELD_REPORT_FILTERS and v != ""}


class FieldReportListView(APIView):
    """The Field Reports view: who filed what, where, for which period (W-REP-009)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(ReportService.list_field_reports(request.user, _field_filters(request)))


class FieldReportSubmittersView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(ReportService.field_report_submitters(request.user, _field_filters(request)))


class FieldReportCommunitiesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(ReportService.field_report_communities(request.user, _field_filters(request)))


class ReportCommentsView(APIView):
    """The thread on a report (W-REP-009): list and add."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request, template, report_id):
        return APIResponse.from_service(ReportService.list_comments(request.user, report_id, template=template))

    @extend_schema(tags=["reports"], request=ReportCommentSerializer, responses={201: None})
    def post(self, request, template, report_id):
        serializer = ReportCommentSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(ReportService.add_comment(request.user, report_id, serializer.validated_data, ip=client_ip(request), template=template))


class ReportCommentDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def delete(self, request, template, report_id, comment_id):
        return APIResponse.from_service(ReportService.delete_comment(request.user, report_id, comment_id, ip=client_ip(request), template=template))


class ReportEvidenceView(APIView):
    """MOV candidates for the evidence picker, with the report's current selection
    marked (Weekly/Activity Report `mov`, Monthly Narrative `photos_materials`)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request, template, report_id):
        return APIResponse.from_service(ReportService.evidence_options(request.user, report_id, template=template, ip=client_ip(request)))


# --------------------------------------------------------------------------- #
# REP-03 Payment Sheets — financial PII (W-REP-006, FR-W-071)
# --------------------------------------------------------------------------- #
class PaymentSessionOptionsView(APIView):
    """Committed attendance sessions a sheet can be built from (?project= narrows)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(PaymentService.session_options(request.user, request.query_params.get("project")))


class PaymentSheetListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], responses={200: None})
    def get(self, request):
        filters = {k: v for k, v in request.query_params.items() if k in ("project", "community", "status", "session", "search")}
        return APIResponse.from_service(PaymentService.list_sheets(request.user, filters, ip=client_ip(request)))

    @extend_schema(tags=["payments"], request=PaymentSheetCreateSerializer, responses={201: None})
    def post(self, request):
        serializer = PaymentSheetCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        data = {**serializer.validated_data, "attendance_session": str(serializer.validated_data["attendance_session"])}
        return APIResponse.from_service(PaymentService.create_from_session(request.user, data, ip=client_ip(request)))


class PaymentSheetDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], responses={200: None})
    def get(self, request, sheet_id):
        return APIResponse.from_service(PaymentService.get_sheet(request.user, sheet_id, ip=client_ip(request)))

    @extend_schema(tags=["payments"], request=PaymentSheetUpdateSerializer, responses={200: None})
    def patch(self, request, sheet_id):
        serializer = PaymentSheetUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        data = dict(serializer.validated_data)
        data["rows"] = [{**row, "id": str(row["id"])} for row in data.get("rows") or []]
        return APIResponse.from_service(PaymentService.update_sheet(request.user, sheet_id, data, ip=client_ip(request)))

    @extend_schema(tags=["payments"], responses={200: None})
    def delete(self, request, sheet_id):
        return APIResponse.from_service(PaymentService.delete_sheet(request.user, sheet_id, ip=client_ip(request)))


class PaymentSheetFinalizeView(APIView):
    """draft → finalized (single-role for v1, ADD-REP Open Item 3)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], request=None, responses={200: None})
    def post(self, request, sheet_id):
        return APIResponse.from_service(PaymentService.finalize(request.user, sheet_id, ip=client_ip(request)))


class PaymentSheetsView(APIView):
    """Payment sheet path (c), device half — a handset hands in a photographed payment sheet
    (M-REP-009, FR-M-055, contract §7.14).

    Mobile's role ends at the photograph, exactly as it does for an attendance sheet:
    transcribing bank details on a 5-inch screen at a venue is not a thing to ask of
    anybody. Unlike every other payments route this needs **no** `manage_payments` —
    the person holding the paper is the officer who paid people, not finance — and no
    AI tier, because parking evidence is not an AI action. It grants no read: the
    officer cannot open the sheet they handed in."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], request=PaymentExtractRequestSerializer, responses={201: None})
    def post(self, request):
        serializer = PaymentExtractRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(PaymentExtractService.park(request.user, serializer.validated_data, ip=client_ip(request)))


class PaymentExtractsView(APIView):
    """The transcription queue: photographed sheets waiting for finance to enter them."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(
            PaymentExtractService.list_extracts(
                request.user,
                request.query_params.get("community"),
                request.query_params.get("state", ""),
                ip=client_ip(request),
            )
        )


class PaymentExtractDetailView(APIView):
    """GET collects a finished transcription; PATCH saves the reviewer's corrections
    and visits. Account numbers are masked for a reader without `manage_payments`."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], responses={200: None})
    def get(self, request, extract_id):
        return APIResponse.from_service(PaymentExtractService.get(request.user, extract_id, ip=client_ip(request)))

    @extend_schema(tags=["payments"], request=PaymentExtractReviewSerializer, responses={200: None})
    def patch(self, request, extract_id):
        serializer = PaymentExtractReviewSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(PaymentExtractService.save_review(request.user, extract_id, serializer.validated_data, ip=client_ip(request)))


class PaymentExtractPagesView(APIView):
    """Append pages to a bundle already handed in (phase 41).

    `MANAGE_PAYMENTS`, unlike `POST /payment-sheets`: parking evidence is a field
    action, but adding a page to a bundle finance is part-way through reviewing changes
    who gets paid."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], request=PaymentExtractPageSerializer, responses={200: None})
    def post(self, request, extract_id):
        serializer = PaymentExtractPageSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(PaymentExtractService.add_page(request.user, extract_id, serializer.validated_data, ip=client_ip(request)))


class PaymentExtractPageDetailView(APIView):
    """PATCH re-photographs one page in place, keeping every other page's transcription
    and the reviewer's checks on it; DELETE drops a page shot twice — which would
    otherwise pay ten people twice — and renumbers the rest so the bundle stays 1..n."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], request=PaymentExtractPageSerializer, responses={200: None})
    def patch(self, request, extract_id, page_id):
        serializer = PaymentExtractPageSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(
            PaymentExtractService.replace_page_image(request.user, extract_id, page_id, serializer.validated_data, ip=client_ip(request))
        )

    @extend_schema(tags=["payments"], responses={200: None})
    def delete(self, request, extract_id, page_id):
        return APIResponse.from_service(PaymentExtractService.remove_page(request.user, extract_id, page_id, ip=client_ip(request)))


class PaymentExtractDigitizeView(APIView):
    """Ask the model to read a parked sheet. `SERVICE_UNAVAILABLE` without Tier B —
    the reviewer types it in instead, and no photograph is ever stranded."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], request=None, responses={202: None})
    def post(self, request, extract_id):
        return APIResponse.from_service(PaymentExtractService.digitize(request.user, extract_id, ip=client_ip(request)))


class PaymentExtractCommitView(APIView):
    """Turn a reviewed transcription into a payment sheet. Refused until every row and
    every flagged cell has been checked against the photograph."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], request=None, responses={201: None})
    def post(self, request, extract_id):
        return APIResponse.from_service(PaymentExtractService.commit(request.user, extract_id, ip=client_ip(request)))


class PaymentExtractRejectView(APIView):
    """Refuse an unreadable photograph, with a reason. No sheet is produced."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], request=PaymentExtractRejectSerializer, responses={200: None})
    def post(self, request, extract_id):
        serializer = PaymentExtractRejectSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(
            PaymentExtractService.reject(request.user, extract_id, serializer.validated_data.get("reason", ""), ip=client_ip(request))
        )


class PaymentSheetRevalidateView(APIView):
    """Re-run the attendance check on a held or rejected sheet (W-REP-013).

    The manual counterpart to the automatic check that fires when a session commits:
    a sheet held while its attendance was still in Tier-B review, or rejected against
    the wrong sitting, is re-checked without anybody re-filing."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], request=None, responses={200: None})
    def post(self, request, sheet_id):
        return APIResponse.from_service(PaymentService.revalidate(request.user, sheet_id, ip=client_ip(request)))


class PaymentSheetExportView(APIView):
    """XLSX/PDF for finance (?format=xlsx|pdf). Audited; `manage_payments` only."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], responses={200: None})
    def get(self, request, sheet_id):
        fmt = str(request.query_params.get("format", "xlsx")).lower()
        return _stream(ExportService.render_payment_sheet(request.user, sheet_id, fmt, ip=client_ip(request)))


class PaymentExtractExportView(APIView):
    """The transcription mid-review as XLSX (W-REP-016). Audited; `manage_payments`
    only, and written unmasked — the file exists to be checked against the photograph,
    which a masked NUBAN defeats."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["payments"], responses={200: None})
    def get(self, request, extract_id):
        return _stream(ExportService.render_payment_extract(request.user, extract_id, ip=client_ip(request)))


class AttendanceSessionExportView(APIView):
    """A committed attendance register as XLSX (W-REP-016). Audited; scoped through the
    session's community by `AttendanceService.get_session`."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={200: None})
    def get(self, request, session_id):
        return _stream(ExportService.render_attendance_session(request.user, session_id, ip=client_ip(request)))


class TallyReportExportView(APIView):
    """The tally report as XLSX (W-REP-007.1) — the paper OPV tally sheet's blocks over
    whatever the filters select (state / LGA / ward / team / field user / dates).
    Audited; scoped through the DIP day by `TallyReportService.consolidated`."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={200: None})
    def get(self, request):
        filters = {k: v for k, v in request.query_params.items() if v not in ("", None)}
        return _stream(ExportService.render_tally_report(request.user, filters, ip=client_ip(request)))


class AttendanceExtractExportView(APIView):
    """A photographed attendance bundle mid-review as XLSX (W-REP-016). The workbook
    announces itself as an uncommitted draft on its first row."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["exports"], responses={200: None})
    def get(self, request, extract_id):
        return _stream(ExportService.render_attendance_extract(request.user, extract_id, ip=client_ip(request)))


class ActivityPhotosView(APIView):
    """Phase 49 (contract §7.18) — a handset hands in pictures of the activity itself,
    after the batch that carried the Activity Report. `IsAuthenticated` plus community
    scope, as for a photographed sheet: the person with the camera is the field officer."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], request=ActivityPhotoAttachSerializer, responses={201: None})
    def post(self, request):
        serializer = ActivityPhotoAttachSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(ActivityPhotoService.attach(request.user, serializer.validated_data, ip=client_ip(request)))


class ActivityGalleryView(APIView):
    """Phase 50 — every picture of one planned activity, for the plan row's gallery.
    `row_id` may be the plan row's or the tracker row's; scope is the service's."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request, community_id, source, row_id):
        return APIResponse.from_service(ActivityEvidenceService.gallery(request.user, community_id, source, row_id))


class ActivityMovsView(APIView):
    """Phase 50 — the activity's attendance and payment sheets with their photographed
    pages, for the plan row's "View MOVs". Payment sheets only for finance/report holders."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["reports"], responses={200: None})
    def get(self, request, community_id, source, row_id):
        return APIResponse.from_service(ActivityEvidenceService.movs(request.user, community_id, source, row_id, ip=client_ip(request)))
