"""client_uuid → server_id remapping across tools and batches (M-DATA-004)."""

import uuid

import pytest

from identity.tests.factories import UserFactory
from syncapi.services import SyncapiService

from .helpers import publish_tool, record

pytestmark = pytest.mark.django_db


def test_id_map_maps_client_uuid_to_server_id():
    publish_tool()
    user = UserFactory()
    dev = "dev-E"
    c1, c2 = uuid.uuid4(), uuid.uuid4()

    r = SyncapiService.push_batch(user, dev, 1, [record(client_uuid=c1, seq=1), record(client_uuid=c2, seq=2)], token_device_id=dev)
    id_map = r["data"]["id_map"]
    results = {res["client_uuid"]: res for res in r["data"]["results"]}

    assert str(c1) in id_map and str(c2) in id_map
    # The map resolves each client_uuid to the same server_id reported per-record.
    assert id_map[str(c1)] == results[str(c1)]["server_id"]
    assert id_map[str(c2)] == results[str(c2)]["server_id"]


def test_id_map_includes_prior_batches():
    publish_tool()
    user = UserFactory()
    dev = "dev-F"
    c1, c2 = uuid.uuid4(), uuid.uuid4()

    SyncapiService.push_batch(user, dev, 1, [record(client_uuid=c1, seq=1)], token_device_id=dev)
    r2 = SyncapiService.push_batch(user, dev, 2, [record(client_uuid=c2, seq=1)], token_device_id=dev)

    # A cross-tool reference to a record from an earlier batch still resolves.
    assert str(c1) in r2["data"]["id_map"]
    assert str(c2) in r2["data"]["id_map"]
