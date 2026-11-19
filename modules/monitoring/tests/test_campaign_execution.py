"""REP-07 tally + REP-06 non-compliance: the campaign-execution slice (W-REP-007).

Covers the review-gated materializers, the revisit summary (computed, editable,
deterministic value retained), sign-offs as review actions, plan-vs-actual against
DIP day targets, and the approved-only campaign aggregates.
"""

import uuid

import pytest

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import UserFactory, assign_to_project, user_with_permissions
from mobilization.services import DIPService
from monitoring.enums import TallySignOffRole
from monitoring.models import NonComplianceRecord, TallySheet
from monitoring.services import CampaignDashboardService, CampaignService, NonComplianceService, TallyService, materialize_noncompliance, materialize_tally
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db


def _manager():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS, Permission.MANAGE_MONITORING, Permission.VIEW_DASHBOARDS)


def _approved_dip_day(user, *, households_planned=40, vials_given=10, project=None):
    """An approved DIP with one day plan — the plan-target row execution runs against."""
    ward = WardFactory()
    project = project or ProjectFactory()
    dip = DIPService.create_dip(
        user,
        {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T-04"},
    )["data"]
    assign_to_project(user, project.id)
    days = DIPService.save_days(
        user,
        dip["id"],
        [{"day_date": "2026-08-03", "assigned_to": str(user.id), "settlement_name": "Unguwar Rimi", "households_planned": households_planned, "vials_given": vials_given}],
    )["data"]["days"]
    DIPService.submit(user, dip["id"])
    DIPService.approve(user, dip["id"], "team_supervisor")
    return project, days[0]


class _FakeSubmission:
    """The materializer's contract is (id, payload, project_id, created_by) — the
    approved workflow.Submission. Materializers are unit-tested directly here so
    monitoring never imports workflow's models (W-BE-001); the real
    capture→sync→approve path is covered in syncapi/tests/test_campaign_sync.py."""

    def __init__(self, payload, created_by, project_id=None):
        self.id = uuid.uuid4()
        self.payload = payload
        self.created_by = created_by
        self.project_id = project_id
        self.community_id = None


def _tally_payload(day_id, households=None, **overrides):
    payload = {
        "dip_day": str(day_id),
        "implementation_date": "2026-08-03",
        "identifiers": {"vaccinator_names": "A. Bello", "recorder_name": "M. Yusuf", "first_household_landmark": "Blue mosque"},
        "households": households if households is not None else [{"n": 1, "children_u5": 4, "children_immunized": 4}, {"n": 2, "children_u5": 3, "children_immunized": 2}],
        "out_of_house": {"streets": 2, "schools": 1},
        "zero_dose": {"months_0_11": 1, "months_12_59": 2},
        "surveillance": {"afp_cases_seen": 1, "guinea_worm_seen": False},
        "vaccine_accountability": [{"vaccine": "nopv2", "vials_received": 8, "vials_used": 5, "vials_returned": 2}],
        "supervisor_visits": [{"supervisor_name": "L. Ibrahim", "household_at_meet": 1, "household_at_leave": 2, "time": "10:40"}],
    }
    payload.update(overrides)
    return payload


def _nc_payload(day_id, rows):
    return {"dip_day": str(day_id), "implementation_date": "2026-08-03", "rows": rows}


# --- Materialization ------------------------------------------------------- #
def test_tally_materializes_with_identifiers_from_the_plan():
    user = _manager()
    project, day = _approved_dip_day(user)
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user))

    tally = TallySheet.objects.get()
    # Identifiers come from the DIP (the plan is the authority), merged with the
    # device-only fields (vaccinator, recorder, landmarks).
    assert tally.identifiers["settlement"] == "Unguwar Rimi"
    assert tally.identifiers["team_code"] == "T-04"
    assert tally.identifiers["recorder_name"] == "M. Yusuf"
    assert str(tally.project_id) == str(project.id)

    data = TallyService.get_tally(user, tally.id)["data"]
    assert data["totals"] == {
        "households_visited": 2, "children_u5": 7, "children_immunized": 6, "coverage_rate": round(6 / 7, 4), "out_of_house_total": 3, "zero_dose_total": 3,
        # phase 47 — read from the stored groups on a v1 tally, so the same function serves both versions
        "zero_dose_0_11": 1, "zero_dose_12_59": 2, "children_absent": 0, "children_noncompliant": 0, "sites_visited": 0,
    }
    assert data["form_version"] == 1 and data["team_code"] == "T-04"
    assert data["field_user"]["id"] == str(user.id)  # the day's owner (phase 46), stamped on the tally
    assert data["cross_checks"]["violations"] == []
    assert data["cross_checks"]["vaccine_balance"][0] == {
        "vaccine": "nopv2", "label": "nOPV2", "vials_received": 8, "vials_used": 5, "vials_returned": 2, "balance": 1, "ok": True,
    }


