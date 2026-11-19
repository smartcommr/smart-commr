"""MON-01 "Sync from action plan" (W-MON-01-040) and exact plan→tracker matching.

MON-01 seeded once, at tracker creation, so an activity added to the plan
afterwards never arrived — including one a field worker captured and a supervisor
approved. MON-03 has had this action since phase 17; these pin its MON-01
counterpart, and the identity matching both now share.
"""

import pytest

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import UserFactory, user_with_permissions
from mobilization.plan_schemas import ROW_ID_KEY
from mobilization.services import PlanService
from monitoring.services import ImplementationTrackerService
from projects.tests.factories import make_community
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db


def _manager():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING, Permission.MANAGE_ORGANIZATION)


def _plan(editor, community, rows, version=None):
    return PlanService.save_plan(editor, community.id, "action", {"rows": rows}, finalize=True, expected_version=version)["data"]


def _seeded_tracker(rows=None):
    editor, community = _manager(), make_community()
    plan = _plan(editor, community, rows or [{"activity": "Vaccinate under-5s", "status": "planned"}])
    tracker = ImplementationTrackerService.create(editor, community.id)["data"]
    return editor, community, plan, tracker


def _activities(data):
    return sorted(r["activity"] for r in data["rows"])


# --- the gap this closes ---------------------------------------------------- #


def test_an_activity_added_after_the_tracker_exists_reaches_it():
    editor, community, plan, tracker = _seeded_tracker()
    assert len(tracker["rows"]) == 1

    rows = plan["rows"] + [{"activity": "Household visits"}]
    _plan(editor, community, rows, version=plan["version"])

    synced = ImplementationTrackerService.sync_rows(editor, community.id)
    assert synced["success"]
    assert _activities(synced["data"]) == ["Household visits", "Vaccinate under-5s"]


def test_a_second_sync_adds_nothing():
    editor, community, plan, _ = _seeded_tracker()
    _plan(editor, community, plan["rows"] + [{"activity": "Household visits"}], version=plan["version"])

    ImplementationTrackerService.sync_rows(editor, community.id)
    again = ImplementationTrackerService.sync_rows(editor, community.id)
    assert len(again["data"]["rows"]) == 2
    assert "Synced 0" in again["message"]


def test_a_draft_plan_syncs_nothing():
    editor, community, plan, _ = _seeded_tracker()
    PlanService.save_plan(editor, community.id, "action", {"rows": plan["rows"] + [{"activity": "Draft only"}]}, reopen=True, expected_version=plan["version"])

    synced = ImplementationTrackerService.sync_rows(editor, community.id)
    assert len(synced["data"]["rows"]) == 1


# --- identity, which is the point ------------------------------------------- #


def test_the_seeded_row_records_the_plan_rows_identity():
    _, _, plan, tracker = _seeded_tracker()
    assert tracker["rows"][0]["source_link"]["plan_row_id"] == plan["rows"][0][ROW_ID_KEY]


def test_renaming_an_activity_does_not_append_a_duplicate():
    """The whole reason row ids exist: text matching would see a new activity."""
    editor, community, plan, _ = _seeded_tracker()
    renamed = [dict(plan["rows"][0], activity="Vaccinate all under-fives")]
    _plan(editor, community, renamed, version=plan["version"])

    synced = ImplementationTrackerService.sync_rows(editor, community.id)
    assert len(synced["data"]["rows"]) == 1


