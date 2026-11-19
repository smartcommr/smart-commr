"""MON-02 supervision visits, MON-03 transition tracker, MON-04 attendance
(W-MON-02/03/04, FR-W-061). Service-level tests."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from mobilization.services import PlanService
from monitoring.services import AttendanceService, SupervisionVisitService, TransitionTrackerService
from projects.tests.factories import make_community

pytestmark = pytest.mark.django_db


def _editor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING, Permission.REVIEW_SUBMISSIONS)


# --- MON-02 supervision --------------------------------------------------- #
def test_supervision_visit_has_fixed_13_areas_and_compliance_strip():
    editor = _editor()
    community = make_community()
    focus = [
        {"area": "community_mobilization_process", "status": "done", "observations": "Good turnout"},
        {"area": "mitigations", "status": "not_done", "follow_up_action": "Draft mitigation plan"},
    ]
    res = SupervisionVisitService.create(editor, community.id, {"visit_date": "2026-07-01", "supervisors": "A. Bello", "focus_areas": focus})
    assert res["success"]
    data = res["data"]
    assert len(data["focus_areas"]) == 13  # normalized to the fixed grid
    assert data["compliance"] == {"done": 1, "not_done": 1, "not_applicable": 0}
    assert data["open_follow_ups"] == [{"area": "mitigations", "follow_up_action": "Draft mitigation plan"}]


def test_supervision_review_is_audited_and_recorded():
    editor = _editor()
    community = make_community()
    # A visit assessing nothing is refused on both doors now (M-MON02-010), so this
    # fixture assesses one area — which is what a handset would have sent all along.
    visit = SupervisionVisitService.create(
        editor, community.id, {"visit_date": "2026-07-01", "focus_areas": [{"area": "mitigations", "status": "done"}]}
    )["data"]
    res = SupervisionVisitService.mark_reviewed(editor, visit["id"], {"name": "M. Sani", "designation": "Coordinator", "date": "2026-07-02"})
    assert res["success"]
    assert res["data"]["reviewed_by"]["name"] == "M. Sani"


def test_supervision_create_requires_manage_monitoring():
    plain = UserFactory()
    community = make_community()
    # No focus areas needed: permission is refused before the content check runs, and
    # asserting the *order* is the point — a caller who may not do this at all must not
    # learn anything about the payload's validity.
    res = SupervisionVisitService.create(plain, community.id, {"visit_date": "2026-07-01"})
    assert not res["success"] and res["error_code"] == "FORBIDDEN"


def test_open_follow_ups_aggregates_across_visits():
    editor = _editor()
    community = make_community()
    SupervisionVisitService.create(editor, community.id, {"visit_date": "2026-07-01", "focus_areas": [{"area": "challenges_encountered", "status": "not_done", "follow_up_action": "Escalate"}]})
    res = SupervisionVisitService.open_follow_ups(editor, community.id)
    assert res["success"] and len(res["data"]) == 1
    assert res["data"][0]["follow_up_action"] == "Escalate"


# --- MON-03 transition tracker -------------------------------------------- #
def test_transition_tracker_seeds_from_approved_roadmap_and_sync_is_idempotent():
    editor = _editor()
    community = make_community()
    PlanService.save_plan(editor, community.id, "transition", {"rows": [{"activity": "Hand over cold chain", "responsible_persons_team": "LGA team", "timeline_start": "2026-08"}]}, finalize=True)

    created = TransitionTrackerService.create(editor, community.id)
    assert created["success"]
    assert len(created["data"]["rows"]) == 1
    row = created["data"]["rows"][0]
    assert row["activity"] == "Hand over cold chain"
    assert row["source_link"]["tool"] == "mob18_transition"

    # Add a new roadmap activity, then sync-rows pulls only the new one (no dupes).
    PlanService.save_plan(
        editor,
        community.id,
        "transition",
        {"rows": [{"activity": "Hand over cold chain"}, {"activity": "Transfer records"}]},
        finalize=True,
    )
    synced = TransitionTrackerService.sync_rows(editor, community.id)
    assert synced["success"]
    activities = sorted(r["activity"] for r in synced["data"]["rows"])
    assert activities == ["Hand over cold chain", "Transfer records"]
    # Second sync is a no-op.
    again = TransitionTrackerService.sync_rows(editor, community.id)
    assert len(again["data"]["rows"]) == 2


def test_transition_row_patch_uses_shared_row_core():
    editor = _editor()
    community = make_community()
    PlanService.save_plan(editor, community.id, "transition", {"rows": [{"activity": "Hand over cold chain"}]}, finalize=True)
    tracker = TransitionTrackerService.create(editor, community.id)["data"]
    row = tracker["rows"][0]
    res = TransitionTrackerService.patch_row(editor, community.id, row["row_id"], 1, {"status": "completed", "follow_up_action": "Signed off"})
    assert res["success"]
    assert res["data"]["row"]["row_version"] == 2
    assert res["data"]["row"]["status"] == "completed"


# --- MON-04 attendance ---------------------------------------------------- #
def test_attendance_session_flags_in_session_duplicates():
    editor = _editor()
    community = make_community()
    attendees = [
        {"full_name": "Amina Yusuf", "sex": "female", "phone": "08031234567", "designation": "CHW"},
        {"full_name": "amina  yusuf", "sex": "female", "phone": "0803 123 4567", "designation": "CHW"},  # same name+phone
        {"full_name": "Bala Musa", "sex": "male", "phone": "08037654321"},
    ]
    res = AttendanceService.create(editor, {"activity_title": "OPV sensitization", "community": str(community.id), "attendees": attendees})
    assert res["success"]
    rows = res["data"]["attendees"]
    assert len(rows) == 3
    assert res["data"]["attendee_count"] == 3
    dupes = [r for r in rows if r["possible_duplicate"]]
    assert len(dupes) == 1  # the second Amina row flags


def test_attendance_committed_sessions_listed_for_evidence_picker():
    editor = _editor()
    community = make_community()
    AttendanceService.create(editor, {"activity_title": "Community dialogue", "community": str(community.id), "attendees": [{"full_name": "X", "phone": "08030000000"}]})
    res = AttendanceService.committed_for_community(editor, community.id)
    assert res["success"] and len(res["data"]) == 1
    assert res["data"][0]["activity_title"] == "Community dialogue"


def test_attendance_create_requires_manage_monitoring():
    plain = UserFactory()
    res = AttendanceService.create(plain, {"activity_title": "X"})
    assert not res["success"] and res["error_code"] == "FORBIDDEN"


def test_attendance_materializer_is_idempotent():
    """Re-running the materializer for the same submission never duplicates
    (keyed on source_submission_id). Uses a stub carrier to avoid importing
    workflow.models across the layer boundary."""
    import uuid
    from types import SimpleNamespace

    from monitoring.services import materialize_attendance

    editor = _editor()
    community = make_community()
    sub = SimpleNamespace(
        id=uuid.uuid4(),
        payload={"community": str(community.id), "activity_title": "Once", "attendees": [{"full_name": "A", "phone": "08030000000"}]},
        created_by=editor,
        community_id=community.id,
        project_id=None,
    )
    materialize_attendance(sub)
    materialize_attendance(sub)  # second run
    sessions = AttendanceService.list_sessions(editor, community.id)["data"]
    assert len(sessions) == 1


# --- monitoring dashboard aggregate --------------------------------------- #
def test_monitoring_dashboard_project_summary():
    from monitoring.services import MonitoringDashboardService

    editor = _editor()
    community = make_community()
    project_id = community.project_id
    # A supervision visit with an open follow-up + an attendance session.
    SupervisionVisitService.create(editor, community.id, {"visit_date": "2026-07-01", "focus_areas": [{"area": "mitigations", "status": "not_done", "follow_up_action": "Escalate"}]})
    AttendanceService.create(editor, {"activity_title": "Dialogue", "community": str(community.id), "attendees": [{"full_name": "A", "phone": "08030000000"}]})

    res = MonitoringDashboardService.project_summary(editor, project_id)
    assert res["success"]
    assert res["data"]["supervision_visits"] == 1
    assert res["data"]["open_follow_ups"] == 1
    assert res["data"]["attendance_sessions"] == 1
    assert res["data"]["attendees"] == 1