def test_tally_materializer_is_idempotent_on_replay():
    user = _manager()
    _project, day = _approved_dip_day(user)
    submission = _FakeSubmission(_tally_payload(day["id"]), user)
    materialize_tally(submission)
    materialize_tally(submission)
    assert TallySheet.objects.count() == 1


def test_capture_against_an_unknown_dip_day_is_not_materialized():
    """A day plan deleted between capture and approval must not create an orphan
    (the FK is PROTECTed, so this is the only way it can happen) — it's logged."""
    user = _manager()
    materialize_tally(_FakeSubmission(_tally_payload(uuid.uuid4()), user))
    materialize_noncompliance(_FakeSubmission(_nc_payload(uuid.uuid4(), [{"household_number": "1", "revisited": "no"}]), user))
    assert TallySheet.objects.count() == 0
    assert NonComplianceRecord.objects.count() == 0


def test_noncompliance_materializes_with_aggregates():
    user = _manager()
    _project, day = _approved_dip_day(user)
    rows = [
        {"household_number": "12", "children_absent_count": 2, "reason_code": "placeholder_pending_eha", "revisited": "no"},
        {"household_number": "18", "children_noncompliant_count": 3, "reason_code": "placeholder_pending_eha", "revisited": "yes", "revisit_date": "2026-08-04", "children_immunized_on_revisit": 3},
    ]
    materialize_noncompliance(_FakeSubmission(_nc_payload(day["id"], rows), user))

    record = NonComplianceRecord.objects.get()
    data = NonComplianceService.get_record(user, record.id)["data"]
    assert data["aggregates"]["households"] == 2
    assert data["aggregates"]["revisited_resolved"] == 1
    assert data["aggregates"]["pending"] == 1
    assert data["aggregates"]["by_reason"] == [{"reason_code": "placeholder_pending_eha", "households": 2}]


# --- Revisit summary (computed + editable) --------------------------------- #
def test_revisit_summary_computes_from_linked_noncompliance_records():
    user = _manager()
    _project, day = _approved_dip_day(user)
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user))
    assert TallySheet.objects.get().revisit_summary["identified"] == 0

    rows = [
        {"household_number": "12", "children_absent_count": 2, "revisited": "no"},
        {"household_number": "18", "children_noncompliant_count": 3, "revisited": "yes", "revisit_date": "2026-08-04", "children_immunized_on_revisit": 3},
        {"household_number": "21", "children_absent_count": 1, "revisited": "yes", "revisit_date": "2026-08-04", "children_immunized_on_revisit": 0},
    ]
    materialize_noncompliance(_FakeSubmission(_nc_payload(day["id"], rows), user))

    # REP-06 landing AFTER the tally still refreshes it (order-independent).
    summary = TallySheet.objects.get().revisit_summary
    assert summary["identified"] == 3
    assert summary["revisited_resolved"] == 1  # revisited with ≥1 child immunized
    assert summary["pending"] == 2
    assert summary["computed"] == {"identified": 3, "revisited_resolved": 1, "pending": 2}
    assert summary["edited"] is False


def test_manual_revisit_summary_edit_retains_the_deterministic_value():
    user = _manager()
    _project, day = _approved_dip_day(user)
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user))
    materialize_noncompliance(_FakeSubmission(_nc_payload(day["id"], [{"household_number": "12", "revisited": "no"}]), user))
    tally = TallySheet.objects.get()

    edited = TallyService.edit_revisit_summary(user, tally.id, {"revisited_resolved": 1, "pending": 0})
    assert edited["success"]
    summary = edited["data"]["revisit_summary"]
    assert summary["revisited_resolved"] == 1 and summary["pending"] == 0
    assert summary["edited"] is True
    assert summary["computed"] == {"identified": 1, "revisited_resolved": 0, "pending": 1}  # deterministic value retained

    # A later REP-06 record refreshes `computed` but leaves the override standing.
    materialize_noncompliance(_FakeSubmission(_nc_payload(day["id"], [{"household_number": "18", "revisited": "no"}]), user))
    summary = TallySheet.objects.get().revisit_summary
    assert summary["computed"] == {"identified": 2, "revisited_resolved": 0, "pending": 2}
    assert summary["revisited_resolved"] == 1 and summary["edited"] is True


