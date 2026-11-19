"""
The `/api/v1/public/*` read surface (SAD §4.2, §6.6, ADD-REP §6).

Two properties dominate this file, because they are the two the middleware team
builds against and the two a mistake here would leak nationally:

  * **no public path can return unapproved data** — asserted per endpoint against a
    deliberately populated operational pool (§7.5);
  * **checkpoint cursors are stable and re-fetchable** — fetch twice from a stored
    cursor and you get neither gaps nor duplicates (the middleware dedups on
    submission id; we guarantee the ids and the ordering).
"""

import pytest

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import assign_to_project, user_with_permissions
from integration.enums import TokenScope
from integration.services import PublicReadService
from mobilization.services import DIPService
from monitoring.enums import PeriodType
from monitoring.services import materialize_noncompliance, materialize_tally
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import StateFactory, WardFactory
from reporting.services import ReportService
from workflow.enums import SubmissionState
from workflow.services import WorkflowService
from workflow.tests.factories import SubmissionFactory

from .factories import integration_admin

pytestmark = pytest.mark.django_db

ALL_SCOPES = list(TokenScope.values)
PERIOD = {"period_start": "2026-08-01", "period_end": "2026-08-07"}


# --------------------------------------------------------------------------- #
# Fixtures / helpers
# --------------------------------------------------------------------------- #
def _approved_submission(reviewer, *, community=None, tool_code="mob01_tor_ack"):
    """One submission driven through the real review path to `approved`.

    `mob01_tor_ack` has no materializer registered, so these tests exercise the
    review gate rather than any tool's promotion logic.
    """
    submission = SubmissionFactory(tool_code=tool_code, community=community, project=community.project if community else None, state=SubmissionState.SYNCED)
    WorkflowService.review(reviewer, submission.id, "approve")
    submission.refresh_from_db()
    return submission


def _unapproved_submissions(community):
    """One submission in every state that is *not* approved — the operational pool."""
    return [
        SubmissionFactory(tool_code="mob01_tor_ack", community=community, project=community.project, state=state)
        for state in (SubmissionState.SYNCED, SubmissionState.UNDER_REVIEW, SubmissionState.REJECTED, SubmissionState.REDO_REQUESTED, SubmissionState.SUPERSEDED)
    ]