def test_a_legacy_row_without_an_id_is_adopted_not_duplicated():
    """Rows seeded before ids existed carry no plan_row_id. Adopting them on first
    sync makes the text-matching tier self-liquidating."""
    editor, community, plan, tracker = _seeded_tracker()

    # Simulate the pre-identity world: strip the link from the tracker row.
    from monitoring.models import ImplementationTracker

    row = ImplementationTracker.objects.get(community_id=community.id)
    row.rows = [dict(r, source_link={"tool": "mob08_action", "activity": r["activity"]}) for r in row.rows]
    row.save(update_fields=["rows"])

    synced = ImplementationTrackerService.sync_rows(editor, community.id)
    assert len(synced["data"]["rows"]) == 1, "adopted, not duplicated"
    assert synced["data"]["rows"][0]["source_link"]["plan_row_id"] == plan["rows"][0][ROW_ID_KEY]

    # …and now a rename is exact, because the id got back-filled.
    _plan(editor, community, [dict(plan["rows"][0], activity="Renamed")], version=plan["version"])
    assert len(ImplementationTrackerService.sync_rows(editor, community.id)["data"]["rows"]) == 1


def test_a_manually_added_row_is_adopted_when_the_plan_catches_up():
    editor, community, plan, _ = _seeded_tracker()
    ImplementationTrackerService.add_row(editor, community.id, {"activity": "Ward announcement"})

    _plan(editor, community, plan["rows"] + [{"activity": "Ward announcement"}], version=plan["version"])
    synced = ImplementationTrackerService.sync_rows(editor, community.id)

    assert len(synced["data"]["rows"]) == 2, "linked to the plan row, not duplicated"


def test_an_orphaned_link_is_re_adopted_rather_than_duplicated():
    """A client that re-sends the grid without echoing `row_id` makes the plan
    re-mint identity, orphaning the tracker's link. The sync must recognise the
    activity rather than append a second row for work already tracked."""
    editor, community, plan, _ = _seeded_tracker()
    _plan(editor, community, [{"activity": "Vaccinate under-5s"}], version=plan["version"])  # no row_id echoed

    synced = ImplementationTrackerService.sync_rows(editor, community.id)
    assert len(synced["data"]["rows"]) == 1


def test_two_plan_rows_sharing_a_name_consume_one_match_each():
    editor, community, plan, _ = _seeded_tracker()
    _plan(editor, community, plan["rows"] + [{"activity": "Vaccinate under-5s"}], version=plan["version"])

    synced = ImplementationTrackerService.sync_rows(editor, community.id)
    assert len(synced["data"]["rows"]) == 2, "one adopts, one appends — neither is dropped"


# --- provenance ------------------------------------------------------------- #


def test_synced_rows_get_history_and_adopted_rows_do_not():
    editor, community, plan, tracker = _seeded_tracker()
    _plan(editor, community, plan["rows"] + [{"activity": "Household visits"}], version=plan["version"])
    ImplementationTrackerService.sync_rows(editor, community.id)

    rows = ImplementationTrackerService.get(editor, community.id)["data"]["rows"]
    new_row = next(r for r in rows if r["activity"] == "Household visits")
    history = ImplementationTrackerService.row_history(editor, community.id, new_row["row_id"])["data"]
    assert [h["source"] for h in history] == ["plan_sync"]
    assert history[0]["diff"]["activity"] == {"from": None, "to": "Household visits"}

    # Adoption changes only `source_link`, which is structural — no version bump, so
    # no cached device copy is invalidated for a change no human made.
    assert next(r for r in rows if r["activity"] == "Vaccinate under-5s")["row_version"] == 1


# --- gates ------------------------------------------------------------------ #


def test_sync_requires_manage_monitoring():
    _, community, _, _ = _seeded_tracker()
    assert ImplementationTrackerService.sync_rows(UserFactory(), community.id)["error_code"] == "FORBIDDEN"


def test_sync_refuses_a_community_outside_the_callers_scope():
    """`_community` asked `get_community` alone — existence, not scope — so
    MANAGE_MONITORING plus a uuid reached any community on the instance (W-SYS-002)."""
    _, community, _, _ = _seeded_tracker()
    stranger = user_with_permissions(Permission.MANAGE_MONITORING, email="elsewhere@test.local")
    assign_geo_scope(stranger, state_id=WardFactory().lga.state_id)

    res = ImplementationTrackerService.sync_rows(stranger, community.id)
    assert res["error_code"] == "NOT_FOUND"
    assert "data" not in res or res.get("data") is None, "no rows may ride back on a refusal"

    assert ImplementationTrackerService.add_row(stranger, community.id, {"activity": "x"})["error_code"] == "NOT_FOUND"