def test_revisit_summary_edit_requires_manage_monitoring():
    user = _manager()
    _project, day = _approved_dip_day(user)
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user))
    tally = TallySheet.objects.get()
    res = TallyService.edit_revisit_summary(UserFactory(), tally.id, {"pending": 99})
    assert not res["success"] and res["error_code"] == "FORBIDDEN"


# --- Sign-offs ------------------------------------------------------------- #
def test_sign_off_is_recorded_as_data_with_the_actor():
    user = _manager()
    _project, day = _approved_dip_day(user)
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user))
    tally = TallySheet.objects.get()

    res = TallyService.record_sign_off(user, tally.id, TallySignOffRole.VWS)
    assert res["success"]
    sign_offs = res["data"]["sign_offs"]
    assert len(sign_offs) == 1
    assert sign_offs[0]["role"] == "vws" and sign_offs[0]["user"] == str(user.pk) and sign_offs[0]["at"]

    # Further roles append; the record is the audit trail (never images).
    res = TallyService.record_sign_off(user, tally.id, TallySignOffRole.SETTLEMENT_HEAD)
    assert [s["role"] for s in res["data"]["sign_offs"]] == ["vws", "settlement_head"]


def test_sign_off_rejects_unknown_role_and_unpermitted_actor():
    user = _manager()
    _project, day = _approved_dip_day(user)
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user))
    tally = TallySheet.objects.get()
    assert TallyService.record_sign_off(user, tally.id, "district_officer")["error_code"] == "VALIDATION_ERROR"
    assert TallyService.record_sign_off(UserFactory(), tally.id, TallySignOffRole.WFP)["error_code"] == "FORBIDDEN"


# --- Plan vs actual + aggregates ------------------------------------------ #
def test_plan_vs_actual_compares_dip_targets_to_approved_tallies():
    user = _manager()
    project, day = _approved_dip_day(user, households_planned=40, vials_given=10)
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user))

    detail = CampaignService.dip_day_detail(user, day["id"])
    assert detail["success"]
    pva = detail["data"]["plan_vs_actual"]
    assert pva["households_planned"] == 40
    assert pva["households_visited"] == 2
    assert pva["households_variance"] == -38
    assert pva["vials_given"] == 10 and pva["vials_used"] == 5
    assert pva["settlement"] == "Unguwar Rimi" and pva["team_code"] == "T-04"
    assert detail["data"]["tallies"][0]["identifiers"]["settlement"] == "Unguwar Rimi"

    summary = CampaignDashboardService.project_summary(user, project.id)["data"]
    assert summary["plan_vs_actual"] == [pva]


def test_campaign_aggregates_are_approved_only_and_grouped():
    user = _manager()
    project, day = _approved_dip_day(user)
    # Two approved tallies for the same day sum (no DB uniqueness by design).
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user))
    materialize_tally(_FakeSubmission(_tally_payload(day["id"], households=[{"n": 3, "children_u5": 5, "children_immunized": 5}]), user))
    materialize_noncompliance(_FakeSubmission(_nc_payload(day["id"], [{"household_number": "12", "children_absent_count": 2, "reason_code": "placeholder_pending_eha", "revisited": "no"}]), user))

    data = CampaignDashboardService.project_summary(user, project.id)["data"]
    assert data["tally_count"] == 2
    assert data["totals"]["households_visited"] == 3
    assert data["totals"]["children_u5"] == 12 and data["totals"]["children_immunized"] == 11
    assert data["totals"]["coverage_rate"] == round(11 / 12, 4)
    assert data["zero_dose"] == {"months_0_11": 2, "months_12_59": 4, "total": 6}
    assert data["surveillance"] == {"afp_cases_seen": 2, "guinea_worm_reports": 0}
    nopv2 = next(v for v in data["vaccine_accountability"] if v["vaccine"] == "nopv2")
    assert (nopv2["vials_received"], nopv2["vials_used"], nopv2["vials_returned"], nopv2["balance"]) == (16, 10, 4, 2)
    assert data["by_day"] == [{"date": "2026-08-03", "tallies": 2, "households_visited": 3, "children_u5": 12, "children_immunized": 11, "children_absent": 0, "children_noncompliant": 0}]
    assert data["by_settlement"][0]["settlement"] == "Unguwar Rimi"
    assert data["by_team"][0]["team_code"] == "T-04"
    assert data["revisit"] == {"identified": 1, "revisited_resolved": 0, "pending": 1}
    assert data["noncompliance"]["records"] == 1 and data["noncompliance"]["children_absent"] == 2
    assert data["meta"]["approved_only"] is True


