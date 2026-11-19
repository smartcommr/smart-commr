"""AuditService.record(), payload hashing, and append-only enforcement (W-SYS-041)."""

import hashlib
import json

import pytest

from audit.enums import AuditVerb
from audit.services import AuditService, hash_payload

pytestmark = pytest.mark.django_db


def test_hash_payload_is_canonical_sha256():
    payload = {"b": 2, "a": 1}
    expected = hashlib.sha256(json.dumps({"a": 1, "b": 2}, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
    assert hash_payload(payload) == expected


def test_hash_payload_empty_is_blank():
    assert hash_payload(None) == ""
    assert hash_payload({}) == ""


def test_record_writes_row_with_hash():
    event = AuditService.record(verb=AuditVerb.LOGIN, entity_type="identity.User", entity_id="abc", payload={"x": 1}, ip="9.9.9.9")
    assert event is not None
    assert event.pk is not None
    assert event.verb == AuditVerb.LOGIN
    assert event.ip == "9.9.9.9"
    assert len(event.payload_hash) == 64


def test_append_only_save_and_delete_blocked():
    event = AuditService.record(verb=AuditVerb.LOGIN)
    with pytest.raises(ValueError):
        event.verb = AuditVerb.LOGOUT
        event.save()
    with pytest.raises(ValueError):
        event.delete()


def test_record_never_raises_on_bad_input():
    # An over-long verb would violate the column; record() must swallow and return None.
    result = AuditService.record(verb="x" * 100)
    assert result is None
