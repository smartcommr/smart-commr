"""
Pre-approval corrections from the field (M-MOB05-040, M-DATA-003, sync contract §7.6).

A field worker who spots a mistake after the batch has gone had, until this landed, two
bad options: re-push the same `client_uuid` and have the correction silently discarded by
the idempotency branch, or send a new one and create a duplicate record downstream. Now the
device mints a new `client_uuid` and points `supersedes` at the original.

Two properties carry the design, and both are tested here rather than assumed:

  * the original leaves the review flow, so a supervisor never sees the same capture twice
    and nothing downstream can double-count it;
  * the window **closes when a supervisor claims the record** — narrower than
    M-MOB05-040's literal "until approved", because pulling a record out from under a
    reviewer costs somebody real work (M-DATA-003's single-owner stance is the tie-breaker).
"""

import uuid

import pytest

from forms_engine.tests.factories import FormSchemaFactory
from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from workflow.enums import REASON_SUPERSEDED_BY_CORRECTION, SubmissionState
from workflow.models import Submission
from workflow.services import WorkflowService

from .factories import SubmissionFactory

pytestmark = pytest.mark.django_db

TOOL = "mob05_stakeholder"
DEVICE = "handset-ABC123"


@pytest.fixture(autouse=True)
def schema():
    """A permissive published schema — this suite is about review states, not validation."""
    return FormSchemaFactory(code=TOOL, version=1, document={"type": "object"})


def _push(submitter, *, client_uuid=None, supersedes=None, device_id=DEVICE, tool_code=TOOL, payload=None):
    return WorkflowService.create_submission(
        submitter,
        {
            "device_id": device_id,
            "client_uuid": str(client_uuid or uuid.uuid4()),
            "tool_code": tool_code,
            "form_version": 1,
            "payload": payload if payload is not None else {"name": "Aisha Bello"},
            **({"supersedes": str(supersedes)} if supersedes else {}),
        },
    )


def _original(submitter, **kwargs):
    """A delivered record, as it stands after a successful batch push."""
    client_uuid = uuid.uuid4()
    res = _push(submitter, client_uuid=client_uuid, **kwargs)
    assert res["success"], res
    return client_uuid, Submission.objects.get(id=res["data"]["id"])


# --- the happy path -------------------------------------------------------- #
def test_a_correction_retires_the_record_it_replaces_and_links_the_pair():
    submitter = UserFactory()
    original_uuid, original = _original(submitter)

    corrected = _push(submitter, supersedes=original_uuid, payload={"name": "Aisha Bello-Sani"})

    assert corrected["success"] is True
    replacement = Submission.objects.get(id=corrected["data"]["id"])
    original.refresh_from_db()
    assert original.state == SubmissionState.SUPERSEDED
    assert original.reason_code == REASON_SUPERSEDED_BY_CORRECTION
    assert str(replacement.client_uuid) in original.reason  # names its replacement in words
    assert replacement.supersedes_id == original.id
    assert replacement.state == SubmissionState.SYNCED  # the correction queues for review as normal


def test_the_retired_record_leaves_the_review_queue():
    """A supervisor must never be shown the same capture twice. This works because
    `list_queue` filters on REVIEWABLE_STATES and `superseded` is not in it — the property
    is pinned here so nobody 'simplifies' that filter later."""
    submitter = UserFactory()
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    original_uuid, original = _original(submitter)
    corrected = _push(submitter, supersedes=original_uuid)

    queued = [row["id"] for row in WorkflowService.list_queue(reviewer)["data"]["items"]]

    assert queued == [corrected["data"]["id"]]
    assert str(original.id) not in queued


def test_a_correction_can_itself_be_corrected():
    """Chains happen: a worker fixes a name, then notices the phone. Each step retires only
    its immediate predecessor, so the history stays walkable."""
    submitter = UserFactory()
    first_uuid, first = _original(submitter)
    second_uuid = uuid.uuid4()
    _push(submitter, client_uuid=second_uuid, supersedes=first_uuid)
    third = _push(submitter, supersedes=second_uuid)

    second = Submission.objects.get(client_uuid=second_uuid)
    first.refresh_from_db()
    assert (first.state, second.state) == (SubmissionState.SUPERSEDED, SubmissionState.SUPERSEDED)
    assert Submission.objects.get(id=third["data"]["id"]).supersedes_id == second.id
    assert second.supersedes_id == first.id


def test_a_batch_retry_does_not_retire_anything_twice():
    """The whole batch may be replayed after a flaky link. The idempotency branch returns
    the stored correction and the original is left exactly as it was."""
    submitter = UserFactory()
    original_uuid, original = _original(submitter)
    correction_uuid = uuid.uuid4()
    first = _push(submitter, client_uuid=correction_uuid, supersedes=original_uuid)
    original.refresh_from_db()
    retired_at = original.updated_at

    replay = _push(submitter, client_uuid=correction_uuid, supersedes=original_uuid)

    assert replay["success"] is True
    assert replay["data"]["id"] == first["data"]["id"]  # same record, not a second one
    original.refresh_from_db()
    assert original.state == SubmissionState.SUPERSEDED
    assert original.updated_at == retired_at
    assert Submission.objects.filter(client_uuid=correction_uuid).count() == 1


