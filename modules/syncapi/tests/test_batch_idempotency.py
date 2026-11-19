"""Batch idempotency (P-QA-2): retried pushes duplicate nothing and replay byte-for-byte."""

import pytest

from identity.tests.factories import UserFactory
from syncapi.services import SyncapiService
from workflow.services import WorkflowService

from .helpers import publish_tool, record

pytestmark = pytest.mark.django_db


def _committed(dev: str) -> int:
    # id_map_for_device is workflow's public count of a device's stored submissions.
    return len(WorkflowService.id_map_for_device(dev))


def test_double_push_no_duplicates_byte_identical():
    publish_tool()
    user = UserFactory()
    dev = "dev-A"
    records = [record(seq=1), record(seq=2)]

    r1 = SyncapiService.push_batch(user, dev, 1, records, token_device_id=dev)
    assert r1["success"] is True
    assert _committed(dev) == 2

    r2 = SyncapiService.push_batch(user, dev, 1, records, token_device_id=dev)
    assert r2["success"] is True
    assert r2["data"] == r1["data"]  # byte-identical replay
    assert _committed(dev) == 2  # zero duplicates


def test_batch_over_limit_rejected():
    user = UserFactory()
    dev = "dev-B"
    records = [record() for _ in range(201)]
    r = SyncapiService.push_batch(user, dev, 1, records, token_device_id=dev)
    assert r["error_code"] == "VALIDATION_ERROR"
