"""REP-07 / REP-06 mobile path: capture → sync → review → approve → aggregates.

The full vertical slice of FR-M-050/051 across the layer boundary: cross-check
violations reject the record inside the batch with the plain-language reason
(M-REP-002), a clean batch replays byte-identically (P-QA-2), approval
materializes typed rows and the campaign aggregates pick them up — and nothing
before approval ever aggregates (§7.5 review gate).
"""

import json
import uuid

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.tests.factories import assign_to_project, user_with_permissions
from mobilization.services import DIPService
from monitoring.services import CampaignDashboardService, TallyService
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory
from syncapi.services import SyncapiService
from workflow.services import WorkflowService

pytestmark = pytest.mark.django_db

DEVICE = "dev-campaign-01"


@pytest.fixture
def seeded_schemas():
    call_command("seed_form_schemas")


def _manager():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS, Permission.MANAGE_MONITORING, Permission.VIEW_DASHBOARDS)


def _approved_dip_day(user):
    ward = WardFactory()
    project = ProjectFactory()
    dip = DIPService.create_dip(
        user,
        {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T-07"},
    )["data"]
    assign_to_project(user, project.id)
    day = DIPService.save_days(user, dip["id"], [{"day_date": "2026-08-03", "assigned_to": str(user.id), "settlement_name": "Kofar Mata", "households_planned": 30, "vials_given": 12}])["data"][
        "days"
    ][0]
    DIPService.submit(user, dip["id"])
    DIPService.approve(user, dip["id"], "team_supervisor")
    return project, day


def _tally_payload(day_id, households):
    return {
        "dip_day": str(day_id),
        "implementation_date": "2026-08-03",
        "identifiers": {"recorder_name": "M. Yusuf", "first_household_landmark": "Blue mosque"},
        "households": households,
        "out_of_house": {"streets": 1},
        "zero_dose": {"months_0_11": 1, "months_12_59": 0},
        "surveillance": {"afp_cases_seen": 0, "guinea_worm_seen": False},
        "vaccine_accountability": [{"vaccine": "nopv2", "vials_received": 10, "vials_used": 6, "vials_returned": 3}],
    }


def _record(tool_code, payload, **kw):
    base = {"client_uuid": str(uuid.uuid4()), "tool_code": tool_code, "form_version": 1, "payload": payload, "seq": 0}
    base.update(kw)
    return base


def _push(user, records, batch_no=1):
    return SyncapiService.push_batch(user, DEVICE, batch_no, records, token_device_id=DEVICE)


def test_tally_batch_is_accepted_and_replays_idempotently(seeded_schemas):
    user = _manager()
    _project, day = _approved_dip_day(user)
    records = [_record("rep07_tally", _tally_payload(day["id"], [{"n": 1, "children_u5": 4, "children_immunized": 4}]))]

    first = _push(user, records)
    assert first["success"]
    assert [r["status"] for r in first["data"]["results"]] == ["accepted"]

    replay = _push(user, records)
    assert json.dumps(replay["data"], sort_keys=True, default=str) == json.dumps(first["data"], sort_keys=True, default=str)


def test_cross_check_violation_rejects_the_record_with_its_plain_language_reason(seeded_schemas):
    """The device blocks this submit; a client that didn't must be refused with the
    same sentence, and nothing may be created (M-REP-002, FR-M-050 exception)."""
    user = _manager()
    _project, day = _approved_dip_day(user)
    payload = _tally_payload(day["id"], [{"n": 22, "children_u5": 4, "children_immunized": 4}, {"n": 23, "children_u5": 4, "children_immunized": 5}])

    res = _push(user, [_record("rep07_tally", payload)])
    result = res["data"]["results"][0]
    assert result["status"] == "rejected"
    assert result["server_id"] is None
    assert result["reason"] == "Immunized cannot exceed children under 5 in household 23."
    assert result["errors"][0]["code"] == "IMMUNIZED_EXCEEDS_U5"
    assert result["errors"][0]["path"] == "households/1/children_immunized"


def test_vials_violation_rejects_the_record(seeded_schemas):
    user = _manager()
    _project, day = _approved_dip_day(user)
    payload = _tally_payload(day["id"], [{"n": 1, "children_u5": 2, "children_immunized": 2}])
    payload["vaccine_accountability"] = [{"vaccine": "nopv2", "vials_received": 6, "vials_used": 5, "vials_returned": 3}]

    result = _push(user, [_record("rep07_tally", payload)])["data"]["results"][0]
    assert result["status"] == "rejected"
    assert result["errors"][0]["code"] == "VIALS_EXCEED_RECEIVED"
    assert "cannot exceed vials received (6) for nOPV2" in result["reason"]


def test_noncompliance_revisit_rule_rejects_on_the_sync_path(seeded_schemas):
    user = _manager()
    _project, day = _approved_dip_day(user)
    payload = {
        "dip_day": str(day["id"]),
        "implementation_date": "2026-08-03",
        "rows": [{"household_number": "12", "children_absent_count": 1, "revisited": "no", "revisit_date": "2026-08-04"}],
    }
    result = _push(user, [_record("rep06_noncompliance", payload)])["data"]["results"][0]
    assert result["status"] == "rejected"
    assert result["errors"][0]["code"] == "REVISIT_FIELDS_WITHOUT_REVISIT"


def test_schema_violation_still_rejects_before_the_cross_checks(seeded_schemas):
    """A missing required field is the schema's job — the cross-checks must not
    mask it (the two layers stay independently observable)."""
    user = _manager()
    _project, day = _approved_dip_day(user)
    payload = _tally_payload(day["id"], [{"n": 1, "children_u5": 4, "children_immunized": 4}])
    payload.pop("implementation_date")

    result = _push(user, [_record("rep07_tally", payload)])["data"]["results"][0]
    assert result["status"] == "rejected"
    assert any("implementation_date" in e["message"] for e in result["errors"])


def test_approval_materializes_and_triggers_campaign_aggregates(seeded_schemas):
    user = _manager()
    project, day = _approved_dip_day(user)
    tally = _record("rep07_tally", _tally_payload(day["id"], [{"n": 1, "children_u5": 4, "children_immunized": 3}]))
    nc = _record(
        "rep06_noncompliance",
        {
            "dip_day": str(day["id"]),
            "implementation_date": "2026-08-03",
            "rows": [{"household_number": "1", "children_absent_count": 1, "reason_code": "placeholder_pending_eha", "revisited": "no"}],
        },
        seq=1,
    )
    pushed = _push(user, [tally, nc])
    ids = {r["client_uuid"]: r["server_id"] for r in pushed["data"]["results"]}

    # Synced but unreviewed: nothing has materialized, so nothing aggregates.
    assert TallyService.list_tallies(user)["data"] == []
    assert CampaignDashboardService.project_summary(user, project.id)["data"]["tally_count"] == 0

    for client_uuid in (tally["client_uuid"], nc["client_uuid"]):
        assert WorkflowService.review(user, ids[client_uuid], "approve")["success"]

    tallies = TallyService.list_tallies(user)["data"]
    assert len(tallies) == 1
    assert tallies[0]["identifiers"]["settlement"] == "Kofar Mata"  # from the plan, not the device
    assert tallies[0]["revisit_summary"] == {"identified": 1, "revisited_resolved": 0, "pending": 1, "computed": {"identified": 1, "revisited_resolved": 0, "pending": 1}, "edited": False}

    summary = CampaignDashboardService.project_summary(user, project.id)["data"]
    assert summary["tally_count"] == 1
    assert summary["totals"]["children_immunized"] == 3
    assert summary["plan_vs_actual"][0]["households_planned"] == 30
    assert summary["plan_vs_actual"][0]["households_visited"] == 1


def test_tally_lands_in_its_project_review_queue_without_the_device_saying_so(seeded_schemas):
    """The anchor is implicit in `dip_day`, so a device that sends no envelope
    `project` must still produce a record a project-scoped reviewer can find —
    otherwise the tally syncs "successfully" into a queue nobody can reach."""
    user = _manager()
    project, day = _approved_dip_day(user)
    rec = _record("rep07_tally", _tally_payload(day["id"], [{"n": 1, "children_u5": 4, "children_immunized": 4}]))
    assert "project" not in rec
    _push(user, [rec])

    queued = WorkflowService.list_queue(user, {"project": str(project.id)})["data"]["items"]
    assert [r["tool_code"] for r in queued] == ["rep07_tally"]

    # An explicit envelope anchor still wins — the resolver only fills blanks.
    other_project, _other_day = _approved_dip_day(user)
    payload = {"dip_day": str(day["id"]), "implementation_date": "2026-08-03", "rows": [{"household_number": "1", "revisited": "no"}]}
    _push(user, [_record("rep06_noncompliance", payload, project=str(other_project.id), seq=1)], batch_no=2)
    assert [r["tool_code"] for r in WorkflowService.list_queue(user, {"project": str(other_project.id)})["data"]["items"]] == ["rep06_noncompliance"]


def test_rejected_tally_stays_out_of_the_pool_after_review(seeded_schemas):
    """A record a reviewer refuses never materializes — the review gate, not the
    cross-checks, is what keeps a *plausible but wrong* tally out."""
    user = _manager()
    project, day = _approved_dip_day(user)
    rec = _record("rep07_tally", _tally_payload(day["id"], [{"n": 1, "children_u5": 4, "children_immunized": 4}]))
    server_id = _push(user, [rec])["data"]["results"][0]["server_id"]

    assert WorkflowService.review(user, server_id, "reject", reason_code="DATA_QUALITY", reason="Counts contradict the register.")["success"]
    assert TallyService.list_tallies(user)["data"] == []
    assert CampaignDashboardService.project_summary(user, project.id)["data"]["tally_count"] == 0
