"""A field worker adds an activity to a community's Transition Road Map (W-MOB18-020).

The MOB-08 story, one component over: MOB-18 was web-only, so a handover activity
noticed in the field had nowhere to go. It is now an ordinary schema-driven capture —
through the review gate, and on approval appended to the community's roadmap.

Two things differ from MOB-08 and both are asserted here rather than assumed. The
capture carries a **month range as one object**, which the materializer splits into the
roadmap's `timeline_start`/`timeline_end` columns; and there is **no status**, because a
roadmap row has no status column and MON-03 seeds every row `planned` itself.

The last hop — the roadmap row reaching the MON-03 tracker — is asserted in
`monitoring/tests/test_tracker_plan_sync.py`, because `mobilization` sits below
`monitoring` in the import layers and may not reach up to it, tests included.
"""

import pytest

from forms_engine.services import FormsEngineService
from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from mobilization.enums import PlanStatus
from mobilization.models import TransitionRoadmap
from mobilization.plan_schemas import ROW_ID_KEY
from mobilization.services import PlanService, materialize_transition_roadmap_activity, register_mobilization_materializers
from projects.tests.factories import make_community
from workflow.services import WorkflowService
from workflow.tests.factories import SubmissionFactory

pytestmark = pytest.mark.django_db

TOOL = "mob18_activity"
PAYLOAD = {
    "activity": "Hand over the cold chain register",
    "description_of_action": "Transfer custody to the LGA store keeper",
    "transition_milestone": "Cold chain independence",
    "responsible_persons_team": "LGA team",
    "timeline": {"start": "2026-09", "end": "2026-11"},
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


def test_the_document_asks_for_the_timeline_as_one_range():
    """The contract's first use of `date_range`, and the shape the split depends on.

    If this ever became two string properties the materializer below would silently
    write blanks, so the document and the materializer are pinned together.
    """
    from django.core.management import call_command

    call_command("seed_form_schemas")
    document = FormsEngineService.get_schema(_editor(), TOOL)["data"]["document"]

    assert document["properties"]["timeline"]["type"] == "object"
    field = next(f for s in document["render"]["sections"] for f in s["fields"] if f["id"] == "timeline")
    assert field["widget"] == "date_range"
    assert field["appearance"] == "month"
    # No status: a roadmap row has no such column, and MON-03 seeds `planned` itself.
    assert "status" not in document["properties"]


# --- the capture reaches the roadmap ---------------------------------------- #


def test_an_approved_activity_is_appended_to_the_roadmap():
    community = make_community()
    _approve(community)

    plan = TransitionRoadmap.objects.get(community_id=community.id)
    assert len(plan.rows) == 1
    row = plan.rows[0]
    assert row["activity"] == "Hand over the cold chain register"
    assert row["transition_milestone"] == "Cold chain independence"
    assert row["responsible_persons_team"] == "LGA team"
    assert row[ROW_ID_KEY]
    assert row["provenance"]["source"] == "mobile"
    assert row["provenance"]["tool"] == TOOL


def test_the_one_timeline_object_lands_as_the_roadmaps_two_columns():
    """The only place the capture's shape and the plan's shape meet."""
    community = make_community()
    _approve(community)

    row = TransitionRoadmap.objects.get(community_id=community.id).rows[0]
    assert row["timeline_start"] == "2026-09"
    assert row["timeline_end"] == "2026-11"
    # And the object itself does not leak into the grid as a phantom column.
    assert "timeline" not in row


def test_a_missing_timeline_lands_as_two_blanks_rather_than_a_crash():
    """It is optional in the document, and the grid's columns are strings."""
    community = make_community()
    _approve(community, {"timeline": {}})

    row = TransitionRoadmap.objects.get(community_id=community.id).rows[0]
    assert row["timeline_start"] == ""
    assert row["timeline_end"] == ""


def test_an_unreviewed_capture_contributes_nothing():
    """The review gate: only approval materializes (architecture §7.5)."""
    community = make_community()
    register_mobilization_materializers()
    _capture(community)
    assert TransitionRoadmap.objects.filter(community_id=community.id).exists() is False


def test_a_rejected_capture_contributes_nothing():
    community = make_community()
    register_mobilization_materializers()
    sub = _capture(community)
    WorkflowService.review(_reviewer(), sub.id, "reject", reason_code="duplicate")
    assert TransitionRoadmap.objects.filter(community_id=community.id).exists() is False


def test_materialization_is_idempotent():
    community = make_community()
    sub = _approve(community)

    materialize_transition_roadmap_activity(sub)
    plan = TransitionRoadmap.objects.get(community_id=community.id)
    assert len(plan.rows) == 1, "a replay must update in place, not append a second row"


# --- what it must not disturb ----------------------------------------------- #


def test_a_finalized_roadmap_gains_a_row_and_stays_finalized():
    """The property the whole materializer is built around.

    Everything downstream filters on FINAL — MON-03's seeding reads only a FINAL
    roadmap — so un-publishing the plan to add one approved activity would cut the
    community out of the tracker entirely.
    """
    editor = _editor()
    community = make_community()
    PlanService.save_plan(editor, community.id, "transition", {"rows": [{"activity": "Existing handover step"}]}, finalize=True)

    _approve(community)

    plan = TransitionRoadmap.objects.get(community_id=community.id)
    assert plan.status == PlanStatus.FINAL
    assert len(plan.rows) == 2


def test_a_community_with_no_roadmap_gets_a_draft_one():
    """Stated rather than hidden: the activity then waits for a manager to finalize
    before it can reach MON-03. That is the review gate, not a fault."""
    community = make_community()
    _approve(community)

    plan = TransitionRoadmap.objects.get(community_id=community.id)
    assert plan.status == PlanStatus.DRAFT


def test_the_plan_version_bumps_so_a_stale_web_editor_is_refused():
    """The interlock. Without it, a grid loaded before the approval would erase this
    row on its next autosave and nothing would say so."""
    editor = _editor()
    community = make_community()
    PlanService.save_plan(editor, community.id, "transition", {"rows": []}, finalize=False)
    before = TransitionRoadmap.objects.get(community_id=community.id).version

    _approve(community)

    after = TransitionRoadmap.objects.get(community_id=community.id)
    assert after.version > before
    stale = PlanService.save_plan(editor, community.id, "transition", {"rows": []}, expected_version=before)
    assert stale["error_code"] == "STALE_PLAN_VERSION"


# --------------------------------------------------------------------------- #
# The range reaching MON-03's single `timeline` column
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "start,end,expected",
    [
        ("2026-09", "2026-11", "2026-09 – 2026-11"),
        # One month, said once. "2026-09 – 2026-09" is noise, not precision.
        ("2026-09", "2026-09", "2026-09"),
        # Half a range is still an answer: the roadmap's two columns are both optional,
        # and a row with only a start month is ordinary rather than broken.
        ("2026-09", "", "2026-09"),
        ("", "2026-11", "2026-11"),
        ("", "", ""),
        # Stored order, never reordered. `date_range` refuses this at capture, so a
        # reversed pair means somebody typed it into the web grid — worth seeing rather
        # than silently tidying into something the plan does not say.
        ("2026-11", "2026-09", "2026-11 – 2026-09"),
    ],
)
def test_the_roadmaps_month_range_survives_the_collapse_into_one_column(start, end, expected):
    """MON-03's grid carries `timeline` as one free-text column — it predates MOB-18's
    range by a phase — so the two halves have to meet somewhere.

    They meet in the projection, and until phase 34 they did not: it read
    `timeline_start or timeline_end`, so a Sep–Nov activity reached the tracker, and the
    handset, as "2026-09". Not a crash and not a validation failure — the plan's own
    dates quietly halved on the screen of the person doing the work.
    """
    editor = _editor()
    community = make_community()
    PlanService.save_plan(
        editor,
        community.id,
        "transition",
        {"rows": [{"activity": "Hand over the register", "timeline_start": start, "timeline_end": end}]},
        finalize=True,
    )

    rows = PlanService.transition_roadmap_rows_for_tracker(editor, community.id)

    assert [r["timeline"] for r in rows] == [expected]
