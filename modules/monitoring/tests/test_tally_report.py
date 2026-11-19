"""REP-07 v2 + the tally report (phase 47, W-REP-007.1, M-REP-010).

The door-side capture: zero-dose and missed children per household card, sites, the
same-day revisits — materialized with the v1 groups DERIVED, a non-compliance record
derived from the cards, household-merged revisit maths across a next-day REP-06 v2
revisit, derived marks, and the consolidated report with its team / worker / geo /
date filters.
"""

import uuid

import pytest

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import DEFAULT_PASSWORD, UserFactory, assign_to_project, user_with_permissions
from mobilization.services import DIPService
from monitoring import crosschecks
from monitoring.models import NonComplianceRecord, TallySheet
from monitoring.services import CampaignAggregateService, CampaignDashboardService, TallyReportService, TallyService, materialize_noncompliance, materialize_tally
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db


def _manager():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS, Permission.MANAGE_MONITORING, Permission.VIEW_DASHBOARDS)


def _approved_day(planner, *, owner=None, team_code="T-04", day_date="2026-09-19", project=None, ward=None, settlement="Unguwar Rimi"):
    ward = ward or WardFactory()
    project = project or ProjectFactory()
    owner = owner or planner
    dip = DIPService.create_dip(
        planner,
        {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": team_code},
    )["data"]
    assign_to_project(planner, project.id)
    assign_to_project(owner, project.id)
    days = DIPService.save_days(planner, dip["id"], [{"day_date": day_date, "assigned_to": str(owner.id), "settlement_name": settlement, "households_planned": 40, "vials_given": 10}])["data"]["days"]
    DIPService.submit(planner, dip["id"])
    DIPService.approve(planner, dip["id"], "team_supervisor")
    return project, ward, days[0]


class _FakeSubmission:
    def __init__(self, payload, created_by, project_id=None, form_version=2):
        self.id = uuid.uuid4()
        self.payload = payload
        self.created_by = created_by
        self.project_id = project_id
        self.community_id = None
        self.form_version = form_version


def _hh(n, u5, imm, zd0=0, zd1=0, absent=0, nc=0, **extra):
    return {"n": n, "children_u5": u5, "children_immunized": imm, "zero_dose_0_11": zd0, "zero_dose_12_59": zd1, "children_absent": absent, "children_noncompliant": nc, **extra}


def _v2_payload(day_id, households=None, sites=None, revisits=None, **over):
    payload = {
        "dip_day": str(day_id),
        "implementation_date": "2026-09-19",
        "identifiers": {"vaccinator_names": "A. Bello", "recorder_name": "M. Yusuf", "first_household_landmark": "Blue mosque", "last_household_landmark": "Borehole junction"},
        "households": households
        if households is not None
        else [
            _hh(1, 4, 4, zd0=1),
            _hh(2, 3, 3, zd1=1),
            _hh(3, 5, 3, absent=2, head_name="Malam Audu", location_street="Off Zaria Rd", absent_reason_code="farm"),
            _hh(4, 2, 1, nc=1, head_name="Hajiya Binta", noncompliance_reason_code="child_sick"),
            _hh(5, 0, 0),
        ],
        "out_of_house_sites": sites
        if sites is not None
        else [{"n": 1, "site_type": "motor_park", "children_immunized": 7}, {"n": 2, "site_type": "school", "children_immunized": 12}, {"n": 3, "site_type": "school", "children_immunized": 2}],
        "revisits": revisits
        if revisits is not None
        else [{"household_number": "3", "revisited": "yes", "revisit_date": "2026-09-19", "children_immunized_on_revisit": 2, "who_intervened_code": "traditional_leader"}],
        "surveillance": {"afp_cases_seen": 1, "guinea_worm_seen": True},
        "vaccine_accountability": [{"vaccine": "nopv2", "vials_received": 8, "vials_used": 5, "vials_returned": 2}],
        "supervisor_visits": [{"supervisor_name": "L. Ibrahim", "household_at_meet": 1, "household_at_leave": 4, "time": "10:40"}],
    }
    payload.update(over)
    return payload


# --- v2 materialization ------------------------------------------------------ #
def test_v2_tally_materializes_with_derived_groups_marks_and_a_derived_noncompliance_record():
    user = _manager()
    project, _ward, day = _approved_day(user)
    materialize_tally(_FakeSubmission(_v2_payload(day["id"]), user))

    tally = TallySheet.objects.get()
    assert tally.form_version == 2
    assert tally.team_code == "T-04" and tally.field_user_id == user.id
    # The end-of-day groups v1 typed are DERIVED from the cards and the sites.
    assert tally.zero_dose == {"months_0_11": 1, "months_12_59": 1}
    assert tally.out_of_house == {"motor_park": 7, "school": 14}
    assert len(tally.out_of_house_sites) == 3 and len(tally.revisits) == 1

    data = TallyService.get_tally(user, tally.id)["data"]
    totals = data["totals"]
    assert totals["households_visited"] == 5 and totals["children_u5"] == 14 and totals["children_immunized"] == 11
    assert totals["zero_dose_total"] == 2 and totals["out_of_house_total"] == 21 and totals["sites_visited"] == 3
    assert totals["children_absent"] == 2 and totals["children_noncompliant"] == 1
    assert data["marks_by_site"] == {"motor_park": 7, "school": 14}
    assert data["cross_checks"]["violations"] == []
    # Marks are derived, never captured: √ / Rx (household 3 resolved on the same day) / N / —.
    assert [h["mark"] for h in data["households"]] == [["√"], ["√"], ["Rx"], ["N"], ["—"]]

    # The NC-1 rows the cards imply, merged with the same-day revisit outcome.
    record = NonComplianceRecord.objects.get()
    assert record.tally_id == tally.id and record.source_submission_id == tally.source_submission_id
    assert [r["household_number"] for r in record.rows] == ["3", "4"]
    assert record.rows[0]["absent_reason_code"] == "farm" and record.rows[0]["head_name"] == "Malam Audu"
    assert record.rows[0]["revisited"] == "yes" and record.rows[0]["children_immunized_on_revisit"] == 2 and record.rows[0]["who_intervened_code"] == "traditional_leader"
    assert record.rows[1]["noncompliance_reason_code"] == "child_sick" and record.rows[1]["revisited"] == "no"
    assert record.rows[1]["origin_tally_household_n"] == 4

    assert tally.revisit_summary["computed"] == {"identified": 2, "revisited_resolved": 1, "pending": 1}
    assert data["revisit_by_kind"]["child_absent"] == {"households": 1, "children": 2, "resolved_households": 1, "resolved_children": 2, "pending_households": 0}
    assert data["revisit_by_kind"]["noncompliance"] == {"households": 1, "children": 1, "resolved_households": 0, "resolved_children": 0, "pending_households": 1}


def test_v2_replay_is_idempotent_and_a_clean_day_derives_no_record():
    user = _manager()
    _project, _ward, day = _approved_day(user)
    submission = _FakeSubmission(_v2_payload(day["id"]), user)
    materialize_tally(submission)
    materialize_tally(submission)
    assert TallySheet.objects.count() == 1 and NonComplianceRecord.objects.count() == 1

    # The worker corrects the tally (edit-own window) so nothing is missed any more:
    # the derived record follows the tally and disappears.
    submission.payload = _v2_payload(day["id"], households=[_hh(1, 2, 2)], revisits=[])
    materialize_tally(submission)
    assert NonComplianceRecord.objects.count() == 0
    assert TallySheet.objects.get().revisit_summary["computed"] == {"identified": 0, "revisited_resolved": 0, "pending": 0}


def test_v1_payload_still_materializes_as_version_one():
    user = _manager()
    _project, _ward, day = _approved_day(user)
    v1 = {
        "dip_day": str(day["id"]),
        "implementation_date": "2026-09-19",
        "households": [{"n": 1, "children_u5": 4, "children_immunized": 3}],
        "out_of_house": {"streets": 2, "schools": 1},
        "zero_dose": {"months_0_11": 1, "months_12_59": 1},
        "surveillance": {"afp_cases_seen": 0, "guinea_worm_seen": False},
        "vaccine_accountability": [],
    }
    materialize_tally(_FakeSubmission(v1, user, form_version=1))
    tally = TallySheet.objects.get()
    assert tally.form_version == 1 and tally.out_of_house == {"streets": 2, "schools": 1} and tally.out_of_house_sites == []
    assert NonComplianceRecord.objects.count() == 0
    data = TallyService.get_tally(user, tally.id)["data"]
    assert data["marks_by_site"] == {"street": 2, "school": 1}  # v1 keys read under the v2 site codes
    assert data["households"][0]["mark"] == []  # partly immunized, nothing recorded about why: no mark


# --- the household is one household across a next-day REP-06 revisit ---------- #
def test_next_day_revisit_through_rep06_merges_with_the_tally_derived_row():
    user = _manager()
    project, _ward, day = _approved_day(user)
    materialize_tally(_FakeSubmission(_v2_payload(day["id"]), user))
    # The next morning: household 4 (non-compliant) revisited and resolved through REP-06 v2.
    materialize_noncompliance(
        _FakeSubmission(
            {
                "dip_day": str(day["id"]),
                "implementation_date": "2026-09-20",
                "rows": [
                    {"settlement": "Unguwar Rimi", "household_number": "4", "origin_tally_household_n": 4, "children_noncompliant_count": 1, "noncompliance_reason_code": "child_sick",
                     "revisited": "yes", "revisit_date": "2026-09-20", "children_immunized_on_revisit": 1, "children_not_immunized": 0, "who_intervened_code": "religious_leader"},
                ],
            },
            user,
        )
    )
    assert NonComplianceRecord.objects.count() == 2
    tally = TallySheet.objects.get()
    # Two households identified — not three — and both now resolved.
    assert tally.revisit_summary["computed"] == {"identified": 2, "revisited_resolved": 2, "pending": 0}
    detail = TallyService.get_tally(user, tally.id)["data"]
    assert detail["households"][3]["mark"] == ["Rx"]
    assert detail["revisit_by_kind"]["noncompliance"]["resolved_households"] == 1

    dashboard = CampaignDashboardService.project_summary(user, project.id)["data"]
    assert dashboard["noncompliance"]["records"] == 2 and dashboard["noncompliance"]["households"] == 2
    assert dashboard["revisit"] == {"identified": 2, "revisited_resolved": 2, "pending": 0}
    assert dashboard["revisit_by_kind"]["child_absent"]["households"] == 1
    assert dashboard["by_team"] == [
        {"team_code": "T-04", "tallies": 1, "households_visited": 5, "children_u5": 14, "children_immunized": 11, "children_absent": 2, "children_noncompliant": 1},
    ]

    values = CampaignAggregateService.approved_aggregates(user, project_id=project.id)["data"][0]["values"]
    assert values["noncompliant_households"] == 2 and values["children_absent"] == 2 and values["revisited_resolved"] == 2
    assert values["zero_dose_total"] == 2 and values["out_of_house_total"] == 21


# --- the consolidated report ------------------------------------------------- #
def _two_teams(user):
    """Two approved days in one project: different teams, owners, wards and dates."""
    project = ProjectFactory()
    worker_a = UserFactory()
    worker_b = UserFactory()
    _p, ward_a, day_a = _approved_day(user, owner=worker_a, team_code="T-01", day_date="2026-09-18", project=project, settlement="Rimi")
    _p, ward_b, day_b = _approved_day(user, owner=worker_b, team_code="T-02", day_date="2026-09-19", project=project, settlement="Kofar Mata")
    materialize_tally(_FakeSubmission(_v2_payload(day_a["id"], implementation_date="2026-09-18"), worker_a))
    payload_b = _v2_payload(day_b["id"], implementation_date="2026-09-19", households=[_hh(1, 2, 2), _hh(2, 1, 1)], sites=[{"n": 1, "site_type": "street", "children_immunized": 3}], revisits=[])
    materialize_tally(_FakeSubmission(payload_b, worker_b))
    return project, (worker_a, ward_a, day_a), (worker_b, ward_b, day_b)


def test_consolidated_report_sums_the_paper_blocks_over_the_filter():
    user = _manager()
    project, (worker_a, ward_a, _day_a), (worker_b, ward_b, _day_b) = _two_teams(user)

    report = TallyReportService.consolidated(user, {"project": str(project.id)})["data"]
    assert report["scope"]["tally_count"] == 2 and report["scope"]["teams"] == ["T-01", "T-02"]
    assert report["scope"]["date_from"] == "2026-09-18" and report["scope"]["date_to"] == "2026-09-19"
    summary = report["summary"]
    assert summary["households_visited"] == 7 and summary["children_u5"] == 17 and summary["children_immunized"] == 14
    assert summary["zero_dose_0_11"] == 1 and summary["zero_dose_12_59"] == 1
    assert summary["children_absent"] == 2 and summary["children_noncompliant"] == 1
    assert summary["sites_visited"] == 4 and summary["out_of_house_total"] == 24
    assert summary["marks_by_site"] == [
        {"site_type": "motor_park", "label": "Motor park", "children_immunized": 7},
        {"site_type": "school", "label": "School", "children_immunized": 14},
        {"site_type": "street", "label": "Street", "children_immunized": 3},
    ]
    assert summary["afp_cases_seen"] == 2 and summary["guinea_worm_reports"] == 2
    assert summary["vaccine_accountability"][0] == {"vaccine": "nopv2", "label": "nOPV2", "vials_received": 16, "vials_used": 10, "vials_returned": 4, "balance": 2}
    assert summary["revisit"] == {"identified": 2, "revisited_resolved": 1, "pending": 1}
    assert summary["revisit_by_kind"]["child_absent"]["households"] == 1
    assert [r["team_code"] for r in report["tallies"]] == ["T-01", "T-02"]
    assert report["tallies"][0]["field_user"]["id"] == str(worker_a.id)
    assert report["detail"] is None  # two tallies: no household grid

    # Narrowed to one team the report is that team's, and the grid rides along.
    by_team = TallyReportService.consolidated(user, {"project": str(project.id), "team_code": "T-02"})["data"]
    assert by_team["scope"]["tally_count"] == 1 and by_team["summary"]["households_visited"] == 2
    assert by_team["detail"]["households"][0]["mark"] == ["√"]
    assert by_team["scope"]["settlements"] == ["Kofar Mata"]

    by_worker = TallyReportService.consolidated(user, {"field_user": str(worker_a.id)})["data"]
    assert by_worker["scope"]["tally_count"] == 1 and by_worker["scope"]["workers"] == [worker_a.get_full_name()]

    by_ward = TallyReportService.consolidated(user, {"ward": str(ward_b.id)})["data"]
    assert by_ward["scope"]["tally_count"] == 1 and by_ward["tallies"][0]["team_code"] == "T-02"
    by_state = TallyReportService.consolidated(user, {"state": str(ward_a.lga.state_id)})["data"]
    assert by_state["scope"]["tally_count"] == 1 and by_state["tallies"][0]["team_code"] == "T-01"
    by_lga = TallyReportService.consolidated(user, {"lga": str(ward_b.lga_id)})["data"]
    assert by_lga["scope"]["tally_count"] == 1

    by_date = TallyReportService.consolidated(user, {"project": str(project.id), "date_from": "2026-09-19"})["data"]
    assert by_date["scope"]["tally_count"] == 1 and by_date["tallies"][0]["implementation_date"] == "2026-09-19"
    assert TallyReportService.consolidated(user, {"project": str(project.id), "date_to": "2026-09-01"})["data"]["scope"]["tally_count"] == 0
    assert TallyReportService.consolidated(user, {"project": str(project.id), "date_to": "2026-09-01"})["data"]["summary"]["coverage_rate"] is None

    options = TallyReportService.filter_options(user, {"project": str(project.id)})["data"]
    assert options["teams"] == ["T-01", "T-02"]
    assert {w["id"] for w in options["workers"]} == {str(worker_a.id), str(worker_b.id)}
    assert TallyReportService.filter_options(user, {"project": str(project.id), "ward": str(ward_a.id)})["data"]["teams"] == ["T-01"]

    # The list surface takes the same vocabulary.
    assert len(TallyService.list_tallies(user, {"team_code": "T-01"})["data"]) == 1


def test_report_is_scoped_and_needs_a_session():
    user = _manager()
    project, _a, _b = _two_teams(user)
    assert TallyReportService.consolidated(None, {})["error_code"] == "UNAUTHORIZED"
    assert TallyReportService.filter_options(None, {})["error_code"] == "UNAUTHORIZED"
    outsider = user_with_permissions(Permission.MANAGE_MONITORING)
    assign_geo_scope(outsider, ward_id=WardFactory().id)
    assert TallyReportService.consolidated(outsider, {"project": str(project.id)})["data"]["scope"]["tally_count"] == 0
    assert TallyReportService.filter_options(outsider, {})["data"] == {"teams": [], "workers": []}


def test_report_endpoints_validate_and_answer(api_client):
    user = _manager()
    project, _a, _b = _two_teams(user)
    api_client.force_authenticate(user=None)
    email = "reporter@test.local"
    UserFactory(email=email, password=DEFAULT_PASSWORD, is_superuser=True, is_staff=True)
    token = api_client.post("/api/v1/auth/token", {"email": email, "password": DEFAULT_PASSWORD}, format="json").data["data"]["access"]
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + token)

    r = api_client.get(f"/api/v1/tally-sheets/report?project={project.id}&team_code=T-01&state=")
    assert r.status_code == 200 and r.data["data"]["scope"]["tally_count"] == 1
    r = api_client.get("/api/v1/tally-sheets/report?date_from=2026-09-30&date_to=2026-09-01")
    assert r.status_code == 400 and r.data["error_code"] == "VALIDATION_ERROR"
    r = api_client.get("/api/v1/tally-sheets/report?state=not-a-uuid")
    assert r.status_code == 400
    r = api_client.get(f"/api/v1/tally-sheets/filters?project={project.id}")
    assert r.status_code == 200 and r.data["data"]["teams"] == ["T-01", "T-02"]
    r = api_client.get(f"/api/v1/tally-sheets?project={project.id}&team_code=T-02")
    assert r.status_code == 200 and len(r.data["data"]) == 1


# --- marks ------------------------------------------------------------------ #
@pytest.mark.parametrize(
    "item,revisit,expected",
    [
        ({"children_u5": 3, "children_immunized": 3}, None, ["√"]),
        ({"children_u5": 0, "children_immunized": 0}, None, ["—"]),
        ({"children_u5": 3, "children_immunized": 2}, None, []),
        ({"children_u5": 3, "children_immunized": 2, "children_absent": 1}, None, ["R"]),
        ({"children_u5": 3, "children_immunized": 1, "children_noncompliant": 1, "children_absent": 1}, None, ["N", "R"]),
        ({"children_u5": 3, "children_immunized": 2, "children_absent": 1}, {"revisited": "yes", "children_immunized_on_revisit": 1}, ["Rx"]),
        ({"children_u5": 3, "children_immunized": 2, "children_absent": 1}, {"revisited": "yes", "children_immunized_on_revisit": 0}, ["R"]),
        ({}, None, []),
    ],
)
def test_household_mark_is_derived_from_the_counts(item, revisit, expected):
    assert crosschecks.household_mark(item, revisit) == expected
