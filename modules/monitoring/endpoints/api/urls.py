"""
Monitoring routes, mounted at bare /api/v1/ (see config/urls.py), so paths here
carry their full prefix. SRD §5.3: living trackers (MON-01/03/05) and their
row-scoped updates; MON-05 dissemination checklists.
"""

from django.urls import path

from .endpoints import (
    AttendanceExtractCommitView,
    AttendanceExtractDetailView,
    AttendanceExtractDigitizeView,
    AttendanceExtractPageDetailView,
    AttendanceExtractPagesView,
    AttendanceExtractRejectView,
    AttendanceExtractsView,
    AttendanceSessionDetailView,
    AttendanceActivityRowsView,
    AttendanceSessionsView,
    AttendanceSheetsView,
    CampaignDayDetailView,
    DisseminationChecklistRowView,
    DisseminationChecklistRowsView,
    DisseminationChecklistView,
    DisseminationChecklistsView,
    NonComplianceRecordDetailView,
    NonComplianceRecordsView,
    ImplementationTrackerHistoryView,
    ImplementationTrackerRowsView,
    ImplementationTrackerSyncRowsView,
    ImplementationTrackerRowView,
    ImplementationTrackerView,
    OpenFollowUpsView,
    SupervisionVisitDetailView,
    SupervisionVisitReviewView,
    SupervisionVisitsView,
    TallyReportFiltersView,
    TallyReportView,
    TallyRevisitSummaryView,
    TallySheetDetailView,
    TallySheetsView,
    TallySignOffView,
    TransitionTrackerHistoryView,
    TransitionTrackerRowsView,
    TransitionTrackerRowView,
    TransitionTrackerSyncRowsView,
    TransitionTrackerView,
)