def _approved_dip_day(user, project):
    ward = WardFactory()
    dip = DIPService.create_dip(
        user,
        {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T-01"},
    )["data"]
    assign_to_project(user, project.id)
    days = DIPService.save_days(user, dip["id"], [{"day_date": "2026-08-03", "assigned_to": str(user.id), "settlement_name": "Unguwar Rimi", "households_planned": 40, "vials_given": 10}])["data"][
        "days"
    ]
    DIPService.submit(user, dip["id"])
    DIPService.approve(user, dip["id"], "team_supervisor")
    return ward, days[0]


class _FakeSubmission:
    """The materializer contract (id, payload, project_id, created_by, community_id)
    — the same stand-in monitoring's own campaign tests use, so this file never
    imports another module's models."""

    def __init__(self, payload, created_by, project_id=None):
        import uuid

        self.id = uuid.uuid4()
        self.payload = payload
        self.created_by = created_by
        self.project_id = project_id
        self.community_id = None


def _approved_report(user, project):
    report = ReportService.create_report(user, "weekly", {"project": str(project.id), **PERIOD})["data"]
    ReportService.submit_for_review(user, report["id"], template="weekly")
    ReportService.approve(user, report["id"], template="weekly")
    return report


# --------------------------------------------------------------------------- #
# Approved-only, per endpoint
# --------------------------------------------------------------------------- #
def test_submissions_returns_approved_records_only():
    admin = integration_admin()
    community = make_community()
    approved = _approved_submission(admin, community=community)
    hidden = _unapproved_submissions(community)

    result = PublicReadService.submissions(admin, ALL_SCOPES)
    returned = {item["id"] for item in result["data"]["items"]}
    assert returned == {str(approved.id)}
    assert returned.isdisjoint({str(s.id) for s in hidden})


def test_report_facts_returns_approved_reports_only(reporting_inline):
    admin = integration_admin()
    project = ProjectFactory(name="Kano Polio Mobilization")
    approved = _approved_report(admin, project)
    drafting = ReportService.create_report(admin, "weekly", {"project": str(project.id), "period_start": "2026-08-08", "period_end": "2026-08-14"})["data"]
    in_review = ReportService.create_report(admin, "weekly", {"project": str(project.id), "period_start": "2026-08-15", "period_end": "2026-08-21"})["data"]
    ReportService.submit_for_review(admin, in_review["id"], template="weekly")

    items = PublicReadService.report_facts(admin, ALL_SCOPES)["data"]["items"]
    assert {item["id"] for item in items} == {approved["id"]}
    assert {drafting["id"], in_review["id"]}.isdisjoint({item["id"] for item in items})
    # The document travels with the report, stamped at the version that was signed.
    assert items[0]["facts_version"] >= 1
    assert items[0]["document"]


def test_report_facts_serves_the_approved_version_not_the_newest(reporting_inline):
    """A regeneration after sign-off must not silently change what was published."""
    admin = integration_admin()
    project = ProjectFactory(name="Kano Polio Mobilization")
    report = _approved_report(admin, project)
    approved_version = PublicReadService.report_facts(admin, ALL_SCOPES)["data"]["items"][0]["facts_version"]

    ReportService.regenerate_facts(admin, report["id"], template="weekly")
    still = PublicReadService.report_facts(admin, ALL_SCOPES)["data"]["items"][0]
    assert still["facts_version"] == approved_version


def test_campaign_aggregates_count_only_approved_tallies():
    admin = integration_admin()
    project = ProjectFactory()
    ward, day = _approved_dip_day(admin, project)

    # An unapproved REP-07 capture has no row at all — the materializer is the sole
    # writer — so the aggregate below can only be made of approved data.
    payload = {
        "dip_day": str(day["id"]),
        "implementation_date": "2026-08-03",
        "households": [{"n": 1, "children_u5": 4, "children_immunized": 4}, {"n": 2, "children_u5": 3, "children_immunized": 2}],
        "out_of_house": {"streets": 2},
        "zero_dose": {"months_0_11": 1, "months_12_59": 2},
        "vaccine_accountability": [{"vaccine": "nopv2", "vials_received": 8, "vials_used": 5, "vials_returned": 2}],
    }
    SubmissionFactory(tool_code="rep07_tally", state=SubmissionState.SYNCED, payload=payload, project=project)
    empty = PublicReadService.campaign_aggregates(admin, ALL_SCOPES)
    assert empty["data"]["items"] == []

    materialize_tally(_FakeSubmission(payload, admin, project.id))
    items = PublicReadService.campaign_aggregates(admin, ALL_SCOPES)["data"]["items"]
    assert len(items) == 1
    values = items[0]["values"]
    assert values["households_visited"] == 2
    assert values["children_u5"] == 7
    assert values["children_immunized"] == 6
    assert values["vials_used"] == 5
    assert values["coverage_rate"] == round(6 / 7, 4)


def test_aggregates_are_period_normalized_and_org_unit_coded():
    admin = integration_admin()
    project = ProjectFactory()
    ward, day = _approved_dip_day(admin, project)
    materialize_tally(_FakeSubmission({"dip_day": str(day["id"]), "implementation_date": "2026-08-03", "households": [{"n": 1, "children_u5": 2, "children_immunized": 2}]}, admin, project.id))

    daily = PublicReadService.campaign_aggregates(admin, ALL_SCOPES, {"period_type": PeriodType.DAILY})["data"]["items"][0]
    weekly = PublicReadService.campaign_aggregates(admin, ALL_SCOPES, {"period_type": PeriodType.WEEKLY})["data"]["items"][0]
    monthly = PublicReadService.campaign_aggregates(admin, ALL_SCOPES, {"period_type": PeriodType.MONTHLY})["data"]["items"][0]

    assert daily["period"] == "20260803"
    assert weekly["period"] == "2026W32"  # 3 Aug 2026 is a Monday
    assert monthly["period"] == "202608"
    assert monthly["period_start"] == "2026-08-01" and monthly["period_end"] == "2026-08-31"
    # Codes, not display names — the middleware crosswalks codes to DHIS2 org units.
    assert daily["org_unit"]["code"] == ward.code
    assert daily["org_unit"]["level"] == "ward"


def test_aggregates_fold_in_approved_noncompliance():
    admin = integration_admin()
    project = ProjectFactory()
    _, day = _approved_dip_day(admin, project)
    materialize_tally(_FakeSubmission({"dip_day": str(day["id"]), "implementation_date": "2026-08-03", "households": [{"n": 1, "children_u5": 2, "children_immunized": 1}]}, admin, project.id))
    materialize_noncompliance(
        _FakeSubmission(
            {
                "dip_day": str(day["id"]),
                "implementation_date": "2026-08-03",
                "rows": [
                    {"household_number": "12", "children_absent_count": 2, "reason_code": "travelled", "revisited": "yes", "children_immunized_on_revisit": 2},
                    {"household_number": "13", "children_noncompliant_count": 1, "reason_code": "refusal", "revisited": "no"},
                ],
            },
            admin,
            project.id,
        )
    )
    values = PublicReadService.campaign_aggregates(admin, ALL_SCOPES)["data"]["items"][0]["values"]
    assert values["noncompliant_households"] == 2
    assert values["children_absent"] == 2
    assert values["revisited_resolved"] == 1


def test_a_date_window_narrows_the_aggregate():
    admin = integration_admin()
    project = ProjectFactory()
    _, day = _approved_dip_day(admin, project)
    materialize_tally(_FakeSubmission({"dip_day": str(day["id"]), "implementation_date": "2026-08-03", "households": [{"n": 1, "children_u5": 1, "children_immunized": 1}]}, admin, project.id))
    assert PublicReadService.campaign_aggregates(admin, ALL_SCOPES, {"date_from": "2026-09-01"})["data"]["items"] == []
    assert PublicReadService.campaign_aggregates(admin, ALL_SCOPES, {"date_from": "2026-08-01", "date_to": "2026-08-31"})["data"]["count"] == 1


def test_unknown_period_type_is_a_validation_error():
    admin = integration_admin()
    assert PublicReadService.campaign_aggregates(admin, ALL_SCOPES, {"period_type": "fortnightly"})["error_code"] == "VALIDATION_ERROR"


# --------------------------------------------------------------------------- #
# Checkpoint cursors
# --------------------------------------------------------------------------- #
def test_cursor_walk_is_gapless_and_duplicate_free():
    admin = integration_admin()
    community = make_community()
    approved = [_approved_submission(admin, community=community) for _ in range(5)]

    seen, cursor, pages = [], None, 0
    while True:
        page = PublicReadService.submissions(admin, ALL_SCOPES, {"cursor": cursor, "limit": 2})["data"]
        pages += 1
        seen.extend(item["id"] for item in page["items"])
        if not page["items"]:
            break
        cursor = page["next_cursor"]
        assert pages < 10  # guard against a cursor that never advances

    assert seen == sorted({str(s.id) for s in approved}, key=lambda sid: seen.index(sid))  # no duplicates
    assert set(seen) == {str(s.id) for s in approved}  # no gaps


def test_refetching_from_a_stored_cursor_is_stable():
    """The middleware stores a checkpoint and resumes; the same cursor must always
    answer the same way, and must not replay what it already delivered."""
    admin = integration_admin()
    community = make_community()
    [_approved_submission(admin, community=community) for _ in range(3)]

    first = PublicReadService.submissions(admin, ALL_SCOPES, {"limit": 2})["data"]
    checkpoint = first["next_cursor"]
    again = PublicReadService.submissions(admin, ALL_SCOPES, {"cursor": checkpoint})["data"]
    once_more = PublicReadService.submissions(admin, ALL_SCOPES, {"cursor": checkpoint})["data"]

    assert [i["id"] for i in again["items"]] == [i["id"] for i in once_more["items"]]
    assert {i["id"] for i in again["items"]}.isdisjoint({i["id"] for i in first["items"]})


def test_an_empty_page_keeps_the_cursor():
    admin = integration_admin()
    community = make_community()
    _approved_submission(admin, community=community)
    page = PublicReadService.submissions(admin, ALL_SCOPES)["data"]
    quiet = PublicReadService.submissions(admin, ALL_SCOPES, {"cursor": page["next_cursor"]})["data"]
    assert quiet["items"] == []
    assert quiet["next_cursor"] == page["next_cursor"]


def test_a_late_approval_appears_after_the_checkpoint():
    admin = integration_admin()
    community = make_community()
    _approved_submission(admin, community=community)
    cursor = PublicReadService.submissions(admin, ALL_SCOPES)["data"]["next_cursor"]

    late = _approved_submission(admin, community=community)
    page = PublicReadService.submissions(admin, ALL_SCOPES, {"cursor": cursor})["data"]
    assert [item["id"] for item in page["items"]] == [str(late.id)]


# --------------------------------------------------------------------------- #
# Scoping and filters
# --------------------------------------------------------------------------- #
def test_geo_scope_still_binds_a_token():
    """A token cannot see past its principal's geo assignment (W-SYS-002)."""
    admin = integration_admin()
    state_a, state_b = StateFactory(), StateFactory()
    community_a = make_community(ward=WardFactory(lga__state=state_a))
    community_b = make_community(ward=WardFactory(lga__state=state_b))
    _approved_submission(admin, community=community_a)
    _approved_submission(admin, community=community_b)

    scoped = user_with_permissions(Permission.REVIEW_SUBMISSIONS, email="state.a.machine@test.local")
    assign_geo_scope(scoped, state_id=state_a.id)
    items = PublicReadService.submissions(scoped, [TokenScope.SUBMISSIONS_READ])["data"]["items"]
    assert {item["community"] for item in items} == {str(community_a.id)}


def test_tool_code_and_project_filters():
    admin = integration_admin()
    community = make_community()
    other = make_community()
    _approved_submission(admin, community=community, tool_code="mob01_tor_ack")
    _approved_submission(admin, community=other, tool_code="mon03_transition")

    by_tool = PublicReadService.submissions(admin, ALL_SCOPES, {"tool_code": "mon03_transition"})["data"]["items"]
    assert [i["tool_code"] for i in by_tool] == ["mon03_transition"]

    by_project = PublicReadService.submissions(admin, ALL_SCOPES, {"project": str(community.project_id)})["data"]["items"]
    assert {i["project"] for i in by_project} == {str(community.project_id)}


def test_submission_payload_and_org_unit_travel_with_the_record():
    admin = integration_admin()
    community = make_community()
    submission = SubmissionFactory(tool_code="mob01_tor_ack", community=community, project=community.project, state=SubmissionState.SYNCED, payload={"acknowledged": True})
    WorkflowService.review(admin, submission.id, "approve")

    item = PublicReadService.submissions(admin, ALL_SCOPES)["data"]["items"][0]
    assert item["payload"] == {"acknowledged": True}
    assert item["org_unit"] == {"state_code": community.state.code, "lga_code": community.lga.code, "ward_code": community.ward.code}
