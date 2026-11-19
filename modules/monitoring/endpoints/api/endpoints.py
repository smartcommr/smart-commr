"""
Monitoring API endpoints — thin views only (no business logic).

Pattern: serializer validates → service does the work → APIResponse.from_service.
A stale row_version surfaces as a 409 carrying the current server row (FR-W-060).
"""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse
from common.http import client_ip

from ...serializers import (
    AttendanceExtractRejectSerializer,
    AttendanceExtractRequestSerializer,
    AttendanceExtractReviewSerializer,
    ExtractPageSerializer,
    AttendanceSessionSerializer,
    DisseminationCreateSerializer,
    RevisitSummarySerializer,
    ReviewedBySerializer,
    RowAddSerializer,
    RowPatchSerializer,
    SupervisionVisitSerializer,
    TallyReportFilterSerializer,
    TallySignOffSerializer,
    TrackerCreateSerializer,
)
from ...services import (
    AttendanceExtractService,
    AttendanceService,
    CampaignService,
    DisseminationChecklistService,
    ImplementationTrackerService,
    NonComplianceService,
    SupervisionVisitService,
    TallyReportService,
    TallyService,
    TransitionTrackerService,
)


class ImplementationTrackerView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, community_id):
        return APIResponse.from_service(ImplementationTrackerService.get(request.user, community_id))

    @extend_schema(tags=["monitoring"], request=TrackerCreateSerializer, responses={201: None})
    def post(self, request, community_id):
        serializer = TrackerCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(ImplementationTrackerService.create(request.user, community_id, serializer.validated_data, ip=client_ip(request)))


class ImplementationTrackerRowsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=RowAddSerializer, responses={201: None})
    def post(self, request, community_id):
        serializer = RowAddSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(ImplementationTrackerService.add_row(request.user, community_id, serializer.validated_data["values"], ip=client_ip(request)))


class ImplementationTrackerRowView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=RowPatchSerializer, responses={200: None})
    def patch(self, request, community_id, row_id):
        serializer = RowPatchSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        data = serializer.validated_data
        return APIResponse.from_service(
            ImplementationTrackerService.patch_row(request.user, community_id, row_id, data["row_version"], data["changes"], ip=client_ip(request))
        )


class ImplementationTrackerHistoryView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, community_id):
        row_id = request.query_params.get("row_id")
        return APIResponse.from_service(ImplementationTrackerService.row_history(request.user, community_id, row_id))


class TransitionTrackerView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, community_id):
        return APIResponse.from_service(TransitionTrackerService.get(request.user, community_id))

    @extend_schema(tags=["monitoring"], request=TrackerCreateSerializer, responses={201: None})
    def post(self, request, community_id):
        serializer = TrackerCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(TransitionTrackerService.create(request.user, community_id, serializer.validated_data, ip=client_ip(request)))


class TransitionTrackerRowsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=RowAddSerializer, responses={201: None})
    def post(self, request, community_id):
        serializer = RowAddSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(TransitionTrackerService.add_row(request.user, community_id, serializer.validated_data["values"], ip=client_ip(request)))


class TransitionTrackerRowView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=RowPatchSerializer, responses={200: None})
    def patch(self, request, community_id, row_id):
        serializer = RowPatchSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        data = serializer.validated_data
        return APIResponse.from_service(TransitionTrackerService.patch_row(request.user, community_id, row_id, data["row_version"], data["changes"], ip=client_ip(request)))


class ImplementationTrackerSyncRowsView(APIView):
    """Pull in approved Action Plan activities the tracker does not have yet (W-MON-01-040)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def post(self, request, community_id):
        return APIResponse.from_service(ImplementationTrackerService.sync_rows(request.user, community_id, ip=client_ip(request)))


class TransitionTrackerSyncRowsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def post(self, request, community_id):
        return APIResponse.from_service(TransitionTrackerService.sync_rows(request.user, community_id, ip=client_ip(request)))


class TransitionTrackerHistoryView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, community_id):
        return APIResponse.from_service(TransitionTrackerService.row_history(request.user, community_id, request.query_params.get("row_id")))


class SupervisionVisitsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, community_id):
        return APIResponse.from_service(SupervisionVisitService.list_visits(request.user, community_id))

    @extend_schema(tags=["monitoring"], request=SupervisionVisitSerializer, responses={201: None})
    def post(self, request, community_id):
        serializer = SupervisionVisitSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(SupervisionVisitService.create(request.user, community_id, serializer.validated_data, ip=client_ip(request)))


class SupervisionVisitDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, visit_id):
        return APIResponse.from_service(SupervisionVisitService.get_visit(request.user, visit_id))


class SupervisionVisitReviewView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=ReviewedBySerializer, responses={200: None})
    def post(self, request, visit_id):
        serializer = ReviewedBySerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(SupervisionVisitService.mark_reviewed(request.user, visit_id, serializer.validated_data, ip=client_ip(request)))


class OpenFollowUpsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, community_id):
        return APIResponse.from_service(SupervisionVisitService.open_follow_ups(request.user, community_id))


class AttendanceSessionsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(AttendanceService.list_sessions(request.user, request.query_params.get("community")))

    @extend_schema(tags=["monitoring"], request=AttendanceSessionSerializer, responses={201: None})
    def post(self, request):
        serializer = AttendanceSessionSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(AttendanceService.create(request.user, serializer.validated_data, ip=client_ip(request)))


class AttendanceActivityRowsView(APIView):
    """The plan rows an attendance session (or a payment sheet) may anchor to.

    Serves the "where does this activity come from?" picker on the web forms, the
    same choice the handset renders from the `report_activity_source` option list.
    Keyed by source code because that is what gets stored (W-MON-04-040)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(
            AttendanceService.activity_rows(
                request.user,
                request.query_params.get("project"),
                request.query_params.get("community"),
            )
        )


class AttendanceSessionDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, session_id):
        return APIResponse.from_service(AttendanceService.get_session(request.user, session_id))


class AttendanceExtractsView(APIView):
    """Attendance path (c) — the Tier-B paper pipeline (W-MON04-100, FR-W-062).

    POST returns 202 with the extract; the transcription lands on it asynchronously and
    GET on the detail route collects it. With Tier B off, POST answers
    SERVICE_UNAVAILABLE and the two digital capture paths are untouched (W-MON04-110)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(
            AttendanceExtractService.list_extracts(request.user, request.query_params.get("community"), request.query_params.get("state", ""))
        )

    @extend_schema(tags=["monitoring"], request=AttendanceExtractRequestSerializer, responses={202: None})
    def post(self, request):
        serializer = AttendanceExtractRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(AttendanceExtractService.request(request.user, serializer.validated_data, ip=client_ip(request)))


class AttendanceSheetsView(APIView):
    """Attendance path (c), device half — a handset hands in a photographed sheet
    (M-MON04-030, FR-M-042).

    Mobile's role ends at the photo: the venue is not the place to transcribe twenty
    rows, so the device parks the image and a reviewer enters it on a screen big enough
    to do it honestly. Unlike `attendance-extracts` this needs no Tier B and no
    `MANAGE_MONITORING` — parking evidence is not an AI action, and the person holding
    the sheet is the person who ran the session."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=AttendanceExtractRequestSerializer, responses={201: None})
    def post(self, request):
        serializer = AttendanceExtractRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(AttendanceExtractService.park(request.user, serializer.validated_data, ip=client_ip(request)))


class AttendanceExtractPagesView(APIView):
    """Append pages to a bundle already handed in (phase 41).

    The offline case is why it exists: a handset that parked fifteen pages when the
    signal came back has a sixteenth to upload, and a bundle that could only be handed
    in whole would have to be re-shot from page 1."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=ExtractPageSerializer, responses={200: None})
    def post(self, request, extract_id):
        serializer = ExtractPageSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(AttendanceExtractService.add_page(request.user, extract_id, serializer.validated_data, ip=client_ip(request)))


class AttendanceExtractPageDetailView(APIView):
    """PATCH re-photographs one page in place, keeping every other page's transcription
    and the reviewer's visits on it; DELETE drops a page shot twice and renumbers the
    rest so the bundle stays 1..n."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=ExtractPageSerializer, responses={200: None})
    def patch(self, request, extract_id, page_id):
        serializer = ExtractPageSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(
            AttendanceExtractService.replace_page_image(request.user, extract_id, page_id, serializer.validated_data, ip=client_ip(request))
        )

    @extend_schema(tags=["monitoring"], responses={200: None})
    def delete(self, request, extract_id, page_id):
        return APIResponse.from_service(AttendanceExtractService.remove_page(request.user, extract_id, page_id, ip=client_ip(request)))


class AttendanceExtractDigitizeView(APIView):
    """Ask the model to read a sheet that is already parked. `attendance-extracts`
    uploads and digitizes in one step, which a device cannot do — so without this,
    `uploaded` is a state with no way out."""

    permission_classes = [IsAuthenticated]

    # `request=None` because the action carries no body — without it spectacular
    # cannot guess a serializer and drops the route from the schema entirely.
    @extend_schema(tags=["monitoring"], request=None, responses={202: None})
    def post(self, request, extract_id):
        return APIResponse.from_service(AttendanceExtractService.digitize(request.user, extract_id, ip=client_ip(request)))


class AttendanceExtractDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, extract_id):
        return APIResponse.from_service(AttendanceExtractService.get(request.user, extract_id))

    @extend_schema(tags=["monitoring"], request=AttendanceExtractReviewSerializer, responses={200: None})
    def patch(self, request, extract_id):
        serializer = AttendanceExtractReviewSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(AttendanceExtractService.save_review(request.user, extract_id, serializer.validated_data, ip=client_ip(request)))


