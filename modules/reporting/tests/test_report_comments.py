"""Comments on a report (W-REP-009): discussion, not mutation."""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from reporting.enums import ReportState
from reporting.services import ReportService
from workflow.enums import SubmissionState
from workflow.services import WorkflowService

from .field_helpers import field_report, reviewer, setting, worker

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


def test_a_comment_lands_on_the_report_or_on_a_section_and_shows_in_the_detail():
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    boss = reviewer()

    whole = ReportService.add_comment(boss, report.id, {"body": "Please name the two dialogues."}, template="weekly")
    assert whole["success"] and whole["http_status"] == 201, whole
    assert whole["data"]["section_key"] is None and whole["data"]["can_delete"] is True

    on_section = ReportService.add_comment(boss, report.id, {"body": "Which Thursday?", "section_key": "target_achieved"}, template="weekly")
    assert on_section["success"], on_section
    assert on_section["data"]["section_key"] == "target_achieved"

    detail = ReportService.get_report(boss, report.id, template="weekly")["data"]
    assert [c["body"] for c in detail["comments"]] == ["Please name the two dialogues.", "Which Thursday?"]
    assert detail["permissions"]["can_comment"] is True
    listed = ReportService.list_field_reports(boss, {})["data"]["results"][0]
    assert listed["comment_count"] == 2


def test_an_unknown_section_or_an_empty_body_is_refused():
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    boss = reviewer()
    assert ReportService.add_comment(boss, report.id, {"body": "x", "section_key": "nope"}, template="weekly")["error_code"] == "VALIDATION_ERROR"
    assert ReportService.add_comment(boss, report.id, {"body": "   "}, template="weekly")["error_code"] == "VALIDATION_ERROR"


def test_only_the_author_may_remove_a_comment_and_removal_is_soft():
    from reporting.models import ReportComment

    project, community, _ = setting()
    report = field_report(worker(), project, community)
    author = reviewer()
    other = user_with_permissions(Permission.APPROVE_REPORTS)
    comment = ReportService.add_comment(author, report.id, {"body": "Mine."}, template="weekly")["data"]

    assert ReportService.delete_comment(other, report.id, comment["id"], template="weekly")["error_code"] == "FORBIDDEN"
    removed = ReportService.delete_comment(author, report.id, comment["id"], template="weekly")
    assert removed["success"] and removed["data"]["deleted"] is True
    assert ReportService.list_comments(author, report.id, template="weekly")["data"] == []
    assert ReportComment.objects.get(id=comment["id"]).deleted_at is not None
    assert ReportService.delete_comment(author, report.id, comment["id"], template="weekly")["error_code"] == "NOT_FOUND"


def test_the_first_comment_claims_the_mirrored_submission():
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    assert WorkflowService.submission_state(report.submission_id) == SubmissionState.SYNCED

    ReportService.add_comment(reviewer(), report.id, {"body": "Looking at this now."}, template="weekly")

    assert WorkflowService.submission_state(report.submission_id) == SubmissionState.UNDER_REVIEW


def test_comments_are_allowed_on_an_approved_report_but_not_a_superseded_one():
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    boss = reviewer()
    approved = ReportService.approve(boss, report.id, template="weekly")
    assert approved["success"] and approved["data"]["state"] == ReportState.APPROVED, approved
    assert ReportService.add_comment(boss, report.id, {"body": "Nice work."}, template="weekly")["success"]

    report.refresh_from_db()
    report.state = ReportState.SUPERSEDED
    report.save(update_fields=["state"])
    assert ReportService.add_comment(boss, report.id, {"body": "Too late."}, template="weekly")["error_code"] == "INVALID_TRANSITION"


def test_an_approver_without_manage_reports_may_still_comment():
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    approver = user_with_permissions(Permission.APPROVE_REPORTS)
    assert ReportService.add_comment(approver, report.id, {"body": "Approving."}, template="weekly")["success"]
    nobody = user_with_permissions(Permission.MANAGE_MONITORING)
    assert ReportService.add_comment(nobody, report.id, {"body": "?"}, template="weekly")["error_code"] == "FORBIDDEN"
