"""A field worker adds an activity to a community's Action Plan (W-MOB08-040).

MOB-08 was web-only, so a field worker who saw an unplanned activity had nowhere to
put it. It is now an ordinary schema-driven capture: through the review gate, and on
approval appended to the community's plan.

The last hop — the plan row reaching the MON-01 tracker — is asserted in
`monitoring/tests/test_tracker_plan_sync.py`, because `mobilization` sits below
`monitoring` in the import layers and may not reach up to it, tests included.
"""

import pytest

from forms_engine.services import FormsEngineService
from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from mobilization.enums import PlanStatus
from mobilization.models import ActionPlan
from mobilization.plan_schemas import ROW_ID_KEY
from mobilization.services import PlanService, materialize_action_plan_activity, register_mobilization_materializers
from projects.tests.factories import make_community
from workflow.services import WorkflowService
from workflow.tests.factories import SubmissionFactory

pytestmark = pytest.mark.django_db

TOOL = "mob08_activity"
PAYLOAD = {
    "activity": "Door-to-door sensitisation",
    "objective": "Reach refusal households",
    "responsible_person_team": "Ward team B",
    "timeline": "Q3",
    "status": "planned",
    "mov": "Visit log",
}


def _reviewer():
    return user_with_permissions(Permission.REVIEW_SUBMISSIONS)


def _editor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING, Permission.MANAGE_ORGANIZATION)


def _capture(community, payload=None):
    return SubmissionFactory(tool_code=TOOL, community=community, project=community.project, payload={**PAYLOAD, **(payload or {}), "community": str(community.id)})


def _approve(community, payload=None):
    register_mobilization_materializers()
    sub = _capture(community, payload)
    WorkflowService.review(_reviewer(), sub.id, "approve")
    return sub


# --- the document ----------------------------------------------------------- #


def test_the_document_is_published_so_a_handset_can_push_it():
    """`create_submission` refuses a tool_code with no published schema, so an
    unpublished document means the capture is rejected at ingest."""
    from django.core.management import call_command

    call_command("seed_form_schemas")
    assert FormsEngineService.has_published(TOOL, 1) is True


# --- the capture reaches the plan ------------------------------------------- #


def test_an_approved_activity_is_appended_to_the_plan():
    community = make_community()
    _approve(community)

    plan = ActionPlan.objects.get(community_id=community.id)
    assert len(plan.rows) == 1
    row = plan.rows[0]
    assert row["activity"] == "Door-to-door sensitisation"
    assert row["responsible_person_team"] == "Ward team B"
    assert row[ROW_ID_KEY]
    assert row["provenance"]["source"] == "mobile"


def test_an_unreviewed_capture_contributes_nothing():
    """The review gate: only approval materializes (architecture §7.5)."""
    community = make_community()
    register_mobilization_materializers()
    _capture(community)
    assert ActionPlan.objects.filter(community_id=community.id).exists() is False


def test_a_rejected_capture_contributes_nothing():
    community = make_community()
    register_mobilization_materializers()
    sub = _capture(community)
    WorkflowService.review(_reviewer(), sub.id, "reject", reason_code="duplicate")
    assert ActionPlan.objects.filter(community_id=community.id).exists() is False


def test_materialization_is_idempotent():
    community = make_community()
    sub = _approve(community)

    materialize_action_plan_activity(sub)
    plan = ActionPlan.objects.get(community_id=community.id)
    assert len(plan.rows) == 1, "a replay must update in place, not append a second row"


def test_a_replay_keeps_the_same_row_id():
    community = make_community()
    sub = _approve(community)
    first = ActionPlan.objects.get(community_id=community.id).rows[0][ROW_ID_KEY]

    materialize_action_plan_activity(sub)
    assert ActionPlan.objects.get(community_id=community.id).rows[0][ROW_ID_KEY] == first


def test_a_capture_with_no_community_is_skipped_not_raised():
    register_mobilization_materializers()
    sub = SubmissionFactory(tool_code=TOOL, community=None, payload=dict(PAYLOAD))
    materialize_action_plan_activity(sub)  # must not raise
    assert ActionPlan.objects.count() == 0


# --- what it does to the plan's publication state --------------------------- #


def test_a_final_plan_gains_the_row_and_stays_final():
    """Flipping to DRAFT would cut the community out of the tracker seed and the
    prefill because one field worker added one activity."""
    editor, community = _editor(), make_community()
    PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Existing"}]}, finalize=True)

    _approve(community)
    plan = ActionPlan.objects.get(community_id=community.id)
    assert plan.status == PlanStatus.FINAL
    assert len(plan.rows) == 2
    # …so it is eligible for the tracker immediately.
    activities = [r["activity"] for r in PlanService.action_plan_rows_for_tracker(editor, community.id)]
    assert "Door-to-door sensitisation" in activities


def test_a_community_with_no_plan_gets_a_draft_and_waits_for_a_manager():
    """The review gate cuts both ways: an unfinalized plan feeds nothing."""
    editor, community = _editor(), make_community()
    _approve(community)

    plan = ActionPlan.objects.get(community_id=community.id)
    assert plan.status == PlanStatus.DRAFT
    assert PlanService.action_plan_rows_for_tracker(editor, community.id) == []


def test_the_field_row_survives_a_web_save_with_its_identity_and_provenance():
    editor, community = _editor(), make_community()
    PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Existing"}]}, finalize=True)
    _approve(community)

    plan = PlanService.get_plan(editor, community.id, "action")["data"]
    field_row = next(r for r in plan["rows"] if r["activity"] == "Door-to-door sensitisation")
    saved = PlanService.save_plan(editor, community.id, "action", {"rows": plan["rows"]}, expected_version=plan["version"])["data"]

    kept = next(r for r in saved["rows"] if r["activity"] == "Door-to-door sensitisation")
    assert kept[ROW_ID_KEY] == field_row[ROW_ID_KEY]
    assert kept["provenance"]["source"] == "mobile"


def test_the_version_bump_makes_a_stale_web_save_conflict_instead_of_erasing_it():
    """The interlock. Without it the next autosave from an editor who loaded before
    the approval would erase the field worker's row and report success."""
    editor, community = _editor(), make_community()
    before = PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Existing"}]}, finalize=True)["data"]

    _approve(community)

    stale = PlanService.save_plan(editor, community.id, "action", {"rows": before["rows"]}, expected_version=before["version"])
    assert stale["error_code"] == "STALE_PLAN_VERSION"
    assert len(ActionPlan.objects.get(community_id=community.id).rows) == 2
