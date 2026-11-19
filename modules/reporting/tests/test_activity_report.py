"""REP-05 Activity Report — header prefill, budget, and the GESI block.

The GESI block is the reason the template exists (ADD-REP §2, REP-05: "the
attendance sex and special-need fields exist precisely to feed this"), so it is
pinned against explicit attendance fixtures rather than derived expectations.
"""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.services import AttendanceService, ImplementationTrackerService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.enums import FactsState
from reporting.services import ReportService

pytestmark = pytest.mark.django_db

PERIOD = {"period_start": "2026-09-01", "period_end": "2026-09-30"}


def _author():
    return user_with_permissions(
        Permission.MANAGE_REPORTS,
        Permission.APPROVE_REPORTS,
        Permission.MANAGE_MONITORING,
        Permission.EDIT_COMMUNITY_MAPPING,
    )


def _activity(user, *, start="2026-09-10", end="2026-09-11"):
    """A MON-01 activity with attendance inside its own window — and a decoy session
    in the same community outside it, so the window is actually load-bearing."""
    ward = WardFactory()
    project = ProjectFactory(name="Kano Measles Campaign")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    tracker = ImplementationTrackerService.create(user, community.id, {"activity_location": "Unguwar Rimi ward centre"})["data"]

    row = ImplementationTrackerService.add_row(
        user,
        community.id,
        {"activity": "Household sensitisation drive", "objective": "Raise measles awareness", "status": "completed", "responsible": "CSO team", "start_date": start, "end_date": end},
    )["data"]["row"]

    AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Household sensitisation drive",
            "activity_start": start,
            "attendees": [
                {"full_name": "Aisha Bello", "sex": "female", "special_need": False},
                {"full_name": "Hauwa Sani", "sex": "female", "special_need": True},
                {"full_name": "Musa Yusuf", "sex": "male", "special_need": False},
                {"full_name": "Sadiq Umar", "sex": "", "special_need": False},
            ],
        },
    )
    # Same community, a month later: must not be counted into this activity.
    AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Unrelated later session",
            "activity_start": "2026-10-20",
            "attendees": [{"full_name": "Ladi Bala", "sex": "female", "special_need": True}],
        },
    )
    return project, community, tracker, row


def _report(user, project, row, **overrides):
    result = ReportService.create_report(user, "activity", {"project": str(project.id), **PERIOD, "scope": {"tracker_row": row["row_id"]}, **overrides})
    assert result["success"], result
    return ReportService.get_report(user, result["data"]["id"], template="activity")["data"]


# --- Scope anchor ----------------------------------------------------------- #
def test_an_activity_report_requires_an_activity():
    user = _author()
    project, _community, _tracker, _row = _activity(user)

    result = ReportService.create_report(user, "activity", {"project": str(project.id), **PERIOD})
    assert result["success"] is False
    assert result["error_code"] == "VALIDATION_ERROR"
    assert "activity" in result["message"].lower()


def test_an_activity_from_another_project_is_not_found():
    """The anchor resolves through the scoped seam, so an unreachable row reads as
    missing rather than confirming it exists."""
    user = _author()
    _project_a, _c, _t, row = _activity(user)
    other = ProjectFactory(name="Unrelated Project")

    result = ReportService.create_report(user, "activity", {"project": str(other.id), **PERIOD, "scope": {"tracker_row": row["row_id"]}})
    assert (result["success"], result["error_code"]) == (False, "NOT_FOUND")


def test_creating_pins_the_activitys_community_into_scope():
    user = _author()
    project, community, _tracker, row = _activity(user)
    report = _report(user, project, row)

    assert report["scope"]["tracker_row"] == row["row_id"]
    assert report["scope"]["community"] == str(community.id)


# --- Header prefill --------------------------------------------------------- #
def test_header_prefills_from_the_tracker_row():
    user = _author()
    project, _community, _tracker, row = _activity(user)
    report = _report(user, project, row)
    prefill = {r["path"]: r for r in report["prefill"]}

    assert report["facts_state"] == FactsState.READY
    assert prefill["header.activity"]["value"] == "Household sensitisation drive"
    assert prefill["header.start_date"]["value"] == "2026-09-10"
    assert prefill["header.community_name"]["value"] == "Unguwar Rimi"
    assert prefill["header.status"]["value"] == "completed"
    assert [s["key"] for s in report["sections"]] == [
        "intro_overview",
        "activity_brief",
        "results_accomplishments",
        "challenges_mitigation",
        "lessons_recommendations",
        "unintended_outcomes",
        "means_of_verification",
    ]