# --- the window closes ----------------------------------------------------- #
def test_a_record_under_review_cannot_be_replaced_from_the_device():
    """The narrowing, and the reason for it: a supervisor holding the record would otherwise
    watch it change under their hands. The refusal names what the worker should do."""
    submitter = UserFactory()
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    original_uuid, original = _original(submitter)
    WorkflowService.transition(reviewer, original, SubmissionState.UNDER_REVIEW)

    refused = _push(submitter, supersedes=original_uuid)

    assert (refused["success"], refused["error_code"]) == (False, "INVALID_TRANSITION")
    assert "reviewing that record right now" in refused["message"]
    original.refresh_from_db()
    assert original.state == SubmissionState.UNDER_REVIEW  # untouched
    assert Submission.objects.count() == 1  # and no orphan correction was stored


def test_an_approved_record_cannot_be_replaced_from_the_device():
    """Approved records are the official pool (W-SYS-040). A correction there is a
    supervisor's job on the web, not a silent device overwrite."""
    submitter = UserFactory()
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    original_uuid, original = _original(submitter)
    WorkflowService.transition(reviewer, original, SubmissionState.UNDER_REVIEW)
    WorkflowService.transition(reviewer, original, SubmissionState.APPROVED)

    refused = _push(submitter, supersedes=original_uuid)

    assert (refused["success"], refused["error_code"]) == (False, "INVALID_TRANSITION")
    assert "already been approved" in refused["message"]
    assert Submission.objects.count() == 1


def test_a_rejected_record_is_linked_without_a_state_change():
    """The after-rejection versioning the contract has promised since v1 (§4) and nothing
    implemented. A rejected record is already terminal and already out of every queue, so
    the correction links to it and leaves it alone."""
    submitter = UserFactory()
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    original_uuid, original = _original(submitter)
    WorkflowService.transition(reviewer, original, SubmissionState.UNDER_REVIEW)
    WorkflowService.transition(reviewer, original, SubmissionState.REJECTED, reason_code="ILLEGIBLE")

    corrected = _push(submitter, supersedes=original_uuid)

    assert corrected["success"] is True
    original.refresh_from_db()
    assert original.state == SubmissionState.REJECTED  # the verdict stands in the record
    assert original.reason_code == "ILLEGIBLE"  # and is not overwritten by the supersede
    assert Submission.objects.get(id=corrected["data"]["id"]).supersedes_id == original.id


# --- what may not be superseded -------------------------------------------- #
def test_a_device_cannot_replace_another_devices_record():
    """Single-owner capture (M-SYS-005): the reference resolves within the sending device
    only, so one handset can never retire another's work."""
    submitter = UserFactory()
    theirs_uuid, theirs = _original(submitter, device_id="handset-OTHER")

    refused = _push(submitter, supersedes=theirs_uuid, device_id=DEVICE)

    assert (refused["success"], refused["error_code"]) == (False, "VALIDATION_ERROR")
    assert "never received" in refused["message"]
    theirs.refresh_from_db()
    assert theirs.state == SubmissionState.SYNCED


def test_a_correction_cannot_cross_tools():
    submitter = UserFactory()
    FormSchemaFactory(code="mob02_screening", version=1, document={"type": "object"})
    original_uuid, _ = _original(submitter)

    refused = _push(submitter, supersedes=original_uuid, tool_code="mob02_screening")

    assert (refused["success"], refused["error_code"]) == (False, "VALIDATION_ERROR")
    assert "cannot replace" in refused["message"]


def test_an_unknown_reference_is_refused_with_advice_not_a_traceback():
    submitter = UserFactory()

    refused = _push(submitter, supersedes=uuid.uuid4())

    assert (refused["success"], refused["error_code"]) == (False, "VALIDATION_ERROR")
    assert "Send it as a new record instead" in refused["message"]


# --- the old-client guarantee ---------------------------------------------- #
def test_a_record_without_the_field_behaves_exactly_as_before():
    """The contract change is additive: the server ships ahead of the app, and a client that
    never sends `supersedes` cannot tell the difference."""
    submitter = UserFactory()

    res = _push(submitter)

    assert res["success"] is True
    stored = Submission.objects.get(id=res["data"]["id"])
    assert stored.supersedes_id is None
    assert stored.state == SubmissionState.SYNCED


def test_the_retired_record_reaches_the_device_through_the_inbox_stream():
    """Belt and braces for a lost batch response: the device learns the old record's fate
    from the outcomes stream it already polls, so local state converges either way."""
    submitter = UserFactory()
    original_uuid, original = _original(submitter)
    _push(submitter, supersedes=original_uuid)

    outcomes = WorkflowService.list_device_outcomes(submitter, DEVICE)["data"]

    retired = next(o for o in outcomes if o["client_uuid"] == str(original_uuid))
    assert retired["state"] == SubmissionState.SUPERSEDED
    assert retired["reason_code"] == REASON_SUPERSEDED_BY_CORRECTION


def test_superseded_is_terminal():
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    retired = SubmissionFactory(state=SubmissionState.SUPERSEDED)

    for target in (SubmissionState.UNDER_REVIEW, SubmissionState.APPROVED, SubmissionState.REJECTED):
        assert WorkflowService.transition(reviewer, retired, target)["error_code"] == "INVALID_TRANSITION"
