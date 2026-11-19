"""Submission state machine: legal vs illegal transitions, review, scoping (W-SYS-040, §7.5)."""

import uuid

import pytest

from forms_engine.tests.factories import FormSchemaFactory
from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import UserFactory, user_with_permissions
from projects.tests.factories import make_community
from refdata.tests.factories import StateFactory, WardFactory
from workflow.enums import SubmissionState
from workflow.services import MAX_QUEUE_PAGE_SIZE, QUEUE_PAGE_SIZE, WorkflowService, _MATERIALIZERS, register_materializer

from .factories import SubmissionFactory

pytestmark = pytest.mark.django_db


def _reviewer():
    return user_with_permissions(Permission.REVIEW_SUBMISSIONS)


def test_legal_transitions_pass():
    reviewer = _reviewer()
    sub = SubmissionFactory(state=SubmissionState.SYNCED)
    assert WorkflowService.transition(reviewer, sub, SubmissionState.UNDER_REVIEW)["success"] is True
    assert WorkflowService.transition(reviewer, sub, SubmissionState.APPROVED)["success"] is True
    assert sub.state == SubmissionState.APPROVED


def test_illegal_transition_rejected():
    reviewer = _reviewer()
    sub = SubmissionFactory(state=SubmissionState.SYNCED)
    # synced → approved skips under_review.
    assert WorkflowService.transition(reviewer, sub, SubmissionState.APPROVED)["error_code"] == "INVALID_TRANSITION"
    # terminal state has no outgoing edges.
    approved = SubmissionFactory(state=SubmissionState.APPROVED)
    assert WorkflowService.transition(reviewer, approved, SubmissionState.UNDER_REVIEW)["error_code"] == "INVALID_TRANSITION"


def test_review_approve_reject_redo():
    reviewer = _reviewer()
    approve = WorkflowService.review(reviewer, SubmissionFactory().id, "approve")
    assert approve["data"]["state"] == "approved"

    reject = WorkflowService.review(reviewer, SubmissionFactory().id, "reject", reason_code="incomplete", reason="Missing GPS")
    assert reject["data"]["state"] == "rejected"

    redo = WorkflowService.review(reviewer, SubmissionFactory().id, "request_redo", reason_code="recapture")
    assert redo["data"]["state"] == "redo_requested"


def test_reject_requires_reason():
    reviewer = _reviewer()
    assert WorkflowService.review(reviewer, SubmissionFactory().id, "reject")["error_code"] == "VALIDATION_ERROR"


def test_review_requires_permission():
    assert WorkflowService.review(UserFactory(), SubmissionFactory().id, "approve")["error_code"] == "FORBIDDEN"


def test_queue_scoped_by_geography():
    # A reviewer with review_submissions, scoped to state A, sees only state A's submissions.
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    state_a = StateFactory()
    comm_a = make_community(ward=WardFactory(lga__state=state_a))
    comm_b = make_community()
    sub_a = SubmissionFactory(community=comm_a, project=comm_a.project)
    SubmissionFactory(community=comm_b, project=comm_b.project)
    assign_geo_scope(reviewer, state_id=state_a.id)

    ids = {s["id"] for s in WorkflowService.list_queue(reviewer)["data"]["items"]}
    assert str(sub_a.id) in ids
    assert len(ids) == 1


def test_materializer_runs_on_approval():
    reviewer = _reviewer()
    seen = []
    register_materializer("mob05_stakeholder", lambda s: seen.append(s.id))
    try:
        sub = SubmissionFactory(tool_code="mob05_stakeholder")
        WorkflowService.review(reviewer, sub.id, "approve")
        assert seen == [sub.id]
    finally:
        _MATERIALIZERS.pop("mob05_stakeholder", None)


