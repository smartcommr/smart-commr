"""
Mobilization API endpoints — thin views only (no business logic).

Pattern: serializer validates → service does the work → APIResponse.from_service.
Covers MOB-02 screenings (list/capture/detail) and the MOB-05 stakeholder
register under a community. Matrix + PDF/JPEG exports live in the reporting
module (top layer), which owns rendering.
"""

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from common.exceptions import APIResponse
from common.http import client_ip, import_rows_from_request, stream_file

from ...serializers import (
    DIPApproveSerializer,
    DIPCreateSerializer,
    DIPDayAssignmentSerializer,
    DIPDayOutcomeSerializer,
    DIPDaysSerializer,
    DIPPlacesSerializer,
    DIPUpdateSerializer,
    NeedsOverrideSerializer,
    PlanSaveSerializer,
    ScoringPreviewSerializer,
    ScreeningInputSerializer,
    ScreeningUpdateSerializer,
    StakeholderInputSerializer,
    StakeholderUpdateSerializer,
    WeightSetInputSerializer,
)
from ...services import (
    DIPDayImportService,
    DIPService,
    NeedPrioritizationService,
    NeedsAssessmentService,
    PlanImportService,
    PlanService,
    PrefillService,
    ProblemAnalysisService,
    ProblemTreeService,
    ResourceService,
    ScreeningService,
    StakeholderService,
    WeightSetService,
)

# URL kind (hyphenated) → service kind (underscored).
_PLAN_KINDS = {
    "action": "action",
    "resource-mobilization": "resource_mobilization",
    "advocacy": "advocacy",
    "deployment": "deployment",
    "comms": "comms",
    "transition": "transition",
    "sustainability": "sustainability",
}

_SCREENING_FILTERS = ("project", "state", "lga", "ward", "experience_band", "qualification", "discipline", "language", "search")


class ScreeningsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["screenings"], responses={200: None})
    def get(self, request):
        filters = {k: v for k, v in request.query_params.items() if k in _SCREENING_FILTERS and v}
        return APIResponse.from_service(ScreeningService.list_screenings(request.user, filters))

    @extend_schema(tags=["screenings"], request=ScreeningInputSerializer, responses={201: None})
    def post(self, request):
        s = ScreeningInputSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(ScreeningService.create_screening(request.user, s.validated_data, ip=client_ip(request)))


class ScreeningDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["screenings"], responses={200: None})
    def get(self, request, screening_id):
        return APIResponse.from_service(ScreeningService.get_screening(request.user, screening_id))

    @extend_schema(tags=["screenings"], request=ScreeningUpdateSerializer, responses={200: None})
    def patch(self, request, screening_id):
        s = ScreeningUpdateSerializer(data=request.data, partial=True)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(ScreeningService.update_screening(request.user, screening_id, s.validated_data, ip=client_ip(request)))

    @extend_schema(tags=["screenings"], responses={200: None})
    def delete(self, request, screening_id):
        return APIResponse.from_service(ScreeningService.delete_screening(request.user, screening_id, ip=client_ip(request)))


class CommunityStakeholdersView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["stakeholders"], responses={200: None})
    def get(self, request, community_id):
        filters = {k: request.query_params[k] for k in ("quadrant", "search") if request.query_params.get(k)}
        return APIResponse.from_service(StakeholderService.list_stakeholders(request.user, community_id, filters))

    @extend_schema(tags=["stakeholders"], request=StakeholderInputSerializer, responses={201: None})
    def post(self, request, community_id):
        s = StakeholderInputSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(StakeholderService.create_stakeholder(request.user, community_id, s.validated_data, ip=client_ip(request)))


class StakeholderDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["stakeholders"], request=StakeholderUpdateSerializer, responses={200: None})
    def patch(self, request, community_id, stakeholder_id):
        s = StakeholderUpdateSerializer(data=request.data, partial=True)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(StakeholderService.update_stakeholder(request.user, community_id, stakeholder_id, s.validated_data, ip=client_ip(request)))

    @extend_schema(tags=["stakeholders"], responses={200: None})
    def delete(self, request, community_id, stakeholder_id):
        return APIResponse.from_service(StakeholderService.delete_stakeholder(request.user, community_id, stakeholder_id, ip=client_ip(request)))


# --- MOB-09 needs assessments + MOB-10 prioritizations --------------------- #
class CommunityNeedsAssessmentsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["needs"], responses={200: None})
    def get(self, request, community_id):
        return APIResponse.from_service(NeedsAssessmentService.list_assessments(request.user, community_id))


class NeedsAssessmentDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["needs"], responses={200: None})
    def get(self, request, community_id, assessment_id):
        return APIResponse.from_service(NeedsAssessmentService.get_assessment(request.user, assessment_id))

    @extend_schema(tags=["needs"], request=NeedsOverrideSerializer, responses={200: None})
    def patch(self, request, community_id, assessment_id):
        s = NeedsOverrideSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(
            NeedsAssessmentService.set_override(request.user, assessment_id, s.validated_data["final_ranking"], s.validated_data.get("override_justification", ""), ip=client_ip(request))
        )


class CommunityPrioritizationsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["needs"], responses={200: None})
    def get(self, request, community_id):
        return APIResponse.from_service(NeedPrioritizationService.list_prioritizations(request.user, community_id))


# --- Scoring settings (W-MOB09-040) ---------------------------------------- #
class WeightSetsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["scoring"], responses={200: None})
    def get(self, request):
        return APIResponse.from_service(WeightSetService.list_versions(request.user))

    @extend_schema(tags=["scoring"], request=WeightSetInputSerializer, responses={201: None})
    def post(self, request):
        s = WeightSetInputSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(
            WeightSetService.create_version(request.user, s.validated_data["weights"], s.validated_data.get("label", ""), s.validated_data.get("notes", ""), ip=client_ip(request))
        )


class ScoringPreviewView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["scoring"], request=ScoringPreviewSerializer, responses={200: None})
    def post(self, request):
        s = ScoringPreviewSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(WeightSetService.preview(request.user, s.validated_data["sections"], s.validated_data.get("weights")))


# --- MOB-07 resources · MOB-11 problem trees · MOB-12 problem analysis ----- #
class CommunityResourcesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["resources"], responses={200: None})
    def get(self, request, community_id):
        filters = {k: request.query_params[k] for k in ("status", "available", "search") if request.query_params.get(k)}
        return APIResponse.from_service(ResourceService.list_resources(request.user, community_id, filters))


class CommunityProblemTreesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["problems"], responses={200: None})
    def get(self, request, community_id):
        return APIResponse.from_service(ProblemTreeService.list_trees(request.user, community_id))


class ProblemTreeRootCausesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["problems"], responses={200: None})
    def get(self, request, community_id):
        return APIResponse.from_service(ProblemTreeService.root_causes(request.user, community_id))


class ProblemTreeDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["problems"], responses={200: None})
    def get(self, request, tree_id):
        return APIResponse.from_service(ProblemTreeService.get_tree(request.user, tree_id))


class CommunityProblemAnalysesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["problems"], responses={200: None})
    def get(self, request, community_id):
        filters = {k: request.query_params[k] for k in ("category", "priority") if request.query_params.get(k)}
        return APIResponse.from_service(ProblemAnalysisService.list_analyses(request.user, community_id, filters))


# --- Web-owned plan grids (MOB-08 / MOB-14 / MOB-15) ----------------------- #
class CommunityPlanView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["plans"], responses={200: None})
    def get(self, request, community_id, kind):
        service_kind = _PLAN_KINDS.get(kind)
        if not service_kind:
            return APIResponse.from_service({"success": False, "message": "Unknown plan type.", "error_code": "NOT_FOUND"})
        return APIResponse.from_service(PlanService.get_plan(request.user, community_id, service_kind))

    @extend_schema(tags=["plans"], request=PlanSaveSerializer, responses={200: None})
    def put(self, request, community_id, kind):
        service_kind = _PLAN_KINDS.get(kind)
        if not service_kind:
            return APIResponse.from_service({"success": False, "message": "Unknown plan type.", "error_code": "NOT_FOUND"})
        s = PlanSaveSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        finalize = s.validated_data.pop("finalize", False)
        reopen = s.validated_data.pop("reopen", False)
        # Popped so it cannot be mistaken for a header field; required by the
        # serializer, so a client that never sends it gets a 400 rather than a
        # wholesale grid write that erases what it never loaded (FR-W-030).
        expected_version = s.validated_data.pop("version")
        return APIResponse.from_service(
            PlanService.save_plan(
                request.user,
                community_id,
                service_kind,
                s.validated_data,
                finalize=finalize,
                reopen=reopen,
                expected_version=expected_version,
                ip=client_ip(request),
            )
        )


class AdvocacyPrefillView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["plans"], responses={200: None})
    def get(self, request):
        community_id = request.query_params.get("community")
        if not community_id:
            return APIResponse.from_service({"success": False, "message": "A community query parameter is required.", "error_code": "VALIDATION_ERROR"})
        return APIResponse.from_service(PrefillService.advocacy_prefill(request.user, community_id))


