"""The tally report as Excel (W-REP-007.1): one tally prints the paper facsimile with
its household grid; a wider filter prints the sums and the per-tally / per-household /
NC-1 grids on their own sheets. Audited, scoped, approved-only."""

import io
import uuid

import pytest
from openpyxl import load_workbook

from audit.services import AuditService
from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import DEFAULT_PASSWORD, UserFactory, assign_to_project, user_with_permissions
from mobilization.services import DIPService
from monitoring.services import materialize_tally
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory
from reporting.services import ExportService

pytestmark = pytest.mark.django_db


class _FakeSubmission:
    def __init__(self, payload, created_by):
        self.id, self.payload, self.created_by, self.project_id, self.community_id, self.form_version = uuid.uuid4(), payload, created_by, None, None, 2


def _manager():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS, Permission.MANAGE_MONITORING, Permission.VIEW_DASHBOARDS)


def _day(planner, *, project, team_code, day_date, settlement):
    ward = WardFactory()
    header = {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": team_code}
    dip = DIPService.create_dip(planner, header)["data"]
    assign_to_project(planner, project.id)
    day = DIPService.save_days(planner, dip["id"], [{"day_date": day_date, "assigned_to": str(planner.id), "settlement_name": settlement, "households_planned": 40}])["data"]["days"][0]
    DIPService.submit(planner, dip["id"])
    DIPService.approve(planner, dip["id"], "team_supervisor")
    return day


def _payload(day_id, day_date, households):
    return {
        "dip_day": str(day_id),
        "implementation_date": day_date,
        "identifiers": {"vaccinator_names": "A. Bello", "recorder_name": "M. Yusuf", "first_household_landmark": "Blue mosque", "last_household_landmark": "Borehole junction"},
        "households": households,
        "out_of_house_sites": [{"n": 1, "site_type": "motor_park", "children_immunized": 7}, {"n": 2, "site_type": "school", "children_immunized": 5}],
        "revisits": (
            [{"household_number": "3", "revisited": "yes", "revisit_date": day_date, "children_immunized_on_revisit": 1, "who_intervened_code": "traditional_leader"}]
            if any(h.get("children_absent") for h in households)
            else []
        ),
        "surveillance": {"afp_cases_seen": 1, "guinea_worm_seen": False},
        "vaccine_accountability": [{"vaccine": "nopv2", "vials_received": 8, "vials_used": 5, "vials_returned": 2}, {"vaccine": "bopv", "vials_received": 4, "vials_used": 2, "vials_returned": 1}],
        "supervisor_visits": [{"supervisor_name": "L. Ibrahim", "household_at_meet": 1, "household_at_leave": 3, "time": "10:40"}],
    }


def _two_tallies():
    user = _manager()
    project = ProjectFactory()
    day_a = _day(user, project=project, team_code="T-01", day_date="2026-09-18", settlement="Rimi")
    day_b = _day(user, project=project, team_code="T-02", day_date="2026-09-19", settlement="Kofar Mata")
    materialize_tally(
        _FakeSubmission(
            _payload(
                day_a["id"],
                "2026-09-18",
                [
                    {"n": 1, "children_u5": 4, "children_immunized": 4, "zero_dose_0_11": 1},
                    {"n": 2, "children_u5": 3, "children_immunized": 3},
                    {"n": 3, "children_u5": 5, "children_immunized": 3, "children_absent": 2, "head_name": "Malam Audu", "absent_reason_code": "farm"},
                    {"n": 12, "children_u5": 2, "children_immunized": 1, "children_noncompliant": 1, "noncompliance_reason_code": "child_sick"},
                ],
            ),
            user,
        )
    )
    materialize_tally(_FakeSubmission(_payload(day_b["id"], "2026-09-19", [{"n": 1, "children_u5": 2, "children_immunized": 2}]), user))
    return user, project


def _book(res):
    assert res["success"] is True, res
    assert res["data"]["content_type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return load_workbook(io.BytesIO(res["data"]["bytes"]))


def _text(ws):
    return "\n".join(" ".join(str(c.value) for c in row if c.value not in (None, "")) for row in ws.iter_rows())


def test_single_tally_prints_the_paper_facsimile_with_the_household_grid():
    user, project = _two_tallies()
    res = ExportService.render_tally_report(user, {"project": str(project.id), "team_code": "T-01"})
    wb = _book(res)
    assert wb.sheetnames == ["Tally Sheet", "Tallies", "Households", "Sites", "Revisits (NC-1)"]
    ws = wb["Tally Sheet"]
    text = _text(ws)
    assert ws["A1"].value.startswith("OPV Tally Sheet for House to House Vaccination teams")
    assert "Household Number" in text and "91 92 93" in text  # the ten bands are printed
    assert " 3 Rx " in text and " 3 R " not in text  # household 3 was resolved on the same day → Rx beside its number
    assert " 12 N " in text
    assert "Total Households Visited 4" in text and "Total Children (<5) 14" in text and "Immunized 11" in text
    assert "Streets Motor parks Playgrounds Schools Water points Social events Other" in text
    assert "Zero Dose Children immunized (0-11 months) 1" in text
    assert "Vaccine Vials Received 8 4" in text and "Balance (received − used − returned) 1 1" in text
    assert "Number of AFP cases seen in this Settlement 1" in text
    assert "HH 1 → 3" in text and "L. Ibrahim 10:40" in text
    assert "Identified and Recorded 1 2 Non Compliance Household identified and recorded 1 1" in text
    assert "Revisited and Resolved 1 2 Non Compliance Household revisited and resolved 0 0" in text
    assert "Pending Child Absent 0 0 Pending Non Compliance 1 1" in text
    assert "Signature of the Team Supervisor: ____" in text
    assert "CONSOLIDATED" not in text
    assert "Blue mosque" in text and "Borehole junction" in text
    assert res["data"]["filename"] == "tally-report-T-01-2026-09-18-2026-09-18.xlsx"

    households = wb["Households"]
    assert households["A1"].value == "Date" and households.max_row == 5
    marks = [households.cell(row=r, column=6).value for r in range(2, 6)]
    assert marks == ["√", "√", "Rx", "N"]
    revisits = wb["Revisits (NC-1)"]
    assert revisits.max_row == 3
    assert [revisits.cell(row=r, column=4).value for r in (2, 3)] == ["3", "12"]
    assert revisits.cell(row=2, column=11).value == "Yes" and revisits.cell(row=3, column=11).value == "No"


def test_consolidated_report_replaces_the_grid_and_sums_the_blocks():
    user, project = _two_tallies()
    wb = _book(ExportService.render_tally_report(user, {"project": str(project.id)}))
    ws = wb["Tally Sheet"]
    text = _text(ws)
    assert "CONSOLIDATED — 2 approved tallies, 2 team(s)" in text
    assert "Household grid not printed: 2 tallies consolidated" in text
    assert "Household Number" not in text
    assert "Total Households Visited 5" in text and "Total Children (<5) 16" in text and "Immunized 13" in text
    assert "Team: T-01, T-02" in text and "Name of Settlement: Kofar Mata, Rimi" in text
    assert "Date: 2026-09-18 to 2026-09-19" in text
    assert "Vaccine Vials Received 16 8" in text
    assert "Number of AFP cases seen in this Settlement 2" in text
    assert "0 of 2 tallies: Yes" in text
    assert "2 supervisor visits recorded across 2 tallies" in text
    assert "Signature of the Team Supervisor: recorded on 0 of 2 tallies" in text
    tallies = wb["Tallies"]
    assert tallies.max_row == 3
    header = [c.value for c in tallies[1]]
    row = dict(zip(header, [c.value for c in tallies[2]]))
    assert row["Team"] == "T-01" and row["Households"] == 4 and row["Coverage"] == "79%" and row["Marks"] == 12 and row["nOPV2 recv"] == 8
    assert row["Revisit: identified"] == 2 and row["Revisit: resolved"] == 1
    assert wb["Households"].max_row == 6 and wb["Sites"].max_row == 5
    assert wb["Revisits (NC-1)"].max_row == 3  # only team T-01 flagged anything


def test_export_is_audited_scoped_and_honest_when_empty():
    user, project = _two_tallies()
    res = ExportService.render_tally_report(user, {"project": str(project.id), "team_code": "T-02"}, ip="10.0.0.1")
    assert res["success"] and res["data"]["filename"].startswith("tally-report-T-02-")
    assert AuditService.exists(entity_type="monitoring.TallySheet", verb="export", metadata__format="xlsx", metadata__tallies=1, metadata__filters__team_code="T-02")

    outsider = user_with_permissions(Permission.MANAGE_MONITORING)
    assign_geo_scope(outsider, ward_id=WardFactory().id)
    wb = _book(ExportService.render_tally_report(outsider, {"project": str(project.id)}))
    text = _text(wb["Tally Sheet"])
    assert "CONSOLIDATED — 0 approved tallies" in text and "Total Households Visited 0" in text
    assert wb["Tallies"].max_row == 1

    assert ExportService.render_tally_report(None, {})["error_code"] == "UNAUTHORIZED"


def test_export_endpoint_streams_the_workbook(api_client):
    user, project = _two_tallies()
    email = "exporter@test.local"
    UserFactory(email=email, password=DEFAULT_PASSWORD, is_superuser=True, is_staff=True)
    token = api_client.post("/api/v1/auth/token", {"email": email, "password": DEFAULT_PASSWORD}, format="json").data["data"]["access"]
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + token)
    r = api_client.get(f"/api/v1/tally-sheets/export?project={project.id}&team_code=T-01&state=")
    assert r.status_code == 200
    assert r["Content-Type"].startswith("application/vnd.openxmlformats")
    assert 'filename="tally-report-T-01-2026-09-18-2026-09-18.xlsx"' in r["Content-Disposition"]
    wb = load_workbook(io.BytesIO(b"".join(r.streaming_content) if hasattr(r, "streaming_content") else r.content))
    assert wb["Households"].max_row == 5