def test_create_submission_validates_payload():
    FormSchemaFactory(code="strict", version=1, document={"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}}})
    submitter = UserFactory()
    bad = WorkflowService.create_submission(submitter, {"tool_code": "strict", "form_version": 1, "device_id": "d1", "client_uuid": str(uuid.uuid4()), "payload": {}})
    assert bad["error_code"] == "VALIDATION_ERROR"
    assert bad["data"]["errors"]

    good = WorkflowService.create_submission(submitter, {"tool_code": "strict", "form_version": 1, "device_id": "d1", "client_uuid": str(uuid.uuid4()), "payload": {"name": "Ada"}})
    assert good["success"] is True


def test_submission_serializer_includes_tool_name():
    from forms_engine.tests.factories import FormSchemaFactory

    reviewer = _reviewer()
    FormSchemaFactory(code="mob05_stakeholder", title="Stakeholder Identification and Mapping Tool")
    sub = SubmissionFactory(tool_code="mob05_stakeholder")
    got = WorkflowService.get_submission(reviewer, sub.id)
    assert got["data"]["tool_name"] == "Stakeholder Identification and Mapping Tool"


def test_submission_serializer_includes_submitter_and_community():
    reviewer = _reviewer()
    submitter = UserFactory(email="field.worker@test.local", first_name="Field", last_name="Worker")
    community = make_community(settlement_name="Kofar Wambai")
    sub = SubmissionFactory(created_by=submitter, community=community, project=community.project)
    got = WorkflowService.get_submission(reviewer, sub.id)
    assert got["data"]["submitted_by"] == "Field Worker"
    assert got["data"]["community_name"] == "Kofar Wambai"


def test_submitter_none_when_unset():
    reviewer = _reviewer()
    sub = SubmissionFactory(created_by=None)
    assert WorkflowService.get_submission(reviewer, sub.id)["data"]["submitted_by"] is None


def test_create_requires_auth():
    from django.contrib.auth.models import AnonymousUser

    res = WorkflowService.create_submission(AnonymousUser(), {"tool_code": "x", "device_id": "d", "client_uuid": str(uuid.uuid4())})
    assert res["error_code"] == "UNAUTHORIZED"


def test_create_submission_unknown_schema_rejected():
    res = WorkflowService.create_submission(UserFactory(), {"tool_code": "nope", "form_version": 1, "device_id": "d", "client_uuid": str(uuid.uuid4()), "payload": {}})
    assert res["error_code"] == "VALIDATION_ERROR"


def test_get_submission_and_not_found():
    reviewer = _reviewer()
    sub = SubmissionFactory()
    assert WorkflowService.get_submission(reviewer, sub.id)["data"]["id"] == str(sub.id)
    assert WorkflowService.get_submission(reviewer, uuid.uuid4())["error_code"] == "NOT_FOUND"


def test_list_queue_requires_permission():
    assert WorkflowService.list_queue(UserFactory())["error_code"] == "FORBIDDEN"


def test_review_unknown_action_missing_and_not_reviewable():
    reviewer = _reviewer()
    assert WorkflowService.review(reviewer, SubmissionFactory().id, "bogus")["error_code"] == "VALIDATION_ERROR"
    assert WorkflowService.review(reviewer, uuid.uuid4(), "approve")["error_code"] == "NOT_FOUND"
    approved = SubmissionFactory(state=SubmissionState.APPROVED)
    assert WorkflowService.review(reviewer, approved.id, "approve")["error_code"] == "INVALID_TRANSITION"


def test_create_submission_is_idempotent():
    FormSchemaFactory(code="idem", version=1, document={"type": "object"})
    submitter = UserFactory()
    cid = str(uuid.uuid4())
    data = {"tool_code": "idem", "form_version": 1, "device_id": "d9", "client_uuid": cid, "payload": {}}
    first = WorkflowService.create_submission(submitter, data)
    second = WorkflowService.create_submission(submitter, data)
    assert first["data"]["id"] == second["data"]["id"]


# --- Review-queue pagination (W-NFR-001) ----------------------------------- #
def test_queue_returns_one_bounded_page_with_the_full_backlog_count():
    """The queue is the busiest screen and grows without bound between review
    sessions, so it pages on the server; `count` still tells the reviewer how much
    work is waiting behind the page."""
    reviewer = _reviewer()
    for _ in range(7):
        SubmissionFactory(state=SubmissionState.SYNCED)

    page = WorkflowService.list_queue(reviewer, {"limit": 3})["data"]

    assert len(page["items"]) == 3
    assert page["count"] == 7  # the whole backlog, not the page
    assert (page["limit"], page["offset"]) == (3, 0)


def test_paging_through_the_queue_covers_every_record_exactly_once():
    reviewer = _reviewer()
    expected = {str(SubmissionFactory(state=SubmissionState.SYNCED).id) for _ in range(10)}

    seen: list[str] = []
    for offset in range(0, 12, 4):
        seen.extend(row["id"] for row in WorkflowService.list_queue(reviewer, {"limit": 4, "offset": offset})["data"]["items"])

    assert len(seen) == len(set(seen)) == 10  # no duplicates across page boundaries
    assert set(seen) == expected  # and no gaps


def test_queue_page_size_is_clamped_and_survives_junk():
    """`?limit=all` must not resurrect the unbounded read the paging exists to stop."""
    reviewer = _reviewer()
    SubmissionFactory(state=SubmissionState.SYNCED)

    assert WorkflowService.list_queue(reviewer, {"limit": "all"})["data"]["limit"] == QUEUE_PAGE_SIZE
    assert WorkflowService.list_queue(reviewer, {"limit": 10_000})["data"]["limit"] == MAX_QUEUE_PAGE_SIZE
    assert WorkflowService.list_queue(reviewer, {"limit": 0})["data"]["limit"] == 1
    assert WorkflowService.list_queue(reviewer, {"offset": -5})["data"]["offset"] == 0
