"""MOB-13 day outcome over the sync batch (W-MOB13-060, M-MOB13-030, FR-M-018):
apply + auto-approve inside the batch, byte-identical replay, stale-version
rejection carrying the current row, refusals that leave no submission behind, and
the project anchor filled from the plan.
"""

import datetime as dt
import uuid
from unittest import mock

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import UserFactory, assign_to_project, user_with_permissions
from mobilization.services import DIPService
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory
from syncapi.services import SyncapiService
from workflow.services import WorkflowService

pytestmark = pytest.mark.django_db

DEVICE = "dev-outcome-01"


@pytest.fixture(autouse=True)
def _seeded():
    call_command("seed_form_schemas")
    with mock.patch("mobilization.services.timezone.localdate", return_value=dt.date(2026, 10, 5)):
        yield


def _supervisor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS)


def _approved_day(user, project=None):
    ward = WardFactory()
    project = project or ProjectFactory()
    dip = DIPService.create_dip(
        user,
        {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T-04"},
    )["data"]
    assign_to_project(user, project.id)
    day = DIPService.save_days(user, dip["id"], [{"day_date": "2026-10-05", "assigned_to": str(user.id), "settlement_name": "Kofar Mata"}])["data"]["days"][0]
    DIPService.submit(user, dip["id"])
    DIPService.approve(user, dip["id"], "team_supervisor")
    return project, dip, day, ward


def _record(day_id, version=1, **over):
    payload = {"dip_day": day_id, "outcome_version": version, "status": "partially_achieved", "reason_code": "transport", "comment": "Bike broke down"}
    payload.update(over)
    return {"client_uuid": str(uuid.uuid4()), "tool_code": "mob13_day_outcome", "form_version": 1, "payload": payload, "seq": 0}


def _push(user, records, batch_no=1, device=DEVICE):
    return SyncapiService.push_batch(user, device, batch_no, records, token_device_id=device)


def test_outcome_applies_and_auto_approves_inside_the_batch():
    user = _supervisor()
    _project, dip, day, _ward = _approved_day(user)
    res = _push(user, [_record(day["id"])])
    result = res["data"]["results"][0]
    assert result["status"] == "accepted", result

    shown = DIPService.get_dip(user, dip["id"])["data"]["days"][0]
    assert shown["implementation_status"] == "partially_achieved"
    assert shown["outcome"]["outcome_version"] == 2
    carrier = WorkflowService.get_submission(user, result["server_id"])["data"]
    assert carrier["state"] == "approved" and carrier["reason_code"] == "AUTO_APPLIED_DAY_OUTCOME"
    assert carrier["project"] == str(_project.id)  # filled from the plan, not the device
    # Never in anyone's review queue.
    assert all(item["tool_code"] != "mob13_day_outcome" for item in WorkflowService.list_queue(user)["data"]["items"])
    # And the schedule stream carries it.
    schedule = SyncapiService.pull_inbox(user, token_device_id=DEVICE, cursor=None)["data"]["dip_schedule"]
    assert schedule[0]["days"][0]["outcome"]["reason_code"] == "transport"


def test_a_replayed_batch_is_byte_identical_and_applies_once():
    user = _supervisor()
    _project, dip, day, _ward = _approved_day(user)
    records = [_record(day["id"])]
    first = _push(user, records)
    replay = _push(user, records)
    assert replay["data"]["results"] == first["data"]["results"]
    assert DIPService.get_dip(user, dip["id"])["data"]["days"][0]["outcome"]["outcome_version"] == 2


def test_a_stale_version_is_rejected_with_the_current_row_where_the_device_looks():
    user = _supervisor()
    _project, _dip, day, _ward = _approved_day(user)
    assert _push(user, [_record(day["id"])])["data"]["results"][0]["status"] == "accepted"

    res = _push(user, [_record(day["id"], version=1, status="achieved")], batch_no=2)
    result = res["data"]["results"][0]
    assert result["status"] == "rejected"
    assert result["server_id"] is None
    error = result["errors"][0]
    assert error["error_code"] == "STALE_ROW_VERSION"
    assert error["current_row"]["outcome_version"] == 2
    assert error["current_row"]["status"] == "partially_achieved"
    # The rejected carrier left nothing behind: no server id, and the day is as the
    # first write left it.
    assert DIPService.get_dip(user, _dip["id"])["data"]["days"][0]["outcome"]["status"] == "partially_achieved"


def test_refusals_inside_a_batch_carry_their_code_and_the_rest_lands():
    user = _supervisor()
    _project, _dip, day, _ward = _approved_day(user)
    res = _push(
        user,
        [
            _record(day["id"], status="not_achieved", reason_code=""),  # reason required
            _record(day["id"], reason_code="alien_abduction"),  # unknown code
            _record(str(uuid.uuid4())),  # unknown day
            _record(day["id"], status="achieved"),  # fine
        ],
    )
    results = res["data"]["results"]
    assert [r["status"] for r in results] == ["rejected", "rejected", "rejected", "accepted"], results
    assert results[0]["errors"][0]["code"] == "REASON_REQUIRED"
    assert results[1]["errors"][0]["code"] == "UNKNOWN_OPTION_CODE" and results[1]["errors"][0]["path"] == "reason_code"
    assert results[2]["errors"][0]["error_code"] == "NOT_FOUND"


def test_a_device_assigned_elsewhere_is_refused_and_a_teammate_is_not():
    user = _supervisor()
    project, _dip, day, ward = _approved_day(user)
    stranger = UserFactory()
    assign_geo_scope(stranger, project_id=ProjectFactory().id)
    res = _push(stranger, [_record(day["id"])], device="dev-stranger")
    assert res["data"]["results"][0]["status"] == "rejected"

    teammate = UserFactory(first_name="Sani", last_name="Bello")
    assign_geo_scope(teammate, ward_id=ward.id)
    assign_geo_scope(teammate, project_id=project.id)
    res = _push(teammate, [_record(day["id"], status="achieved")], device="dev-teammate")
    assert res["data"]["results"][0]["status"] == "accepted", res["data"]["results"]
