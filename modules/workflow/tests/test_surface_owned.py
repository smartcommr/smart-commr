"""
Surface-owned tools (W-REP-008): a record reviewed somewhere other than the generic
queue. The queue hides it, `review()` refuses it, an ingest handler runs inside the
record's savepoint and may refuse the record cleanly, and only the owning surface
may move it — through `advance_owned_submission`, which is refused for any tool that
is not registered as owned.
"""

import uuid

import pytest

from forms_engine.tests.factories import FormSchemaFactory
from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from workflow import services as workflow_services
from workflow.enums import SubmissionState
from workflow.models import Submission
from workflow.services import WorkflowService, register_ingest_handler, register_surface_owner, surface_owner

from .factories import SubmissionFactory

pytestmark = pytest.mark.django_db

OWNED = "test_owned_tool"


@pytest.fixture
def owned_tool():
    FormSchemaFactory(code=OWNED, version=1, document={"type": "object"})
    register_surface_owner(OWNED, "reporting")
    yield OWNED
    workflow_services._SURFACE_OWNED.pop(OWNED, None)
    workflow_services._INGEST_HANDLERS.pop(OWNED, None)


def _record(**kw) -> dict:
    base = {"device_id": "dev-owned", "client_uuid": uuid.uuid4(), "tool_code": OWNED, "form_version": 1, "payload": {}}
    base.update(kw)
    return base


def test_surface_owner_is_looked_up_by_tool_code(owned_tool):
    assert surface_owner(owned_tool) == "reporting"
    assert surface_owner("mob05_stakeholder") == ""


def test_an_owned_record_stays_synced_and_the_ingest_handler_sees_the_saved_row(owned_tool):
    seen = []
    register_ingest_handler(owned_tool, lambda submission: (seen.append(submission.pk), {"success": True})[1])
    user = UserFactory()

    result = WorkflowService.create_submission(user, _record())

    assert result["success"], result
    row = Submission.objects.get(id=result["data"]["id"])
    assert row.state == SubmissionState.SYNCED
    assert seen == [row.pk]


def test_an_ingest_refusal_rejects_only_that_record_and_leaves_no_row(owned_tool):
    register_ingest_handler(owned_tool, lambda submission: {"success": False, "message": "A community is required for an activity report.", "error_code": "VALIDATION_ERROR"})
    user = UserFactory()

    result = WorkflowService.create_submission(user, _record())

    assert result["success"] is False
    assert result["error_code"] == "VALIDATION_ERROR"
    assert result["data"]["errors"][0]["message"] == "A community is required for an activity report."
    assert Submission.objects.filter(tool_code=owned_tool).count() == 0


def test_the_generic_queue_hides_owned_tools_and_review_refuses_them(owned_tool):
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    owned = SubmissionFactory(tool_code=owned_tool)
    ordinary = SubmissionFactory()

    queue = WorkflowService.list_queue(reviewer)
    ids = {row["id"] for row in queue["data"]["items"]}
    assert str(ordinary.id) in ids
    assert str(owned.id) not in ids

    refused = WorkflowService.review(reviewer, owned.id, "approve")
    assert refused["success"] is False
    assert refused["error_code"] == "INVALID_TRANSITION"
    assert "Reports Studio" in refused["message"]


def test_advance_owned_submission_walks_synced_to_approved_and_publishes(owned_tool):
    from common import events

    heard = []
    events.subscribe("submission.approved", heard.append)
    try:
        actor = UserFactory()
        owned = SubmissionFactory(tool_code=owned_tool)

        claimed = WorkflowService.advance_owned_submission(actor, owned.id, SubmissionState.UNDER_REVIEW, reason_code="CLAIMED_IN_REPORTS_STUDIO")
        assert claimed["success"], claimed
        owned.refresh_from_db()
        assert owned.state == SubmissionState.UNDER_REVIEW

        # Idempotent: claiming again is a success, not an illegal edge.
        assert WorkflowService.advance_owned_submission(actor, owned.id, SubmissionState.UNDER_REVIEW)["success"]

        approved = WorkflowService.advance_owned_submission(actor, owned.id, SubmissionState.APPROVED, reason_code="APPROVED_IN_REPORTS_STUDIO", surface_ref={"report": "r-1"})
        assert approved["success"], approved
        owned.refresh_from_db()
        assert owned.state == SubmissionState.APPROVED
        assert owned.reviewed_by_id == actor.id
        assert owned.reason_code == "APPROVED_IN_REPORTS_STUDIO"
        assert [h["submission"] for h in heard] == [str(owned.id)]
    finally:
        events.unsubscribe("submission.approved", heard.append)


