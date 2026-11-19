"""The review queue follows project assignment (phase 53)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import assign_to_project, user_with_permissions
from projects.tests.factories import make_community
from workflow.enums import SubmissionState
from workflow.services import WorkflowService

from .factories import SubmissionFactory

pytestmark = [pytest.mark.django_db, pytest.mark.project_scoped]


def test_a_reviewer_sees_only_their_projects_submissions():
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    mine, theirs = make_community(), make_community(settlement_name="Elsewhere")
    sub_mine = SubmissionFactory(community=mine, project=mine.project, state=SubmissionState.SYNCED)
    sub_theirs = SubmissionFactory(community=theirs, project=theirs.project, state=SubmissionState.SYNCED)
    assign_to_project(reviewer, mine.project_id)

    ids = {s["id"] for s in WorkflowService.list_queue(reviewer)["data"]["items"]}
    assert ids == {str(sub_mine.id)}
    assert not WorkflowService.get_submission(reviewer, sub_theirs.id)["success"]


def test_a_reviewer_on_no_project_sees_an_empty_queue():
    community = make_community()
    SubmissionFactory(community=community, project=community.project, state=SubmissionState.SYNCED)
    assert WorkflowService.list_queue(user_with_permissions(Permission.REVIEW_SUBMISSIONS))["data"]["items"] == []