def test_sync_without_a_tracker_is_not_found():
    editor, community = _manager(), make_community()
    assert ImplementationTrackerService.sync_rows(editor, community.id)["error_code"] == "NOT_FOUND"


def test_the_sync_route_is_wired(api_client):
    from identity.tests.factories import DEFAULT_PASSWORD

    email = "mgr@test.local"
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING, Permission.MANAGE_ORGANIZATION, email=email, password=DEFAULT_PASSWORD)
    token = api_client.post("/api/v1/auth/token", {"email": email, "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + token.data["data"]["access"])

    community = make_community()
    plan = _plan(editor, community, [{"activity": "Vaccinate under-5s"}])
    ImplementationTrackerService.create(editor, community.id)
    _plan(editor, community, plan["rows"] + [{"activity": "Household visits"}], version=plan["version"])

    res = api_client.post(f"/api/v1/communities/{community.id}/trackers/implementation/sync-rows")
    assert res.status_code == 200
    assert len(res.data["data"]["rows"]) == 2


def test_a_field_captured_activity_reaches_the_tracker():
    """The whole path: handset → review → plan → tracker (W-MOB08-040 → W-MON-01-040).

    Lives here rather than beside the other MOB-08 tests because `mobilization` sits
    below `monitoring` in the import layers and may not reach up to it.
    """
    from workflow.services import WorkflowService
    from workflow.tests.factories import SubmissionFactory

    from mobilization.services import register_mobilization_materializers

    register_mobilization_materializers()
    editor, community = _manager(), make_community()
    _plan(editor, community, [{"activity": "Existing"}])
    assert len(ImplementationTrackerService.create(editor, community.id)["data"]["rows"]) == 1

    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    sub = SubmissionFactory(
        tool_code="mob08_activity",
        community=community,
        project=community.project,
        payload={"community": str(community.id), "activity": "Door-to-door sensitisation", "status": "planned"},
    )
    WorkflowService.review(reviewer, sub.id, "approve")

    synced = ImplementationTrackerService.sync_rows(editor, community.id)
    assert _activities(synced["data"]) == ["Door-to-door sensitisation", "Existing"]


def test_a_field_captured_roadmap_activity_reaches_the_transition_tracker():
    """The same path one component over: handset → review → roadmap → MON-03
    (W-MOB18-020 → W-MON-03-010).

    Here rather than beside the other MOB-18 tests for the same layering reason as the
    MOB-08 case above. Worth having both: the two materializers share a body now, and
    a change to it that broke only the transition half would otherwise be caught by
    nothing — the two plans have different columns and different required fields.
    """
    from workflow.services import WorkflowService
    from workflow.tests.factories import SubmissionFactory

    from mobilization.services import register_mobilization_materializers
    from monitoring.services import TransitionTrackerService

    register_mobilization_materializers()
    editor, community = _manager(), make_community()
    PlanService.save_plan(editor, community.id, "transition", {"rows": [{"activity": "Existing handover step"}]}, finalize=True)
    assert len(TransitionTrackerService.create(editor, community.id)["data"]["rows"]) == 1

    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    sub = SubmissionFactory(
        tool_code="mob18_activity",
        community=community,
        project=community.project,
        payload={
            "community": str(community.id),
            "activity": "Hand over the cold chain register",
            "timeline": {"start": "2026-09", "end": "2026-11"},
        },
    )
    WorkflowService.review(reviewer, sub.id, "approve")

    synced = TransitionTrackerService.sync_rows(editor, community.id)
    assert _activities(synced["data"]) == ["Existing handover step", "Hand over the cold chain register"]
    # The tracker's `timeline` is seeded from **both** roadmap month columns, so the
    # split above has to have landed for this to read as anything at all — and the
    # range has to survive the collapse into MON-03's single column. It did not until
    # phase 34: `timeline_start or timeline_end` showed a Sep–Nov activity as
    # "2026-09", halving the plan's own dates on the worker's screen.
    seeded = next(r for r in synced["data"]["rows"] if r["activity"] == "Hand over the cold chain register")
    assert seeded["timeline"] == "2026-09 – 2026-11"


# --- the tracker follows its plan (plan.approved) --------------------------- #
#
# REP-05's "Action plan" picker on the handset lists MON-01 rows. Until the tracker
# followed its plan, a community whose plan was approved offered the field nothing
# unless a manager had pressed Create, and pressed Sync after every later approval.


def _tracker(editor, community):
    res = ImplementationTrackerService.get(editor, community.id)
    return res["data"] if res["success"] else None


def test_finalizing_a_plan_creates_its_tracker():
    editor, community = _manager(), make_community()
    plan = _plan(editor, community, [{"activity": "Vaccinate under-5s"}, {"activity": "Household visits"}])

    tracker = _tracker(editor, community)
    assert tracker is not None
    assert _activities(tracker) == ["Household visits", "Vaccinate under-5s"]
    assert {r["source_link"]["plan_row_id"] for r in tracker["rows"]} == {r[ROW_ID_KEY] for r in plan["rows"]}


def test_a_draft_plan_creates_no_tracker():
    editor, community = _manager(), make_community()
    PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Not yet"}]})
    assert _tracker(editor, community) is None


def test_editing_a_finalized_plan_syncs_its_tracker_without_a_button():
    editor, community, plan, _ = _seeded_tracker()
    _plan(editor, community, plan["rows"] + [{"activity": "Household visits"}], version=plan["version"])
    assert _activities(_tracker(editor, community)) == ["Household visits", "Vaccinate under-5s"]


def test_reopening_a_plan_leaves_its_tracker_alone():
    editor, community, plan, _ = _seeded_tracker()
    PlanService.save_plan(editor, community.id, "action", {"rows": plan["rows"] + [{"activity": "Draft only"}]}, reopen=True, expected_version=plan["version"])
    assert _activities(_tracker(editor, community)) == ["Vaccinate under-5s"]


def test_a_field_activity_approved_onto_a_final_plan_reaches_the_tracker_on_approval():
    """The reported bug's whole path: no manager touches the tracker at all."""
    from workflow.services import WorkflowService
    from workflow.tests.factories import SubmissionFactory

    from mobilization.services import register_mobilization_materializers

    register_mobilization_materializers()
    editor, community = _manager(), make_community()
    _plan(editor, community, [{"activity": "Existing"}])

    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    sub = SubmissionFactory(
        tool_code="mob08_activity",
        community=community,
        project=community.project,
        payload={"community": str(community.id), "activity": "Door-to-door sensitisation", "status": "planned"},
    )
    WorkflowService.review(reviewer, sub.id, "approve")

    assert _activities(_tracker(editor, community)) == ["Door-to-door sensitisation", "Existing"]


def test_a_field_activity_onto_a_draft_plan_does_not_reach_the_tracker():
    from workflow.services import WorkflowService
    from workflow.tests.factories import SubmissionFactory

    from mobilization.services import register_mobilization_materializers

    register_mobilization_materializers()
    editor, community = _manager(), make_community()
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    sub = SubmissionFactory(tool_code="mob08_activity", community=community, project=community.project, payload={"community": str(community.id), "activity": "Unplanned", "status": "planned"})
    WorkflowService.review(reviewer, sub.id, "approve")

    assert _tracker(editor, community) is None, "the materializer creates a DRAFT plan, and a draft is not approved"


def test_the_followed_rows_reach_a_field_users_inbox():
    """Scope is the only filter on the way to the handset — not who wrote the plan."""
    editor, community = _manager(), make_community()
    _plan(editor, community, [{"activity": "Vaccinate under-5s"}])

    field_user = UserFactory()
    items, _ = ImplementationTrackerService.inbox_payload(field_user)
    assert [i["row"]["activity"] for i in items if i["community"] == str(community.id)] == ["Vaccinate under-5s"]


def test_a_failing_follow_does_not_fail_the_approval(monkeypatch):
    from django.db import connection

    def explode(*args, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM no_such_table")

    monkeypatch.setattr(ImplementationTrackerService, "follow_approved_plan", staticmethod(explode))
    editor, community = _manager(), make_community()
    saved = PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Vaccinate under-5s"}]}, finalize=True)
    assert saved["success"]
    assert PlanService.get_plan(editor, community.id, "action")["data"]["status"] == "final", "the outer transaction is still usable"


def test_the_backfill_command_catches_up_plans_approved_before_this():
    from django.core.management import call_command

    from monitoring.models import ImplementationTracker

    editor, community = _manager(), make_community()
    _plan(editor, community, [{"activity": "Vaccinate under-5s"}])
    ImplementationTracker.objects.filter(community_id=community.id).delete()  # as an older instance left it

    UserFactory(is_superuser=True, is_staff=True)
    call_command("sync_plan_trackers", "--dry-run")
    assert _tracker(editor, community) is None

    call_command("sync_plan_trackers")
    assert _activities(_tracker(editor, community)) == ["Vaccinate under-5s"]
    call_command("sync_plan_trackers")
    assert len(_tracker(editor, community)["rows"]) == 1


# --- …and the Transition Road Map's does too (MOB-18 → MON-03) --------------- #


def _roadmap(editor, community, rows, **kw):
    return PlanService.save_plan(editor, community.id, "transition", {"rows": rows}, **kw)["data"]


def _transition(editor, community):
    from monitoring.services import TransitionTrackerService

    res = TransitionTrackerService.get(editor, community.id)
    return res["data"] if res["success"] else None


def test_finalizing_a_roadmap_creates_its_transition_tracker():
    editor, community = _manager(), make_community()
    _roadmap(editor, community, [{"activity": "Hand over the register"}], finalize=True)
    assert _activities(_transition(editor, community)) == ["Hand over the register"]
    assert _tracker(editor, community) is None, "a roadmap seeds MON-03, never MON-01"


def test_a_draft_roadmap_creates_no_transition_tracker():
    editor, community = _manager(), make_community()
    _roadmap(editor, community, [{"activity": "Not yet"}])
    assert _transition(editor, community) is None


def test_a_field_roadmap_activity_approved_onto_a_final_roadmap_reaches_the_tracker_on_approval():
    from workflow.services import WorkflowService
    from workflow.tests.factories import SubmissionFactory

    from mobilization.services import register_mobilization_materializers

    register_mobilization_materializers()
    editor, community = _manager(), make_community()
    _roadmap(editor, community, [{"activity": "Existing handover step"}], finalize=True)

    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    sub = SubmissionFactory(
        tool_code="mob18_activity",
        community=community,
        project=community.project,
        payload={"community": str(community.id), "activity": "Hand over the cold chain register", "timeline": {"start": "2026-09", "end": "2026-11"}},
    )
    WorkflowService.review(reviewer, sub.id, "approve")

    assert _activities(_transition(editor, community)) == ["Existing handover step", "Hand over the cold chain register"]


def test_the_backfill_command_catches_up_roadmaps_too():
    from django.core.management import call_command

    from monitoring.models import TransitionTracker

    editor, community = _manager(), make_community()
    _roadmap(editor, community, [{"activity": "Hand over the register"}], finalize=True)
    TransitionTracker.objects.filter(community_id=community.id).delete()

    UserFactory(is_superuser=True, is_staff=True)
    call_command("sync_plan_trackers")
    assert _activities(_transition(editor, community)) == ["Hand over the register"]
