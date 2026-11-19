"""Plan publication state and whole-grid concurrency (W-BE-016, FR-W-030).

Two live data-integrity bugs are pinned here, both found on 2026-08-26 while
tracing the plan write path:

* a finalized plan silently reverted to DRAFT on the next autosave tick, which
  cut the community out of every approved-only consumer with nothing said;
* the grid is written wholesale with no version token, so a stale editor erased
  anything added since it loaded.

Neither was covered: `test_plans.py` only ever goes draft → finalize, never
finalize → edit.
"""

import pytest

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import DEFAULT_PASSWORD, user_with_permissions
from mobilization.enums import PlanStatus
from mobilization.services import PlanService, PrefillService
from projects.tests.factories import make_community
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db

ROWS = [{"activity": "Ward sensitisation", "objective": "Awareness", "status": "planned"}]


def _editor(email="editor@test.local"):
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_ORGANIZATION, email=email, password=DEFAULT_PASSWORD)


def _login(api_client, user, email):
    token = api_client.post("/api/v1/auth/token", {"email": email, "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + token.data["data"]["access"])
    return user


def _finalized():
    editor, community = _editor(), make_community()
    res = PlanService.save_plan(editor, community.id, "action", {"rows": ROWS}, finalize=True)
    assert res["data"]["status"] == PlanStatus.FINAL
    return editor, community, res["data"]


# --- the regression --------------------------------------------------------- #


def test_an_autosave_shaped_save_no_longer_unpublishes_a_final_plan():
    """`finalize=False` is "not now", never "un-publish".

    The web autosaves the whole grid every 10s with `finalize: false`, so under the
    old `status = FINAL if finalize else DRAFT` line, touching a finalized plan
    de-finalized it within ten seconds.
    """
    editor, community, plan = _finalized()
    after = PlanService.save_plan(editor, community.id, "action", {"rows": ROWS}, expected_version=plan["version"])
    assert after["data"]["status"] == PlanStatus.FINAL


def test_the_downstream_consumers_stay_fed():
    """What actually broke was never the column — it was everything reading it."""
    editor, community, plan = _finalized()
    PlanService.save_plan(editor, community.id, "action", {"rows": ROWS}, expected_version=plan["version"])

    assert PlanService.action_plan_rows_for_tracker(editor, community.id), "MON-01 seeding went quiet"
    assert PrefillService.transition_prefill(editor, community.id)["data"]["activities"], "MOB-18 prefill went quiet"


def test_reopen_is_the_only_way_out_of_final():
    editor, community, plan = _finalized()
    reopened = PlanService.save_plan(editor, community.id, "action", {"rows": ROWS}, reopen=True, expected_version=plan["version"])
    assert reopened["data"]["status"] == PlanStatus.DRAFT
    # …and a reopened plan stops feeding prefill, which is the point of the gate.
    assert PlanService.action_plan_rows_for_tracker(editor, community.id) == []


def test_finalize_and_reopen_together_is_refused():
    editor, community, plan = _finalized()
    res = PlanService.save_plan(editor, community.id, "action", {"rows": ROWS}, finalize=True, reopen=True, expected_version=plan["version"])
    assert res["error_code"] == "VALIDATION_ERROR"


def test_a_plan_that_stays_final_cannot_be_edited_into_an_invalid_state():
    """Otherwise "preserve the status" is its own hole: a FINAL plan feeding every
    approved-only consumer could hold rows that never passed the gate."""
    editor, community, plan = _finalized()
    res = PlanService.save_plan(editor, community.id, "action", {"rows": [{"objective": "no activity"}]}, expected_version=plan["version"])
    assert res["success"] is False
    assert res["error_code"] == "VALIDATION_ERROR"
    assert PlanService.get_plan(editor, community.id, "action")["data"]["status"] == PlanStatus.FINAL


def test_a_draft_still_saves_with_advisory_errors():
    editor, community = _editor(), make_community()
    res = PlanService.save_plan(editor, community.id, "action", {"rows": [{"objective": "no activity"}]})
    assert res["success"] is True
    assert res["data"]["errors"]


# --- the version token ------------------------------------------------------ #


def test_a_stale_grid_save_is_refused_with_the_current_plan_attached():
    editor, community = _editor(), make_community()
    first = PlanService.save_plan(editor, community.id, "action", {"rows": ROWS})["data"]
    PlanService.save_plan(editor, community.id, "action", {"rows": ROWS + [{"activity": "Second"}]}, expected_version=first["version"])

    stale = PlanService.save_plan(editor, community.id, "action", {"rows": ROWS}, expected_version=first["version"])
    assert stale["success"] is False
    assert stale["error_code"] == "STALE_PLAN_VERSION"
    # The whole current plan rides back, so the client can diff without a second trip.
    assert len(stale["data"]["rows"]) == 2
    assert stale["data"]["version"] > first["version"]


def test_the_version_advances_on_success_and_not_on_a_refusal():
    editor, community = _editor(), make_community()
    first = PlanService.save_plan(editor, community.id, "action", {"rows": ROWS})["data"]
    second = PlanService.save_plan(editor, community.id, "action", {"rows": ROWS}, expected_version=first["version"])["data"]
    assert second["version"] == first["version"] + 1

    PlanService.save_plan(editor, community.id, "action", {"rows": ROWS}, expected_version=first["version"])
    assert PlanService.get_plan(editor, community.id, "action")["data"]["version"] == second["version"]


def test_an_omitted_version_writes_unconditionally_for_internal_callers():
    editor, community = _editor(), make_community()
    PlanService.save_plan(editor, community.id, "action", {"rows": ROWS})
    assert PlanService.save_plan(editor, community.id, "action", {"rows": ROWS})["success"] is True


def test_the_endpoint_requires_a_version(api_client):
    """A client that never sends one gets a loud 400 rather than a quiet erasure."""
    email = "editor-http@test.local"
    _login(api_client, _editor(email), email)
    community = make_community()

    res = api_client.put(f"/api/v1/communities/{community.id}/plans/action", {"rows": ROWS}, format="json")
    assert res.status_code == 400


def test_a_stale_grid_save_is_a_409_over_http(api_client):
    email = "editor-409@test.local"
    editor = _login(api_client, _editor(email), email)
    community = make_community()
    PlanService.save_plan(editor, community.id, "action", {"rows": ROWS})

    res = api_client.put(f"/api/v1/communities/{community.id}/plans/action", {"rows": ROWS, "version": 0}, format="json")
    assert res.status_code == 409
    assert res.data["error_code"] == "STALE_PLAN_VERSION"


# --- the scope check that was an existence check ---------------------------- #


def test_a_plan_outside_the_callers_scope_is_refused():
    """`_community_in_scope` was `get_community(...)["success"]` — authentication
    plus existence, no scoping — so a ward-scoped editor could write any community's
    plan on the instance (W-SYS-002)."""
    community = make_community()
    stranger = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, email="elsewhere@test.local")
    assign_geo_scope(stranger, state_id=WardFactory().lga.state_id)

    assert PlanService.save_plan(stranger, community.id, "action", {"rows": ROWS})["error_code"] == "NOT_FOUND"
    assert PlanService.get_plan(stranger, community.id, "action")["error_code"] == "NOT_FOUND"