urlpatterns = [
    # MON-01 Implementation Plan Tracker (living tracker; web grid + mobile row deltas)
    path("communities/<uuid:community_id>/trackers/implementation", ImplementationTrackerView.as_view(), name="implementation-tracker"),
    path("communities/<uuid:community_id>/trackers/implementation/rows", ImplementationTrackerRowsView.as_view(), name="implementation-tracker-rows"),
    path("communities/<uuid:community_id>/trackers/implementation/sync-rows", ImplementationTrackerSyncRowsView.as_view(), name="implementation-tracker-sync-rows"),
    path("communities/<uuid:community_id>/trackers/implementation/rows/<uuid:row_id>", ImplementationTrackerRowView.as_view(), name="implementation-tracker-row"),
    path("communities/<uuid:community_id>/trackers/implementation/history", ImplementationTrackerHistoryView.as_view(), name="implementation-tracker-history"),
    # MON-03 Program Transition Tracker (living tracker; MOB-18 prefill + sync-rows are
    # web-only and manager-invoked, but the rows themselves reach mobile as deltas)
    path("communities/<uuid:community_id>/trackers/transition", TransitionTrackerView.as_view(), name="transition-tracker"),
    path("communities/<uuid:community_id>/trackers/transition/rows", TransitionTrackerRowsView.as_view(), name="transition-tracker-rows"),
    path("communities/<uuid:community_id>/trackers/transition/rows/<uuid:row_id>", TransitionTrackerRowView.as_view(), name="transition-tracker-row"),
    path("communities/<uuid:community_id>/trackers/transition/sync-rows", TransitionTrackerSyncRowsView.as_view(), name="transition-tracker-sync-rows"),
    path("communities/<uuid:community_id>/trackers/transition/history", TransitionTrackerHistoryView.as_view(), name="transition-tracker-history"),
    # MON-02 Monitoring & Supervision Checklist (one-shot; web create + mobile materializer)
    path("communities/<uuid:community_id>/supervision-visits", SupervisionVisitsView.as_view(), name="supervision-visits"),
    path("communities/<uuid:community_id>/open-follow-ups", OpenFollowUpsView.as_view(), name="open-follow-ups"),
    path("supervision-visits/<uuid:visit_id>", SupervisionVisitDetailView.as_view(), name="supervision-visit-detail"),
    path("supervision-visits/<uuid:visit_id>/review", SupervisionVisitReviewView.as_view(), name="supervision-visit-review"),
    # MON-04 Attendance Template (relational rows; web direct entry + mobile materializer)
    path("attendance-sessions", AttendanceSessionsView.as_view(), name="attendance-sessions"),
    # The activity picker's options. Above the `<uuid:session_id>` route so a literal
    # path segment is never read as a session id.
    path("attendance-sessions/activity-rows", AttendanceActivityRowsView.as_view(), name="attendance-activity-rows"),
    path("attendance-sessions/<uuid:session_id>", AttendanceSessionDetailView.as_view(), name="attendance-session-detail"),
    # MON-04 path (c), device half — a handset parks a photographed sheet for a
    # reviewer (M-MON04-030). No Tier B and no MANAGE_MONITORING: parking evidence is
    # not an AI action, and the reviewer either types it in or asks the model below.
    path("attendance-sheets", AttendanceSheetsView.as_view(), name="attendance-sheets"),
    # MON-04 path (c) — AI Tier B paper digitization (SAD §13; hidden without Tier B)
    path("attendance-extracts", AttendanceExtractsView.as_view(), name="attendance-extracts"),
    path("attendance-extracts/<uuid:extract_id>", AttendanceExtractDetailView.as_view(), name="attendance-extract-detail"),
    path("attendance-extracts/<uuid:extract_id>/pages", AttendanceExtractPagesView.as_view(), name="attendance-extract-pages"),
    path("attendance-extracts/<uuid:extract_id>/pages/<uuid:page_id>", AttendanceExtractPageDetailView.as_view(), name="attendance-extract-page-detail"),
    path("attendance-extracts/<uuid:extract_id>/digitize", AttendanceExtractDigitizeView.as_view(), name="attendance-extract-digitize"),
    path("attendance-extracts/<uuid:extract_id>/commit", AttendanceExtractCommitView.as_view(), name="attendance-extract-commit"),
    path("attendance-extracts/<uuid:extract_id>/reject", AttendanceExtractRejectView.as_view(), name="attendance-extract-reject"),
    # REP-07 tally + REP-06 non-compliance (mobile capture; web review surfaces).
    # Read + review actions only — these records exist solely via approval (§7.5).
    path("tally-sheets", TallySheetsView.as_view(), name="tally-sheets"),
    path("tally-sheets/<uuid:tally_id>", TallySheetDetailView.as_view(), name="tally-sheet-detail"),
    path("tally-sheets/<uuid:tally_id>/sign-offs", TallySignOffView.as_view(), name="tally-sheet-sign-offs"),
    path("tally-sheets/<uuid:tally_id>/revisit-summary", TallyRevisitSummaryView.as_view(), name="tally-sheet-revisit-summary"),
    # W-REP-007.1 — the consolidated tally report and its filter vocabulary. Literals
    # beside the <uuid> route: a UUID converter never matches "report" or "filters",
    # so ordering is not load-bearing. The Excel of the same report is routed in
    # `reporting` (`tally-sheets/export`), which owns every export path.
    path("tally-sheets/report", TallyReportView.as_view(), name="tally-report"),
    path("tally-sheets/filters", TallyReportFiltersView.as_view(), name="tally-report-filters"),
    path("noncompliance-records", NonComplianceRecordsView.as_view(), name="noncompliance-records"),
    path("noncompliance-records/<uuid:record_id>", NonComplianceRecordDetailView.as_view(), name="noncompliance-record-detail"),
    path("dip-days/<uuid:day_id>/campaign", CampaignDayDetailView.as_view(), name="campaign-day-detail"),
    # MON-05 Program Dissemination Checklist (web-only, display-view-is-editor)
    path("dissemination-checklists", DisseminationChecklistsView.as_view(), name="dissemination-checklists"),
    # The detail route precedes the row routes for readability only — the path
    # segments are distinct, so ordering is not load-bearing here.
    path("dissemination-checklists/<uuid:checklist_id>", DisseminationChecklistView.as_view(), name="dissemination-checklist-detail"),
    path("dissemination-checklists/<uuid:checklist_id>/rows", DisseminationChecklistRowsView.as_view(), name="dissemination-checklist-rows"),
    path("dissemination-checklists/<uuid:checklist_id>/rows/<uuid:row_id>", DisseminationChecklistRowView.as_view(), name="dissemination-checklist-row"),
]
