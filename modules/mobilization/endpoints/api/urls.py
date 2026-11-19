"""
Mobilization routes, mounted at bare /api/v1/ (see config/urls.py), so paths
here carry their full prefix. SRD §5.3: /screenings and
/communities/{id}/stakeholders. The /communities/{id}/stakeholder-matrix and
export routes are owned by the reporting module.
"""

from django.urls import path

from .endpoints import (
    DIPDayImportTemplateView,
    DIPDayImportView,
    AdvocacyPrefillView,
    TransitionPrefillView,
    DIPsView,
    DIPDetailView,
    DIPDayAssignmentView,
    DIPDayOutcomeView,
    DIPAssigneesView,
    DIPDaysView,
    DIPPlacesView,
    DIPSubmitView,
    DIPApproveView,
    CommunityNeedsAssessmentsView,
    CommunityPlanImportTemplateView,
    CommunityPlanImportView,
    CommunityPlanView,
    CommunityPrioritizationsView,
    CommunityProblemAnalysesView,
    CommunityProblemTreesView,
    CommunityResourcesView,
    CommunityStakeholdersView,
    NeedsAssessmentDetailView,
    ProblemTreeDetailView,
    ProblemTreeRootCausesView,
    ScoringPreviewView,
    ScreeningDetailView,
    ScreeningsView,
    StakeholderDetailView,
    WeightSetsView,
)

urlpatterns = [
    path("screenings", ScreeningsView.as_view(), name="screenings"),
    path("screenings/<uuid:screening_id>", ScreeningDetailView.as_view(), name="screening-detail"),
    path("communities/<uuid:community_id>/stakeholders", CommunityStakeholdersView.as_view(), name="community-stakeholders"),
    path("communities/<uuid:community_id>/stakeholders/<uuid:stakeholder_id>", StakeholderDetailView.as_view(), name="stakeholder-detail"),
    # MOB-09 / MOB-10
    path("communities/<uuid:community_id>/needs-assessments", CommunityNeedsAssessmentsView.as_view(), name="community-needs"),
    path("communities/<uuid:community_id>/needs-assessments/<uuid:assessment_id>", NeedsAssessmentDetailView.as_view(), name="needs-detail"),
    path("communities/<uuid:community_id>/prioritizations", CommunityPrioritizationsView.as_view(), name="community-prioritizations"),
    # Scoring settings (W-MOB09-040)
    path("scoring/weightsets", WeightSetsView.as_view(), name="scoring-weightsets"),
    path("scoring/preview", ScoringPreviewView.as_view(), name="scoring-preview"),
    # MOB-07 / MOB-11 / MOB-12
    path("communities/<uuid:community_id>/resources", CommunityResourcesView.as_view(), name="community-resources"),
    path("communities/<uuid:community_id>/problem-trees", CommunityProblemTreesView.as_view(), name="community-problem-trees"),
    path("communities/<uuid:community_id>/problem-trees/root-causes", ProblemTreeRootCausesView.as_view(), name="problem-tree-root-causes"),
    path("problem-trees/<uuid:tree_id>", ProblemTreeDetailView.as_view(), name="problem-tree-detail"),
    path("communities/<uuid:community_id>/problem-analyses", CommunityProblemAnalysesView.as_view(), name="community-problem-analyses"),
    # MOB-08/14/15 + MOB-16/17/18/19 web-owned plan grids (SRD §5.3 plan route table)
    path("plans/advocacy/prefill", AdvocacyPrefillView.as_view(), name="advocacy-prefill"),
    path("plans/transition/prefill", TransitionPrefillView.as_view(), name="transition-prefill"),
    path("communities/<uuid:community_id>/plans/<str:kind>", CommunityPlanView.as_view(), name="community-plan"),
    path("communities/<uuid:community_id>/plans/<str:kind>/import", CommunityPlanImportView.as_view(), name="community-plan-import"),
    path("communities/<uuid:community_id>/plans/<str:kind>/import/template.xlsx", CommunityPlanImportTemplateView.as_view(), name="community-plan-import-template"),
    # MOB-13 DIP planner (SRD §5.3): /dip · /dip/{id}/days · /places · /submit · /approve
    path("dip", DIPsView.as_view(), name="dips"),
    path("dip/<uuid:dip_id>", DIPDetailView.as_view(), name="dip-detail"),
    path("dip/<uuid:dip_id>/days", DIPDaysView.as_view(), name="dip-days"),
    path("dip/<uuid:dip_id>/days/import", DIPDayImportView.as_view(), name="dip-days-import"),
    path("dip/<uuid:dip_id>/days/import/template.xlsx", DIPDayImportTemplateView.as_view(), name="dip-days-import-template"),
    path("dip/<uuid:dip_id>/assignees", DIPAssigneesView.as_view(), name="dip-assignees"),
    path("dip/<uuid:dip_id>/days/<uuid:day_id>/outcome", DIPDayOutcomeView.as_view(), name="dip-day-outcome"),
    path("dip/<uuid:dip_id>/days/<uuid:day_id>/assignment", DIPDayAssignmentView.as_view(), name="dip-day-assignment"),
    path("dip/<uuid:dip_id>/places", DIPPlacesView.as_view(), name="dip-places"),
    path("dip/<uuid:dip_id>/submit", DIPSubmitView.as_view(), name="dip-submit"),
    path("dip/<uuid:dip_id>/approve", DIPApproveView.as_view(), name="dip-approve"),
]