class TransitionPrefillView(APIView):
    """Action Plan → Transition Road Map activity auto-population (W-BE-012)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["plans"], responses={200: None})
    def get(self, request):
        community_id = request.query_params.get("community")
        if not community_id:
            return APIResponse.from_service({"success": False, "message": "A community query parameter is required.", "error_code": "VALIDATION_ERROR"})
        return APIResponse.from_service(PrefillService.transition_prefill(request.user, community_id))


# --- MOB-13 DIP planner ---------------------------------------------------- #
_DIP_FILTERS = ("project", "status", "search", "round_type", "year", "state", "lga", "ward")


class DIPsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dip"], responses={200: None})
    def get(self, request):
        filters = {k: request.query_params[k] for k in _DIP_FILTERS if request.query_params.get(k)}
        return APIResponse.from_service(DIPService.list_dips(request.user, filters))

    @extend_schema(tags=["dip"], request=DIPCreateSerializer, responses={201: None})
    def post(self, request):
        s = DIPCreateSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(DIPService.create_dip(request.user, s.validated_data, ip=client_ip(request)))


class DIPDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dip"], responses={200: None})
    def get(self, request, dip_id):
        return APIResponse.from_service(DIPService.get_dip(request.user, dip_id))

    @extend_schema(tags=["dip"], request=DIPUpdateSerializer, responses={200: None})
    def patch(self, request, dip_id):
        s = DIPUpdateSerializer(data=request.data, partial=True)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(DIPService.update_dip(request.user, dip_id, s.validated_data, ip=client_ip(request)))

    @extend_schema(tags=["dip"], responses={200: None})
    def delete(self, request, dip_id):
        return APIResponse.from_service(DIPService.delete_dip(request.user, dip_id, ip=client_ip(request)))


class DIPDaysView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dip"], request=DIPDaysSerializer, responses={200: None})
    def put(self, request, dip_id):
        s = DIPDaysSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(DIPService.save_days(request.user, dip_id, s.validated_data["days"], ip=client_ip(request)))


class DIPAssigneesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dip"], responses={200: None})
    def get(self, request, dip_id):
        return APIResponse.from_service(DIPService.assignees(request.user, dip_id))


class DIPDayOutcomeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dip"], request=DIPDayOutcomeSerializer, responses={200: None})
    def patch(self, request, dip_id, day_id):
        s = DIPDayOutcomeSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(DIPService.record_day_outcome(request.user, dip_id, day_id, s.validated_data, ip=client_ip(request)))


class DIPDayAssignmentView(APIView):
    """Who carries one day out (W-MOB13-070) — editable after sign-off, unlike the
    day list. See `DIPService.assign_day` for why that distinction has to exist."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dip"], request=DIPDayAssignmentSerializer, responses={200: None})
    def patch(self, request, dip_id, day_id):
        s = DIPDayAssignmentSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(DIPService.assign_day(request.user, dip_id, day_id, str(s.validated_data["assigned_to"]), ip=client_ip(request)))


class DIPPlacesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dip"], request=DIPPlacesSerializer, responses={200: None})
    def put(self, request, dip_id):
        s = DIPPlacesSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(DIPService.save_places(request.user, dip_id, s.validated_data["places"], ip=client_ip(request)))


class DIPSubmitView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dip"], responses={200: None})
    def post(self, request, dip_id):
        return APIResponse.from_service(DIPService.submit(request.user, dip_id, ip=client_ip(request)))


class DIPApproveView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dip"], request=DIPApproveSerializer, responses={200: None})
    def post(self, request, dip_id):
        s = DIPApproveSerializer(data=request.data)
        if not s.is_valid():
            return APIResponse.validation_error(s.errors)
        return APIResponse.from_service(DIPService.approve(request.user, dip_id, s.validated_data["role"], ip=client_ip(request)))


class CommunityPlanImportView(APIView):
    """Phase 52 — a plan grid's rows from a filled-in template. Dry run by default;
    `?commit=1` appends the rows through the plan's ordinary save."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["plans"], request=None, responses={200: None})
    def post(self, request, community_id, kind):
        service_kind = _PLAN_KINDS.get(kind)
        if not service_kind:
            return APIResponse.from_service({"success": False, "message": "Unknown plan type.", "error_code": "NOT_FOUND"})
        rows, commit, source, error = import_rows_from_request(request)
        if error:
            return error
        return APIResponse.from_service(PlanImportService.import_rows(request.user, community_id, service_kind, rows, commit, ip=client_ip(request), source=source))


class CommunityPlanImportTemplateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["plans"], responses={200: None})
    def get(self, request, community_id, kind):
        service_kind = _PLAN_KINDS.get(kind)
        if not service_kind:
            return APIResponse.from_service({"success": False, "message": "Unknown plan type.", "error_code": "NOT_FOUND"})
        return stream_file(PlanImportService.build_template(request.user, community_id, service_kind))


class DIPDayImportView(APIView):
    """Phase 52 — a draft DIP's days from a filled-in template. Dry run by default;
    `?commit=1` adds the days."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dip"], request=None, responses={200: None})
    def post(self, request, dip_id):
        rows, commit, source, error = import_rows_from_request(request)
        if error:
            return error
        return APIResponse.from_service(DIPDayImportService.import_rows(request.user, dip_id, rows, commit, ip=client_ip(request), source=source))


class DIPDayImportTemplateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["dip"], responses={200: None})
    def get(self, request, dip_id):
        return stream_file(DIPDayImportService.build_template(request.user, dip_id))