class AttendanceExtractCommitView(APIView):
    """Server-locked until every row and every flagged cell has been visited
    (P-ADR-007) — the disabled button is a courtesy, this is the enforcement."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={201: None})
    def post(self, request, extract_id):
        return APIResponse.from_service(AttendanceExtractService.commit(request.user, extract_id, ip=client_ip(request)))


class AttendanceExtractRejectView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=AttendanceExtractRejectSerializer, responses={200: None})
    def post(self, request, extract_id):
        serializer = AttendanceExtractRejectSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(AttendanceExtractService.reject(request.user, extract_id, serializer.validated_data["reason"], ip=client_ip(request)))


def _tally_filters(request):
    """Validated report filters from the query string, or the serializer errors."""
    raw = {k: v for k, v in request.query_params.items() if v not in ("", None)}
    serializer = TallyReportFilterSerializer(data=raw)
    if not serializer.is_valid():
        return None, serializer.errors
    return {k: (str(v) if not isinstance(v, str) else v) for k, v in serializer.validated_data.items()}, None


class TallySheetsView(APIView):
    """Tally sheet review list — approved tallies in scope (no create: capture is mobile),
    narrowed by the tally report's filters (W-REP-007.1)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request):
        filters, errors = _tally_filters(request)
        if errors:
            return APIResponse.validation_error(errors)
        return APIResponse.from_service(TallyService.list_tallies(request.user, filters))


class TallyReportView(APIView):
    """The consolidated tally report (W-REP-007.1): the paper sheet's summary blocks
    over every approved tally the filters select, one row per tally, and the full
    household grid when exactly one tally matches."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request):
        filters, errors = _tally_filters(request)
        if errors:
            return APIResponse.validation_error(errors)
        return APIResponse.from_service(TallyReportService.consolidated(request.user, filters))


class TallyReportFiltersView(APIView):
    """Teams and field users with an approved tally in scope — the report's selects."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request):
        filters, errors = _tally_filters(request)
        if errors:
            return APIResponse.validation_error(errors)
        return APIResponse.from_service(TallyReportService.filter_options(request.user, filters))


class TallySheetDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, tally_id):
        return APIResponse.from_service(TallyService.get_tally(request.user, tally_id))


class TallySignOffView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=TallySignOffSerializer, responses={200: None})
    def post(self, request, tally_id):
        serializer = TallySignOffSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(TallyService.record_sign_off(request.user, tally_id, serializer.validated_data["role"], ip=client_ip(request)))


class TallyRevisitSummaryView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=RevisitSummarySerializer, responses={200: None})
    def patch(self, request, tally_id):
        serializer = RevisitSummarySerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(TallyService.edit_revisit_summary(request.user, tally_id, serializer.validated_data, ip=client_ip(request)))


class NonComplianceRecordsView(APIView):
    """Non-compliance review list — approved non-compliance / child-absent records in scope."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request):
        filters = {"project": request.query_params.get("project"), "dip_day": request.query_params.get("dip_day")}
        return APIResponse.from_service(NonComplianceService.list_records(request.user, filters))


class NonComplianceRecordDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, record_id):
        return APIResponse.from_service(NonComplianceService.get_record(request.user, record_id))


class CampaignDayDetailView(APIView):
    """Per-DIP-day campaign detail: plan, approved tallies with their cross-check
    panels, non-compliance records, and plan-vs-actual (W-REP-007)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request, day_id):
        return APIResponse.from_service(CampaignService.dip_day_detail(request.user, day_id))


class DisseminationChecklistsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(DisseminationChecklistService.list(request.user, request.query_params.get("project")))

    @extend_schema(tags=["monitoring"], request=DisseminationCreateSerializer, responses={201: None})
    def post(self, request):
        serializer = DisseminationCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(DisseminationChecklistService.create(request.user, serializer.validated_data, ip=client_ip(request)))


class DisseminationChecklistView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], responses={200: None})
    def delete(self, request, checklist_id):
        return APIResponse.from_service(DisseminationChecklistService.delete(request.user, checklist_id, ip=client_ip(request)))


class DisseminationChecklistRowsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=RowAddSerializer, responses={201: None})
    def post(self, request, checklist_id):
        serializer = RowAddSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        return APIResponse.from_service(DisseminationChecklistService.add_row(request.user, checklist_id, serializer.validated_data["values"], ip=client_ip(request)))


class DisseminationChecklistRowView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["monitoring"], request=RowPatchSerializer, responses={200: None})
    def patch(self, request, checklist_id, row_id):
        serializer = RowPatchSerializer(data=request.data)
        if not serializer.is_valid():
            return APIResponse.validation_error(serializer.errors)
        data = serializer.validated_data
        return APIResponse.from_service(
            DisseminationChecklistService.patch_row(request.user, checklist_id, row_id, data["row_version"], data["changes"], ip=client_ip(request))
        )
