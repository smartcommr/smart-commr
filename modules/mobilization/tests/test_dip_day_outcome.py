"""MOB-13 day outcome (W-MOB13-060, M-MOB13-030): "was this day achieved?"

Service-level: the shared core's rules (approved plan, day reached, version check,
reason required, live reason codes), the delta handler's scope gate, the web path's
permission, the derived states, and that every read surface carries the outcome.
The wire path is in syncapi/tests/test_day_outcome_sync.py.
"""

import datetime as dt
import uuid
from unittest import mock

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import UserFactory, assign_to_project, user_with_permissions
from mobilization.enums import DAY_STATUS_NOT_REPORTED, DAY_STATUS_UPCOMING, DayOutcomeStatus, DIPStatus
from mobilization.models import DIPDayPlan, DIPlan
from mobilization.services import (
    CODE_DAY_NOT_REACHED,
    CODE_DIP_NOT_APPROVED,
    CODE_REASON_REQUIRED,
    DIPService,
    apply_day_outcome_delta,
    resolve_day_outcome_anchors,
)
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db

TODAY = dt.date(2026, 10, 5)


@pytest.fixture(autouse=True)
def _reasons_and_clock():
    call_command("seed_option_lists", verbosity=0)
    with mock.patch("mobilization.services.timezone.localdate", return_value=TODAY):
        yield


def _planner():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS)


