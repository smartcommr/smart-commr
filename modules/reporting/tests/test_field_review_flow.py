"""A field report through the Studio (W-REP-008/009, FR-W-073): edit with
provenance, approve, and the mirrored submission follows."""

import pytest

from reporting.enums import ReportState
from reporting.services import ReportService
from workflow.enums import SubmissionState
from workflow.services import WorkflowService

from .field_helpers import field_report, payload, reviewer, setting, worker

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


def test_a_reviewers_edit_is_recorded_beside_the_workers_words_and_claims_the_record():
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    boss = reviewer()

    saved = ReportService.update_report(boss, report.id, {"sections": {"successes": {"text": "<p>The Emir endorsed the campaign publicly.</p>"}}}, template="weekly")
    assert saved["success"], saved
    section = next(s for s in saved["data"]["sections"] if s["key"] == "successes")
    assert section["field_authored"] is True
    assert section["edited_after_submission"] is True
    assert section["submitted_text"] == "<p>Traditional leader endorsed the campaign publicly.</p>"
    untouched = next(s for s in saved["data"]["sections"] if s["key"] == "challenges")
    assert untouched["edited_after_submission"] is False
    assert saved["data"]["submission"]["state"] == SubmissionState.UNDER_REVIEW
    assert saved["data"]["source"] == "field"
    assert saved["data"]["submitted_by"]["name"] == "Amina Yusuf"


def test_approval_closes_the_mirrored_submission_and_publishes_both_events():
    from common import events

    heard = []
    events.subscribe("submission.approved", heard.append)
    try:
        project, community, _ = setting()
        report = field_report(worker(), project, community)
        boss = reviewer()

        result = ReportService.approve(boss, report.id, template="weekly")
        assert result["success"], result
        assert result["data"]["state"] == ReportState.APPROVED
        assert WorkflowService.submission_state(report.submission_id) == SubmissionState.APPROVED
        assert [h["submission"] for h in heard] == [str(report.submission_id)]
        assert result["data"]["permissions"]["can_export"] is True
    finally:
        events.unsubscribe("submission.approved", heard.append)


def test_open_flags_still_block_approval_of_a_field_report():
    project, community, _ = setting()
    body = {**payload("rep01_weekly"), "summary_of_activities": "We reached 412 households."}
    report = field_report(worker(), project, community, body=body)

    refused = ReportService.approve(reviewer(), report.id, template="weekly")
    assert refused["success"] is False and refused["error_code"] == "VALIDATION_ERROR"
    assert WorkflowService.submission_state(report.submission_id) == SubmissionState.SYNCED


def test_a_correction_is_refused_once_a_reviewer_has_claimed_the_report():
    """The §7.6 window closes on the first reviewer touch."""
    import uuid

    from .field_helpers import push

    project, community, _ = setting()
    user = worker()
    original = uuid.uuid4()
    report = field_report(user, project, community, client_uuid=original)
    ReportService.add_comment(reviewer(), report.id, {"body": "Reviewing."}, template="weekly")

    correction = push(user, project, community, "rep01_weekly", payload("rep01_weekly"), supersedes=original)
    assert correction["success"] is False
    assert correction["error_code"] == "INVALID_TRANSITION"


def test_a_superseded_report_cannot_be_edited_and_its_detail_says_so():
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    report.state = ReportState.SUPERSEDED
    report.save(update_fields=["state"])
    boss = reviewer()
    assert ReportService.update_report(boss, report.id, {"title": "x"}, template="weekly")["error_code"] == "INVALID_TRANSITION"
    detail = ReportService.get_report(boss, report.id, template="weekly")["data"]
    assert detail["permissions"]["can_edit"] is False and detail["permissions"]["can_comment"] is False


def test_the_detail_carries_the_workers_grids_as_field_grids():
    project, community, _ = setting()
    report = field_report(worker(), project, community, tool_code="rep02_monthly")
    detail = ReportService.get_report(reviewer(), report.id, template="monthly")["data"]
    grids = {g["key"]: g for g in detail["field_grids"]}
    assert set(grids) == {"activities", "program_performance", "sign_off"}
    assert grids["activities"]["rows"][0]["activity"] == "Health workshop"
    assert grids["activities"]["rows"][0]["participants"] == 34
    assert [c["key"] for c in grids["sign_off"]["columns"]] == ["name", "role", "date"]
