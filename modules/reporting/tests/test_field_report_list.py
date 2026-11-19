"""The Field Reports list (W-REP-009, FR-W-073): filters, period windows, geo scope,
pagination, and the two facets the filter bar draws from."""

import datetime as dt

import pytest

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import user_with_permissions
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.services import ReportService, _period_window

from .field_helpers import field_report, payload, reviewer, setting, worker

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


def _weekly(week_start: str, week_end: str) -> dict:
    return {**payload("rep01_weekly"), "period": {"start": week_start, "end": week_end}}


def _ids(result) -> list:
    assert result["success"], result
    return [r["id"] for r in result["data"]["results"]]


# --- period window ----------------------------------------------------------- #
@pytest.mark.parametrize(
    "filters,expected",
    [
        ({"week": "2026-W35"}, (dt.date(2026, 8, 24), dt.date(2026, 8, 30))),
        ({"week": "2026W35"}, (dt.date(2026, 8, 24), dt.date(2026, 8, 30))),
        ({"week_from": "2026-W34", "week_to": "2026-W36"}, (dt.date(2026, 8, 17), dt.date(2026, 9, 6))),
        ({"week_from": "2026-W34"}, (dt.date(2026, 8, 17), dt.date(2026, 8, 23))),
        ({"month": "2026-02"}, (dt.date(2026, 2, 1), dt.date(2026, 2, 28))),
        ({"month_from": "2026-01", "month_to": "2026-03"}, (dt.date(2026, 1, 1), dt.date(2026, 3, 31))),
        ({"year": "2026"}, (dt.date(2026, 1, 1), dt.date(2026, 12, 31))),
        ({"period_from": "2026-09-01", "period_to": "2026-09-15"}, (dt.date(2026, 9, 1), dt.date(2026, 9, 15))),
        ({}, None),
    ],
)
def test_period_filters_resolve_to_one_window(filters, expected):
    window, error = _period_window(filters)
    assert error is None
    assert window == expected


def test_an_unreadable_period_is_refused_not_ignored():
    window, error = _period_window({"week": "last tuesday"})
    assert window is None and error["error_code"] == "VALIDATION_ERROR"
    assert ReportService.list_field_reports(reviewer(), {"month": "August"})["error_code"] == "VALIDATION_ERROR"


# --- list ------------------------------------------------------------------- #
def test_the_list_shows_field_reports_only_newest_period_first_with_submitter_and_community():
    user = worker()
    project, community, _ = setting()
    older = field_report(user, project, community, body=_weekly("2026-08-24", "2026-08-30"))
    newer = field_report(user, project, None, body=_weekly("2026-08-31", "2026-09-06"))
    # A web-authored report never appears here.
    web = ReportService.create_report(reviewer(), "weekly", {"project": str(project.id), "period_start": "2026-09-07", "period_end": "2026-09-13"})
    assert web["success"], web

    result = ReportService.list_field_reports(reviewer(), {})
    assert _ids(result) == [str(newer.id), str(older.id)]
    assert result["data"]["count"] == 2
    rows = {r["id"]: r for r in result["data"]["results"]}
    assert rows[str(older.id)]["community"]["name"] == "Unguwar Rimi"
    assert rows[str(older.id)]["community"]["lga_name"] == community.lga.name_en
    assert rows[str(older.id)]["community"]["state_name"] == community.state.name_en
    assert rows[str(newer.id)]["community"] is None
    assert rows[str(newer.id)]["submitted_by"]["name"] == "Amina Yusuf"
    assert rows[str(newer.id)]["source"] == "field"
    assert rows[str(newer.id)]["comment_count"] == 0


def test_period_filters_are_overlaps():
    user = worker()
    project, community, _ = setting()
    aug = field_report(user, project, community, body=_weekly("2026-08-24", "2026-08-30"))
    sep = field_report(user, project, community, body=_weekly("2026-09-07", "2026-09-13"))
    monthly = field_report(user, project, community, tool_code="rep02_monthly")  # 2026-08-01..31

    aug, sep, monthly = str(aug.id), str(sep.id), str(monthly.id)
    assert set(_ids(ReportService.list_field_reports(reviewer(), {"week": "2026-W35"}))) == {aug, monthly}
    assert _ids(ReportService.list_field_reports(reviewer(), {"month": "2026-09"})) == [sep]
    assert set(_ids(ReportService.list_field_reports(reviewer(), {"week_from": "2026-W35", "week_to": "2026-W37"}))) == {aug, sep, monthly}
    assert set(_ids(ReportService.list_field_reports(reviewer(), {"year": "2026"}))) == {aug, sep, monthly}
    assert _ids(ReportService.list_field_reports(reviewer(), {"year": "2025"})) == []
    assert _ids(ReportService.list_field_reports(reviewer(), {"template": "monthly"})) == [monthly]