def test_unapproved_capture_never_reaches_the_aggregates():
    """Nothing but an approved submission writes these tables — the materializer
    is the only writer, so an unreviewed tally has nothing to aggregate (§7.5)."""
    user = _manager()
    project, _day = _approved_dip_day(user)
    data = CampaignDashboardService.project_summary(user, project.id)["data"]
    assert data["tally_count"] == 0
    assert data["totals"]["households_visited"] == 0 and data["totals"]["coverage_rate"] is None
    # The planned day still shows, with zero actuals — that IS the manager's signal.
    assert len(data["plan_vs_actual"]) == 1
    assert data["plan_vs_actual"][0]["households_visited"] == 0
    assert data["plan_vs_actual"][0]["tally_count"] == 0


def test_campaign_reads_require_authentication():
    assert TallyService.list_tallies(None)["error_code"] == "UNAUTHORIZED"
    assert TallyService.get_tally(None, uuid.uuid4())["error_code"] == "UNAUTHORIZED"
    assert NonComplianceService.list_records(None)["error_code"] == "UNAUTHORIZED"
    assert NonComplianceService.get_record(None, uuid.uuid4())["error_code"] == "UNAUTHORIZED"
    assert CampaignDashboardService.project_summary(None, uuid.uuid4())["error_code"] == "UNAUTHORIZED"


def test_tally_and_record_detail_404_when_absent():
    user = _manager()
    assert TallyService.get_tally(user, uuid.uuid4())["error_code"] == "NOT_FOUND"
    assert NonComplianceService.get_record(user, uuid.uuid4())["error_code"] == "NOT_FOUND"
    assert CampaignService.dip_day_detail(user, uuid.uuid4())["error_code"] == "NOT_FOUND"
    assert TallyService.record_sign_off(user, uuid.uuid4(), TallySignOffRole.WFP)["error_code"] == "NOT_FOUND"
    assert TallyService.edit_revisit_summary(user, uuid.uuid4(), {"pending": 1})["error_code"] == "NOT_FOUND"


def test_list_filters_by_project_and_day():
    user = _manager()
    project, day = _approved_dip_day(user)
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user))
    materialize_noncompliance(_FakeSubmission(_nc_payload(day["id"], [{"household_number": "12", "revisited": "no"}]), user))
    _other_project, other_day = _approved_dip_day(user)
    materialize_tally(_FakeSubmission(_tally_payload(other_day["id"]), user))
    materialize_noncompliance(_FakeSubmission(_nc_payload(other_day["id"], [{"household_number": "3", "revisited": "no"}]), user))

    assert len(TallyService.list_tallies(user)["data"]) == 2
    assert len(TallyService.list_tallies(user, {"project": str(project.id)})["data"]) == 1
    assert len(TallyService.list_tallies(user, {"dip_day": str(day["id"])})["data"]) == 1
    assert len(NonComplianceService.list_records(user)["data"]) == 2
    assert len(NonComplianceService.list_records(user, {"project": str(project.id)})["data"]) == 1
    assert len(NonComplianceService.list_records(user, {"dip_day": str(day["id"])})["data"]) == 1


def test_campaign_records_honour_geo_scope():
    """Scope rides the DIP day's plan geo (W-SYS-002): a ward-scoped reviewer sees
    only the execution of days planned in their ward."""
    author = _manager()
    ward = WardFactory()
    project, day = _approved_dip_day(author)  # planned in its own (other) ward
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), author))
    materialize_noncompliance(_FakeSubmission(_nc_payload(day["id"], [{"household_number": "12", "revisited": "no"}]), author))

    outsider = user_with_permissions(Permission.MANAGE_MONITORING, Permission.REVIEW_SUBMISSIONS)
    assign_geo_scope(outsider, ward_id=ward.id)
    assert TallyService.list_tallies(outsider)["data"] == []
    assert NonComplianceService.list_records(outsider)["data"] == []
    tally_id = TallySheet.objects.get().id
    assert TallyService.get_tally(outsider, tally_id)["error_code"] == "NOT_FOUND"
    assert TallyService.record_sign_off(outsider, tally_id, TallySignOffRole.WFP)["error_code"] == "NOT_FOUND"
    assert CampaignDashboardService.project_summary(outsider, project.id)["data"]["tally_count"] == 0