# --- GESI block (acceptance) ------------------------------------------------ #
def test_gesi_block_matches_the_attendance_fixture_exactly():
    """Four attendees in the activity's window: 2 female, 1 male, 1 sex unrecorded;
    1 of them with a special need. The later session must not leak in."""
    user = _author()
    project, _community, _tracker, row = _activity(user)
    document = _report(user, project, row)["facts"]["document"]

    assert document["gesi"]["total"] == 4
    assert document["gesi"]["by_sex"] == {"female": 2, "male": 1, "unspecified": 1}
    assert document["gesi"]["special_need"] == 1
    assert document["gesi"]["without_special_need"] == 3
    assert document["gesi"]["session_count"] == 1
    assert [s["activity_title"] for s in document["gesi"]["sessions"]] == ["Household sensitisation drive"]
    assert (document["gesi"]["window_start"], document["gesi"]["window_end"]) == ("2026-09-10", "2026-09-11")


def test_gesi_counts_only_the_activitys_own_community():
    """A sibling community's session in the same window belongs to its own activity."""
    user = _author()
    project, _community, _tracker, row = _activity(user)
    other = make_community(project=project, ward=WardFactory(), settlement_name="Sabon Gari")
    AttendanceService.create(
        user,
        {
            "community": str(other.id),
            "project": str(project.id),
            "activity_title": "Neighbouring drive",
            "activity_start": "2026-09-10",
            "attendees": [{"full_name": "Zainab Kabir", "sex": "female"}, {"full_name": "Sani Garba", "sex": "male"}],
        },
    )

    document = _report(user, project, row)["facts"]["document"]
    assert document["gesi"]["total"] == 4  # unchanged by the neighbour


def test_gesi_edit_requires_a_justification_and_keeps_the_computed_value():
    user = _author()
    project, _community, _tracker, row = _activity(user)
    report = _report(user, project, row)

    refused = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": "gesi.total", "value": 6}]}, template="activity")
    assert (refused["success"], refused["error_code"]) == (False, "VALIDATION_ERROR")

    accepted = ReportService.update_report(
        user,
        report["id"],
        {"prefill_overrides": [{"path": "gesi.total", "value": 6, "justification": "Two attendees signed the paper sheet after the session closed."}]},
        template="activity",
    )
    assert accepted["success"], accepted
    row_out = {r["path"]: r for r in accepted["data"]["prefill"]}["gesi.total"]
    assert (row_out["value"], row_out["deterministic_value"], row_out["edited"]) == (6, 4, True)


def test_an_undated_activity_falls_back_to_the_reporting_period():
    """Field rows are often typed up without dates; the report period is then the
    only window there is, and the block must still compute rather than read zero."""
    user = _author()
    project, community, _tracker, _row = _activity(user)
    undated = ImplementationTrackerService.add_row(user, community.id, {"activity": "Undated follow-up", "status": "ongoing"})["data"]["row"]

    document = _report(user, project, undated)["facts"]["document"]
    assert (document["gesi"]["window_start"], document["gesi"]["window_end"]) == ("2026-09-01", "2026-09-30")
    assert document["gesi"]["total"] == 4  # the September session, not the October one


# --- Budget (manual elements) ----------------------------------------------- #
def test_budget_amounts_are_manual_and_need_no_justification():
    """No platform record holds a budget, so supplying one is not an override of
    anything — but it is still stored, audited and printed like every other figure."""
    user = _author()
    project, _community, _tracker, row = _activity(user)
    report = _report(user, project, row)
    prefill = {r["path"]: r for r in report["prefill"]}

    assert prefill["budget.amount_budgeted"]["manual"] is True
    assert prefill["budget.amount_budgeted"]["justification_required"] is False
    assert prefill["budget.amount_budgeted"]["deterministic_value"] is None

    saved = ReportService.update_report(
        user,
        report["id"],
        {"prefill_overrides": [{"path": "budget.amount_budgeted", "value": 250000}, {"path": "budget.amount_spent", "value": 210500}]},
        template="activity",
    )
    assert saved["success"], saved
    rows = {r["path"]: r for r in saved["data"]["prefill"]}
    assert (rows["budget.amount_budgeted"]["value"], rows["budget.amount_spent"]["value"]) == (250000, 210500)