def test_geo_submitter_and_state_filters():
    amina = worker()
    bello = user_with_permissions(Permission.MANAGE_MONITORING, first_name="Bello", last_name="Sani")
    project, community, _ = setting()
    other_ward = WardFactory()
    other_community = make_community(project=project, ward=other_ward, settlement_name="Rijiyar Lemo")
    here = field_report(amina, project, community)
    there = field_report(bello, project, other_community, tool_code="rep02_monthly")

    boss = reviewer()
    assert _ids(ReportService.list_field_reports(boss, {"state": str(community.state_id)})) == [str(here.id)]
    assert _ids(ReportService.list_field_reports(boss, {"lga": str(other_community.lga_id)})) == [str(there.id)]
    assert _ids(ReportService.list_field_reports(boss, {"community": str(community.id)})) == [str(here.id)]
    assert _ids(ReportService.list_field_reports(boss, {"submitted_by": str(bello.id)})) == [str(there.id)]
    assert _ids(ReportService.list_field_reports(boss, {"report_state": "approved"})) == []
    assert set(_ids(ReportService.list_field_reports(boss, {"report_state": "in_review"}))) == {str(here.id), str(there.id)}


def test_superseded_reports_are_hidden_unless_asked_for():
    from reporting.enums import ReportState

    user = worker()
    project, community, _ = setting()
    report = field_report(user, project, community)
    report.state = ReportState.SUPERSEDED
    report.save(update_fields=["state"])

    boss = reviewer()
    assert _ids(ReportService.list_field_reports(boss, {})) == []
    assert _ids(ReportService.list_field_reports(boss, {"report_state": "superseded"})) == [str(report.id)]
    assert _ids(ReportService.list_field_reports(boss, {"report_state": "all"})) == [str(report.id)]


def test_the_list_is_geo_scoped_and_paginated():
    user = worker()
    project, community, _ = setting()
    other_project = ProjectFactory(name="Elsewhere")
    elsewhere = make_community(project=other_project, ward=WardFactory(), settlement_name="Far away")
    mine = field_report(user, project, community)
    field_report(user, other_project, elsewhere)

    scoped = user_with_permissions(Permission.MANAGE_REPORTS)
    assign_geo_scope(scoped, state_id=community.state_id)
    assert _ids(ReportService.list_field_reports(scoped, {})) == [str(mine.id)]

    boss = reviewer()
    page = ReportService.list_field_reports(boss, {"limit": "1", "offset": "0"})
    assert page["data"]["count"] == 2 and len(page["data"]["results"]) == 1
    second = ReportService.list_field_reports(boss, {"limit": "1", "offset": "1"})
    assert len(second["data"]["results"]) == 1
    assert page["data"]["results"][0]["id"] != second["data"]["results"][0]["id"]


def test_the_list_needs_a_reporting_permission():
    nobody = user_with_permissions(Permission.MANAGE_MONITORING)
    assert ReportService.list_field_reports(nobody, {})["error_code"] == "FORBIDDEN"


# --- facets ----------------------------------------------------------------- #
def test_submitter_and_community_facets_count_within_the_other_filters():
    amina = worker()
    bello = user_with_permissions(Permission.MANAGE_MONITORING, first_name="Bello", last_name="Sani")
    project, community, _ = setting()
    other = make_community(project=project, ward=WardFactory(), settlement_name="Rijiyar Lemo")
    field_report(amina, project, community)
    field_report(amina, project, other)
    field_report(bello, project, other, tool_code="rep02_monthly")

    boss = reviewer()
    submitters = {s["name"]: s["count"] for s in ReportService.field_report_submitters(boss, {})["data"]}
    assert submitters == {"Amina Yusuf": 2, "Bello Sani": 1}
    # The facet ignores its own dimension, so picking Bello still lists Amina.
    submitters = {s["name"] for s in ReportService.field_report_submitters(boss, {"submitted_by": str(bello.id)})["data"]}
    assert submitters == {"Amina Yusuf", "Bello Sani"}
    weekly_only = {s["name"]: s["count"] for s in ReportService.field_report_submitters(boss, {"template": "weekly"})["data"]}
    assert weekly_only == {"Amina Yusuf": 2}

    communities = {c["name"]: c["count"] for c in ReportService.field_report_communities(boss, {})["data"]}
    assert communities == {"Unguwar Rimi": 1, "Rijiyar Lemo": 2}
    assert ReportService.field_report_communities(boss, {})["data"][0]["state_name"]
