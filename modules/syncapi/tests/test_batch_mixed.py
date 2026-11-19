"""Mixed batch: per-record accept/reject with reasons; valid records still commit."""

import uuid

import pytest

from identity.tests.factories import UserFactory
from syncapi.services import SyncapiService
from workflow.services import WorkflowService

from .helpers import publish_tool, record

pytestmark = pytest.mark.django_db


def _committed(dev: str) -> int:
    return len(WorkflowService.id_map_for_device(dev))


def test_mixed_batch_accepts_valid_rejects_invalid():
    publish_tool()
    user = UserFactory()
    dev = "dev-C"
    good = record(seq=1)
    bad = record(client_uuid=uuid.uuid4(), tool_code="never_published", seq=2)

    r = SyncapiService.push_batch(user, dev, 1, [good, bad], token_device_id=dev)
    results = {res["client_uuid"]: res for res in r["data"]["results"]}

    assert results[str(good["client_uuid"])]["status"] == "accepted"
    assert results[str(bad["client_uuid"])]["status"] == "rejected"
    assert results[str(bad["client_uuid"])]["reason"]  # plain-language reason present
    # Only the valid record is committed — the invalid one poisons nothing.
    assert _committed(dev) == 1


def test_schema_validation_rejection_carries_field_errors():
    publish_tool(code="strict_tool", document={"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}}})
    user = UserFactory()
    dev = "dev-D"
    rec = record(client_uuid=uuid.uuid4(), tool_code="strict_tool", payload={}, seq=1)

    r = SyncapiService.push_batch(user, dev, 1, [rec], token_device_id=dev)
    res = r["data"]["results"][0]
    assert res["status"] == "rejected"
    assert res["errors"]  # jsonschema field-level errors surfaced
    assert _committed(dev) == 0


def test_unknown_project_reference_is_rejected_not_a_500():
    """A reference the server cannot resolve must cost ONE record, never the batch.

    The bug this pins (2026-07-30, found from the mobile side): Django creates
    foreign keys `DEFERRABLE INITIALLY DEFERRED`, so a submission carrying a
    `project` id that no longer exists saved without complaint and the violation
    was raised at `push_batch`'s COMMIT — long after `create_submission`'s
    `except IntegrityError` had been passed. The endpoint returned **500** for the
    whole batch.

    That is the worst possible answer on this channel. A 500 is a transport
    failure by contract, so the handset retried the identical bytes forever; and
    because an in-flight batch holds the head of its outbox queue, one stale
    reference stopped the device syncing *anything* — with up to 200 healthy
    captures rejected alongside it on every attempt. The device had no way to
    know: the project had been recreated server-side under a new id.
    """
    publish_tool()
    user = UserFactory()
    dev = "dev-UNKNOWN-PROJECT"
    good = record(seq=1)
    # A project that has never existed — indistinguishable, from here, from one
    # that was deleted or recreated after the device mirrored it.
    orphan = record(client_uuid=uuid.uuid4(), seq=2, project=str(uuid.uuid4()))

    r = SyncapiService.push_batch(user, dev, 1, [good, orphan], token_device_id=dev)

    assert r["success"] is True, "the batch itself must succeed; only a record failed"
    results = {res["client_uuid"]: res for res in r["data"]["results"]}
    assert results[str(good["client_uuid"])]["status"] == "accepted"

    bad = results[str(orphan["client_uuid"])]
    assert bad["status"] == "rejected"
    assert bad["reason"], "the worker is owed a plain-language reason"
    assert any(e.get("code") == "UNKNOWN_REFERENCE" for e in bad["errors"]), (
        "a client that wants to be specific needs the machine code"
    )

    # And the point of the whole thing: the healthy capture committed.
    assert _committed(dev) == 1


def test_unknown_community_reference_is_rejected_the_same_way():
    publish_tool()
    user = UserFactory()
    dev = "dev-UNKNOWN-COMMUNITY"
    orphan = record(seq=1, community=str(uuid.uuid4()))

    r = SyncapiService.push_batch(user, dev, 1, [orphan], token_device_id=dev)

    assert r["success"] is True
    assert r["data"]["results"][0]["status"] == "rejected"
    assert _committed(dev) == 0