def test_variance_is_shown_and_follows_the_effective_amounts():
    """REP-05: "budget vs spent, variance shown".

    Variance cannot come from a facts builder — it depends on the manually supplied
    amounts, which only exist at serialization time.
    """
    user = _author()
    project, _community, _tracker, row = _activity(user)
    report = _report(user, project, row)

    # With neither amount supplied there is no variance — not a variance of zero.
    assert {r["path"]: r for r in report["prefill"]}["budget.variance"]["value"] is None

    saved = ReportService.update_report(
        user,
        report["id"],
        {"prefill_overrides": [{"path": "budget.amount_budgeted", "value": 250000}, {"path": "budget.amount_spent", "value": 210500}]},
        template="activity",
    )
    variance = {r["path"]: r for r in saved["data"]["prefill"]}["budget.variance"]
    assert variance["value"] == 39500
    assert variance["label"] == "Variance (₦)"
    # Both amounts are manual, so the platform's own numbers imply no variance at all.
    assert variance["deterministic_value"] is None

    # Spending more than budgeted reads as a negative variance, not an error.
    overspent = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": "budget.amount_spent", "value": 260000}]}, template="activity")
    assert {r["path"]: r for r in overspent["data"]["prefill"]}["budget.variance"]["value"] == -10000


def test_variance_is_read_only():
    """There is nothing to justify about a subtraction, and a variance that drifted
    from its operands would make the report lie about its own arithmetic."""
    user = _author()
    project, _community, _tracker, row = _activity(user)
    report = _report(user, project, row)

    assert {r["path"]: r for r in report["prefill"]}["budget.variance"]["readonly"] is True
    refused = ReportService.update_report(
        user, report["id"], {"prefill_overrides": [{"path": "budget.variance", "value": 1, "justification": "nicer number"}]}, template="activity"
    )
    assert (refused["success"], refused["error_code"]) == (False, "VALIDATION_ERROR")


def test_variance_needs_both_amounts_before_it_computes():
    user = _author()
    project, _community, _tracker, row = _activity(user)
    report = _report(user, project, row)

    half = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": "budget.amount_budgeted", "value": 250000}]}, template="activity")
    assert {r["path"]: r for r in half["data"]["prefill"]}["budget.variance"]["value"] is None


def test_a_negative_amount_is_rejected():
    """REP-05: ₦ amounts are ≥ 0."""
    user = _author()
    project, _community, _tracker, row = _activity(user)
    report = _report(user, project, row)

    result = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": "budget.amount_spent", "value": -5}]}, template="activity")
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")
    assert "cannot be below 0" in result["message"]


def test_a_non_numeric_amount_is_rejected():
    user = _author()
    project, _community, _tracker, row = _activity(user)
    report = _report(user, project, row)

    result = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": "budget.amount_spent", "value": "a lot"}]}, template="activity")
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")


# --- Scope-options picker --------------------------------------------------- #
def test_scope_options_lists_the_projects_activities():
    """What the create dialog offers before an instance exists."""
    user = _author()
    project, community, _tracker, row = _activity(user)

    result = ReportService.scope_options(user, "activity", str(project.id))
    assert result["success"], result
    options = result["data"]["tracker_row"]
    assert row["row_id"] in {o["row_id"] for o in options}
    picked = next(o for o in options if o["row_id"] == row["row_id"])
    assert (picked["activity"], picked["community_name"], picked["start_date"]) == ("Household sensitisation drive", "Unguwar Rimi", "2026-09-10")
    assert picked["community"] == str(community.id)


def test_scope_options_are_empty_for_a_template_with_no_anchor():
    user = _author()
    project, _community, _tracker, _row = _activity(user)
    assert ReportService.scope_options(user, "weekly", str(project.id))["data"] == {}


def test_scope_options_needs_a_project():
    user = _author()
    result = ReportService.scope_options(user, "activity", "")
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")


# --- The shared lifecycle still applies ------------------------------------- #
def test_the_activity_template_rides_the_same_lifecycle_to_an_approved_pdf():
    user = _author()
    project, _community, _tracker, row = _activity(user)
    report = _report(user, project, row)

    # An ungrounded numeral blocks approval here exactly as it does on weekly.
    ReportService.update_report(user, report["id"], {"sections": {"intro_overview": {"text": "We reached 4 participants, of whom 99 were women."}}}, template="activity")
    submitted = ReportService.submit_for_review(user, report["id"], template="activity")
    assert submitted["success"], submitted
    blocked = ReportService.approve(user, report["id"], template="activity")
    assert (blocked["success"], blocked["error_code"]) == (False, "VALIDATION_ERROR")

    ReportService.update_report(user, report["id"], {"sections": {"intro_overview": {"text": "We reached 4 participants, of whom 2 were women."}}}, template="activity")
    approved = ReportService.approve(user, report["id"], template="activity")
    assert approved["success"], approved
    assert approved["data"]["state"] == "approved"

    pdf = ReportService.export_pdf(user, report["id"], template="activity")
    assert pdf["success"], pdf
    assert pdf["data"]["bytes"][:5] == b"%PDF-"
