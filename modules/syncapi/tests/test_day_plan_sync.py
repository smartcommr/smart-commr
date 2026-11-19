"""MOB-13 field leg over the wire (W-MOB13-050, M-MOB13-020, FR-M-017):
pull the header → capture a day → push → review → approve → the day is on the
plan, and reaches My Schedule once the plan itself is approved.
"""

import uuid

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.tests.factories import assign_to_project, user_with_permissions
from mobilization.services import DIPService
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory
from syncapi.services import SyncapiService
from workflow.services import WorkflowService

pytestmark = pytest.mark.django_db

DEVICE = "dev-dayplan-01"


@pytest.fixture
def seeded_schemas():
    call_command("seed_form_schemas")


def _supervisor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS)


def _header(user):
    ward = WardFactory()
    project = ProjectFactory()
    dip = DIPService.create_dip(
        user,
        {"project": str(project.id), "round_type": "sipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T-11"},
    )["data"]
    assign_to_project(user, project.id)
    return project, dip


def _record(payload, **kw):
    base = {"client_uuid": str(uuid.uuid4()), "tool_code": "mob13_day_plan", "form_version": 1, "payload": payload, "seq": 0}
    base.update(kw)
    return base


def _payload(dip_id, **overrides):
    payload = {"dip": dip_id, "day_date": "2026-10-05", "settlement_name": "Kofar Mata", "transport": "walk", "households_planned": 30, "vials_given": 12}
    payload.update(overrides)
    return payload


def _push(user, records, batch_no=1):
    return SyncapiService.push_batch(user, DEVICE, batch_no, records, token_device_id=DEVICE)


def test_the_team_files_a_day_against_the_header_it_pulled(seeded_schemas):
    supervisor = _supervisor()
    project, dip = _header(supervisor)

    # 1. The header is on the inbox before approval; the schedule is not.
    inbox = SyncapiService.pull_inbox(supervisor, token_device_id=DEVICE, cursor=None)["data"]
    assert [p["id"] for p in inbox["dip_plans"]] == [dip["id"]]
    assert inbox["dip_plans"][0]["status"] == "draft"
    assert inbox["dip_schedule"] == []

    # 2. The day is pushed and accepted; the project came from the plan, not the device.
    res = _push(supervisor, [_record(_payload(dip["id"]))])
    result = res["data"]["results"][0]
    assert result["status"] == "accepted", result
    submission = WorkflowService.get_submission(supervisor, result["server_id"])["data"]
    assert submission["project"] == str(project.id)
    assert submission["state"] == "synced"
    # Nothing is on the plan before approval (§7.5 review gate).
    assert DIPService.get_dip(supervisor, dip["id"])["data"]["days"] == []

    # 3. Approval materializes the day onto the header.
    assert WorkflowService.review(supervisor, result["server_id"], "approve")["success"]
    detail = DIPService.get_dip(supervisor, dip["id"])["data"]
    assert [(d["day_date"], d["settlement_name"], d["source"]) for d in detail["days"]] == [("2026-10-05", "Kofar Mata", "field")]

    # 4. The plan can now be submitted and approved on the web on the strength of
    #    the team's day, and only then does the day reach My Schedule.
    assert DIPService.submit(supervisor, dip["id"])["success"]
    assert SyncapiService.pull_inbox(supervisor, token_device_id=DEVICE, cursor=None)["data"]["dip_schedule"] == []
    assert DIPService.approve(supervisor, dip["id"], "team_supervisor")["success"]
    schedule = SyncapiService.pull_inbox(supervisor, token_device_id=DEVICE, cursor=None)["data"]["dip_schedule"]
    assert [d["settlement_name"] for d in schedule[0]["days"]] == ["Kofar Mata"]


def test_a_replayed_batch_is_byte_identical(seeded_schemas):
    supervisor = _supervisor()
    _project, dip = _header(supervisor)
    records = [_record(_payload(dip["id"]))]
    first = _push(supervisor, records)
    replay = _push(supervisor, records)
    assert replay["data"]["results"] == first["data"]["results"]


