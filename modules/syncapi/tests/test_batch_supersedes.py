"""
`supersedes` over the wire (contract §7.6): a correction pushed in a later batch.

The workflow suite covers the state rules; this covers the transport promises the Flutter
team builds against — that the field is optional, that a correction reports `accepted` like
any other record, that a refusal comes back as a per-record `rejected` with a reason a field
worker can act on rather than failing the whole batch, and that the retired record shows up
in the inbox stream the device already polls.
"""

import uuid

import pytest

from identity.tests.factories import UserFactory
from syncapi.services import SyncapiService
from workflow.enums import SubmissionState
from workflow.services import WorkflowService

from .helpers import publish_tool, record

pytestmark = pytest.mark.django_db


def _result(response: dict, client_uuid) -> dict:
    return next(r for r in response["data"]["results"] if r["client_uuid"] == str(client_uuid))


def test_a_correction_in_a_later_batch_is_accepted_and_retires_the_original():
    publish_tool()
    user = UserFactory()
    dev = "handset-supersede"
    original = uuid.uuid4()
    SyncapiService.push_batch(user, dev, 1, [record(client_uuid=original, payload={"name": "Aisha Belo"})], token_device_id=dev)

    correction = uuid.uuid4()
    pushed = SyncapiService.push_batch(
        user,
        dev,
        2,
        [record(client_uuid=correction, supersedes=original, payload={"name": "Aisha Bello"})],
        token_device_id=dev,
    )

    assert _result(pushed, correction)["status"] == "accepted"
    outcomes = {o["client_uuid"]: o["state"] for o in WorkflowService.list_device_outcomes(user, dev)["data"]}
    assert outcomes[str(original)] == SubmissionState.SUPERSEDED
    # Both records keep server ids the device can still resolve — the correction did not
    # erase its predecessor, it retired it (the diff is what an auditor reads later).
    assert {str(original), str(correction)} <= set(WorkflowService.id_map_for_device(dev))


def test_a_record_without_the_field_is_unaffected():
    """The old-client guarantee: this is why the server can ship ahead of the app."""
    publish_tool()
    user = UserFactory()
    dev = "handset-old-client"

    pushed = SyncapiService.push_batch(user, dev, 1, [record(), record(seq=2)], token_device_id=dev)

    assert [r["status"] for r in pushed["data"]["results"]] == ["accepted", "accepted"]
    assert len(WorkflowService.id_map_for_device(dev)) == 2


def test_a_refused_correction_rejects_only_its_own_record():
    """One bad reference must not cost the batch. The rest commits and the device gets a
    plain-language reason on the single record it can act on (§2)."""
    publish_tool()
    user = UserFactory()
    dev = "handset-mixed"
    good = uuid.uuid4()

    pushed = SyncapiService.push_batch(
        user,
        dev,
        1,
        [record(client_uuid=good, seq=1), record(supersedes=uuid.uuid4(), seq=2)],
        token_device_id=dev,
    )

    statuses = [r["status"] for r in pushed["data"]["results"]]
    assert statuses == ["accepted", "rejected"]
    assert "Send it as a new record instead" in _result(pushed, pushed["data"]["results"][1]["client_uuid"])["reason"]
    assert len(WorkflowService.id_map_for_device(dev)) == 1  # the good record still landed


def test_a_correction_and_its_target_can_ride_the_same_batch():
    """`seq` orders a batch, so a device that captures and corrects offline can push both at
    once — the referent just has to come first, which the contract already requires (§2)."""
    publish_tool()
    user = UserFactory()
    dev = "handset-same-batch"
    original, correction = uuid.uuid4(), uuid.uuid4()

    pushed = SyncapiService.push_batch(
        user,
        dev,
        1,
        [record(client_uuid=correction, supersedes=original, seq=2), record(client_uuid=original, seq=1)],
        token_device_id=dev,
    )

    assert [_result(pushed, u)["status"] for u in (original, correction)] == ["accepted", "accepted"]
    outcomes = {o["client_uuid"]: o["state"] for o in WorkflowService.list_device_outcomes(user, dev)["data"]}
    assert outcomes[str(original)] == SubmissionState.SUPERSEDED