def _plan(user, *, approve=True, day_date="2026-10-05"):
    ward = WardFactory()
    project = ProjectFactory()
    dip = DIPService.create_dip(
        user,
        {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T-04"},
    )["data"]
    assign_to_project(user, project.id)
    DIPService.save_days(user, dip["id"], [{"day_date": day_date, "assigned_to": str(user.id), "settlement_name": "Unguwar Rimi"}])
    if approve:
        DIPService.submit(user, dip["id"])
        DIPService.approve(user, dip["id"], "team_supervisor")
    plan = DIPlan.objects.get(id=dip["id"])
    return plan, plan.days.get(), ward


class _FakeSubmission:
    def __init__(self, payload, created_by, project_id=None):
        self.id = uuid.uuid4()
        self.payload = payload
        self.created_by = created_by
        self.project_id = project_id
        self.community_id = None


def _payload(day, version=1, **over):
    payload = {"dip_day": str(day.id), "outcome_version": version, "status": "partially_achieved", "reason_code": "insecurity", "comment": "Two streets skipped."}
    payload.update(over)
    return payload


# --- The core ------------------------------------------------------------------ #
def test_recording_an_outcome_bumps_the_version_and_moves_the_plan():
    user = _planner()
    plan, day, _ward = _plan(user)
    before = plan.updated_at

    res = apply_day_outcome_delta(_FakeSubmission(_payload(day), user))
    assert res["success"], res
    assert res["reason_code"] == "AUTO_APPLIED_DAY_OUTCOME"

    day.refresh_from_db()
    plan.refresh_from_db()
    assert day.outcome_status == DayOutcomeStatus.PARTIALLY_ACHIEVED
    assert day.outcome_reason_code == "insecurity"
    assert day.outcome_comment == "Two streets skipped."
    assert day.outcome_by_id == user.pk and day.outcome_at is not None
    assert day.outcome_version == 2
    assert plan.updated_at > before

    shown = DIPService.get_dip(user, plan.id)["data"]["days"][0]
    assert shown["implementation_status"] == "partially_achieved"
    assert shown["outcome"]["outcome_version"] == 2
    assert shown["outcome"]["by"]["id"] == str(user.pk)


def test_a_stale_version_is_refused_with_the_current_row_and_nothing_changes():
    user = _planner()
    _plan_, day, _ward = _plan(user)
    assert apply_day_outcome_delta(_FakeSubmission(_payload(day), user))["success"]

    res = apply_day_outcome_delta(_FakeSubmission(_payload(day, version=1, status="achieved"), user))
    assert not res["success"]
    assert res["error_code"] == "STALE_ROW_VERSION"
    assert res["data"]["current_row"]["outcome_version"] == 2
    assert res["data"]["current_row"]["status"] == "partially_achieved"
    day.refresh_from_db()
    assert day.outcome_status == "partially_achieved"  # untouched

    # Re-applied against the current version, it lands and clears the reason.
    assert apply_day_outcome_delta(_FakeSubmission(_payload(day, version=2, status="achieved", reason_code="insecurity"), user))["success"]
    day.refresh_from_db()
    assert (day.outcome_status, day.outcome_reason_code, day.outcome_version) == ("achieved", "", 3)


def test_refusals_leave_the_day_untouched():
    user = _planner()
    plan, day, _ward = _plan(user)

    def code_of(res):
        return res["data"]["errors"][0]["code"]

    assert code_of(apply_day_outcome_delta(_FakeSubmission(_payload(day, status="not_achieved", reason_code=""), user))) == CODE_REASON_REQUIRED
    unknown = apply_day_outcome_delta(_FakeSubmission(_payload(day, reason_code="alien_abduction"), user))
    assert code_of(unknown) == "UNKNOWN_OPTION_CODE" and unknown["data"]["errors"][0]["path"] == "reason_code"
    assert apply_day_outcome_delta(_FakeSubmission(_payload(day, status="done"), user))["error_code"] == "VALIDATION_ERROR"
    assert apply_day_outcome_delta(_FakeSubmission(_payload(day, outcome_version="x"), user))["error_code"] == "VALIDATION_ERROR"
    day.refresh_from_db()
    assert day.outcome_status == "" and day.outcome_version == 1

    # A day still in the future.
    future_plan, future_day, _w = _plan(user, day_date="2026-10-06")
    res = apply_day_outcome_delta(_FakeSubmission(_payload(future_day), user))
    assert code_of(res) == CODE_DAY_NOT_REACHED and res["data"]["errors"][0]["path"] == "dip_day"

    # A plan nobody has signed.
    _draft, draft_day, _w = _plan(user, approve=False)
    assert code_of(apply_day_outcome_delta(_FakeSubmission(_payload(draft_day), user))) == CODE_DIP_NOT_APPROVED

    # Unknown day.
    assert apply_day_outcome_delta(_FakeSubmission(_payload(day, dip_day=str(uuid.uuid4())), user))["error_code"] == "NOT_FOUND"


def test_today_is_the_local_date_not_utc():
    """00:30 WAT on the campaign day is 23:30 UTC the day before. `localdate` says
    the day has arrived; `now().date()` would refuse it (the plan's stated reason
    for the helper)."""
    user = _planner()
    _plan_, day, _ward = _plan(user, day_date="2026-10-05")
    with mock.patch("mobilization.services.timezone.localdate", return_value=dt.date(2026, 10, 5)):
        assert apply_day_outcome_delta(_FakeSubmission(_payload(day, status="achieved"), user))["success"]


def test_only_a_device_in_the_plan_scope_may_mark_a_day_but_any_teammate_may():
    user = _planner()
    _plan_, day, ward = _plan(user)
    outsider = UserFactory()
    assign_geo_scope(outsider, ward_id=WardFactory().id)
    assert apply_day_outcome_delta(_FakeSubmission(_payload(day), outsider))["error_code"] == "FORBIDDEN"

    teammate = UserFactory(first_name="Sani", last_name="Bello")
    assign_geo_scope(teammate, ward_id=ward.id)
    res = apply_day_outcome_delta(_FakeSubmission(_payload(day, status="achieved"), teammate))
    assert res["success"]
    assert res["data"]["by"]["name"] == "Sani Bello"


def test_the_carrier_project_comes_from_the_plan():
    user = _planner()
    plan, day, _ward = _plan(user)
    assert resolve_day_outcome_anchors({"dip_day": str(day.id)}) == {"project": str(plan.project_id)}
    assert resolve_day_outcome_anchors({"dip_day": str(uuid.uuid4())}) == {}


# --- Web path ------------------------------------------------------------------ #
def test_the_web_path_needs_the_planner_permission_and_runs_the_same_rules():
    user = _planner()
    plan, day, _ward = _plan(user)
    viewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    assert DIPService.record_day_outcome(viewer, plan.id, day.id, {"outcome_version": 1, "status": "achieved"})["error_code"] == "FORBIDDEN"

    res = DIPService.record_day_outcome(user, plan.id, day.id, {"outcome_version": 1, "status": "not_achieved", "reason_code": "weather", "comment": "Flooded road."})
    assert res["success"], res
    assert res["data"]["implementation_status"] == "not_achieved"
    assert res["data"]["outcome"]["reason_code"] == "weather"
    assert DIPService.record_day_outcome(user, plan.id, day.id, {"outcome_version": 1, "status": "achieved"})["error_code"] == "STALE_ROW_VERSION"
    assert DIPService.record_day_outcome(user, plan.id, uuid.uuid4(), {"outcome_version": 1, "status": "achieved"})["error_code"] == "NOT_FOUND"


def test_the_endpoint_records_and_reports_stale_versions():
    from rest_framework.test import APIClient

    user = _planner()
    plan, day, _ward = _plan(user)
    client = APIClient()
    client.force_authenticate(user=user)
    url = f"/api/v1/dip/{plan.id}/days/{day.id}/outcome"
    res = client.patch(url, {"outcome_version": 1, "status": "achieved"}, format="json")
    assert res.status_code == 200, res.content
    assert res.json()["data"]["outcome"]["outcome_version"] == 2
    stale = client.patch(url, {"outcome_version": 1, "status": "achieved"}, format="json")
    assert stale.status_code == 409, stale.content
    assert stale.json()["error_code"] == "STALE_ROW_VERSION"
    assert client.patch(url, {"outcome_version": 2, "status": "maybe"}, format="json").status_code == 400


# --- Derived states + read surfaces -------------------------------------------- #
def test_derived_states_and_every_surface_carry_the_outcome():
    user = _planner()
    plan, day, _ward = _plan(user)
    assert DIPService._derived_day_status(day, today=dt.date(2026, 10, 4)) == DAY_STATUS_UPCOMING
    assert DIPService._derived_day_status(day, today=dt.date(2026, 10, 5)) == DAY_STATUS_UPCOMING  # today is still to come
    assert DIPService._derived_day_status(day, today=dt.date(2026, 10, 6)) == DAY_STATUS_NOT_REPORTED

    apply_day_outcome_delta(_FakeSubmission(_payload(day), user))
    day.refresh_from_db()
    assert DIPService._derived_day_status(day, today=dt.date(2026, 10, 9)) == "partially_achieved"

    ctx = DIPService.day_context(day.id)
    assert ctx["implementation_status"] == "partially_achieved" and ctx["outcome"]["reason_code"] == "insecurity"
    schedule_day = DIPService.inbox_payload(user)[0]["days"][0]
    assert schedule_day["outcome"]["outcome_version"] == 2 and schedule_day["implementation_status"] == "partially_achieved"
    export_day = DIPService.dip_export_context(user, plan.id)["data"]["days"][0]
    assert export_day["implementation_status"] == "Partially achieved"
    assert export_day["outcome_reason"] == "Insecurity in the area"
    assert export_day["outcome_comment"] == "Two streets skipped."
    assert export_day["outcome_recorded"]


def test_a_planner_replace_all_cannot_reach_an_outcome():
    """Approved is terminal and outcomes are refused on unapproved plans, so the
    draft-only replace-all in `save_days` can never delete a day carrying one."""
    user = _planner()
    plan, day, _ward = _plan(user)
    apply_day_outcome_delta(_FakeSubmission(_payload(day), user))
    res = DIPService.save_days(user, plan.id, [{"day_date": "2026-10-05", "assigned_to": str(user.id), "settlement_name": "Rewritten"}])
    assert res["error_code"] == "VALIDATION_ERROR"
    assert DIPDayPlan.objects.get(id=day.id).outcome_status == "partially_achieved"
    assert plan.status == DIPStatus.APPROVED