def test_each_field_user_files_their_own_day_for_a_date_and_nobody_files_it_twice(seeded_schemas):
    supervisor = _supervisor()
    _project, dip = _header(supervisor)
    DIPService.save_days(supervisor, dip["id"], [{"day_date": "2026-10-05", "assigned_to": str(supervisor.id), "settlement_name": "Planned on the web"}])

    # Two workers, one date, one header: both accepted beside the planner's day.
    amina = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, first_name="Amina", last_name="Yusuf")
    sani = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, first_name="Sani", last_name="Bello")
    a = SyncapiService.push_batch(amina, "dev-amina", 1, [_record(_payload(dip["id"], settlement_name="Amina's route"))], token_device_id="dev-amina")
    s = SyncapiService.push_batch(sani, "dev-sani", 1, [_record(_payload(dip["id"], settlement_name="Sani's route"))], token_device_id="dev-sani")
    assert a["data"]["results"][0]["status"] == "accepted", a
    assert s["data"]["results"][0]["status"] == "accepted", s
    for res in (a, s):
        WorkflowService.review(supervisor, res["data"]["results"][0]["server_id"], "approve")
    days = DIPService.get_dip(supervisor, dip["id"])["data"]["days"]
    assert [(d["settlement_name"], (d["captured_by"] or {}).get("name")) for d in days] == [
        ("Planned on the web", supervisor.get_full_name()), ("Amina's route", "Amina Yusuf"), ("Sani's route", "Sani Bello"),
    ]

    # Amina again on the same date: refused inside the batch, her other date accepted.
    res = SyncapiService.push_batch(amina, "dev-amina", 2, [_record(_payload(dip["id"])), _record(_payload(dip["id"], day_date="2026-10-06"))], token_device_id="dev-amina")
    assert [r["status"] for r in res["data"]["results"]] == ["rejected", "accepted"], res["data"]["results"]
    refused = res["data"]["results"][0]
    assert refused["errors"][0]["code"] == "DIP_DAY_DATE_TAKEN"
    assert refused["errors"][0]["path"] == "day_date"
    assert "You already filed a day plan for 2026-10-05" in refused["reason"]


def test_a_header_the_server_no_longer_holds_is_refused_with_its_reason(seeded_schemas):
    supervisor = _supervisor()
    result = _push(supervisor, [_record(_payload(str(uuid.uuid4())))])["data"]["results"][0]
    assert result["status"] == "rejected"
    assert result["errors"][0]["code"] == "DIP_NOT_FOUND"


def test_heads_without_a_scattered_settlement_are_refused_by_the_cross_check(seeded_schemas):
    supervisor = _supervisor()
    _project, dip = _header(supervisor)
    payload = _payload(dip["id"], scattered_households="no", scattered_household_heads=[{"head_name": "Malam Sani"}])
    result = _push(supervisor, [_record(payload)])["data"]["results"][0]
    assert result["status"] == "rejected"
    assert result["errors"][0]["code"] == "HEADS_WITHOUT_SCATTERED"


def test_the_header_stream_shares_the_inbox_cursor(seeded_schemas):
    supervisor = _supervisor()
    _project, dip = _header(supervisor)
    first = SyncapiService.pull_inbox(supervisor, token_device_id=DEVICE, cursor=None)["data"]
    assert len(first["dip_plans"]) == 1
    again = SyncapiService.pull_inbox(supervisor, token_device_id=DEVICE, cursor=first["next_cursor"])["data"]
    assert again["dip_plans"] == []

    # A field day approved onto the plan brings the header back with its new count.
    result = _push(supervisor, [_record(_payload(dip["id"]))])["data"]["results"][0]
    WorkflowService.review(supervisor, result["server_id"], "approve")
    moved = SyncapiService.pull_inbox(supervisor, token_device_id=DEVICE, cursor=first["next_cursor"])["data"]
    assert [p["day_count"] for p in moved["dip_plans"]] == [1]