def test_advance_owned_submission_jumps_straight_from_synced_to_approved_through_the_legal_edges(owned_tool):
    actor = UserFactory()
    owned = SubmissionFactory(tool_code=owned_tool)

    result = WorkflowService.advance_owned_submission(actor, owned.id, SubmissionState.APPROVED)

    assert result["success"], result
    owned.refresh_from_db()
    assert owned.state == SubmissionState.APPROVED


def test_advance_owned_submission_refuses_a_tool_nobody_owns():
    """The ownership check is the whole guard: an ordinary record can never be
    approved without `review_submissions` by borrowing this path."""
    actor = UserFactory()
    ordinary = SubmissionFactory()

    result = WorkflowService.advance_owned_submission(actor, ordinary.id, SubmissionState.APPROVED)

    assert result["success"] is False
    assert result["error_code"] == "FORBIDDEN"
    ordinary.refresh_from_db()
    assert ordinary.state == SubmissionState.SYNCED


def test_advance_owned_submission_refuses_verdicts_it_does_not_own(owned_tool):
    actor = UserFactory()
    owned = SubmissionFactory(tool_code=owned_tool)

    # `redo_requested` stays the review queue's alone: it asks the worker to re-file,
    # which is a conversation a surface has no way to hold.
    assert WorkflowService.advance_owned_submission(actor, owned.id, SubmissionState.REDO_REQUESTED)["error_code"] == "INVALID_TRANSITION"
    assert WorkflowService.advance_owned_submission(actor, uuid.uuid4(), SubmissionState.APPROVED)["error_code"] == "NOT_FOUND"


def test_a_surface_may_reject_but_never_without_a_reason(owned_tool):
    """Rejection became a surface verb in phase 39, for a verdict reached by a rule
    rather than by a person: a REP-03 payment sheet held for its attendance, whose
    attendance arrives naming people the sheet does not pay. The worker still has to
    be told why — they read it in their outcomes and re-file — so a bare rejection is
    refused here rather than reaching the device as a blank refusal."""
    actor = UserFactory()
    owned = SubmissionFactory(tool_code=owned_tool)

    bare = WorkflowService.advance_owned_submission(actor, owned.id, SubmissionState.REJECTED)
    assert bare["error_code"] == "VALIDATION_ERROR"

    reasoned = WorkflowService.advance_owned_submission(
        actor, owned.id, SubmissionState.REJECTED, reason_code="PAYEES_NOT_ON_ATTENDANCE", reason="Row 2 is not on the attendance sheet."
    )
    assert reasoned["success"], reasoned
    owned.refresh_from_db()
    assert owned.state == SubmissionState.REJECTED
    assert owned.reason_code == "PAYEES_NOT_ON_ATTENDANCE"


def test_an_unowned_tool_can_never_be_rejected_by_a_surface():
    """The ownership check is what keeps this from being a generic bypass — the
    same argument that lets it skip `authorize()`."""
    actor = UserFactory()
    ordinary = SubmissionFactory(tool_code="mob02_screening")

    result = WorkflowService.advance_owned_submission(actor, ordinary.id, SubmissionState.REJECTED, reason_code="NOPE", reason="no")

    assert result["error_code"] == "FORBIDDEN"


def test_a_superseded_owned_record_cannot_be_approved(owned_tool):
    actor = UserFactory()
    owned = SubmissionFactory(tool_code=owned_tool, state=SubmissionState.SUPERSEDED)

    result = WorkflowService.advance_owned_submission(actor, owned.id, SubmissionState.APPROVED)

    assert result["error_code"] == "INVALID_TRANSITION"


def test_submission_state_reads_one_state_or_none(owned_tool):
    owned = SubmissionFactory(tool_code=owned_tool)
    assert WorkflowService.submission_state(owned.id) == SubmissionState.SYNCED
    assert WorkflowService.submission_state(uuid.uuid4()) is None
    assert WorkflowService.submission_state(None) is None
