"""
A deferred community reference has a precondition the device must meet
(W-SYS-026, contract §2 and §7.9).

`push_batch` processes a batch **in `seq` order** and deferral works by finding
the MOB-04 the client_uuid belongs to. Send the assessment first and there is
nothing on record yet: the reference is read as dangling and the foreign key
refuses it — the very failure deferral exists to prevent, reintroduced by
ordering alone.

§2 has always asked that cross-references be ordered so the referent carries the
lower `seq`. This is the case where ignoring it costs a record, which is why the
contract states it as mandatory and why both orders are measured here rather than
assumed. It lives in `syncapi` because batch ordering is `push_batch`'s business
and `workflow` sits below it in the layers (W-BE-001).
"""

import uuid

import pytest

from identity.tests.factories import UserFactory
from syncapi.services import SyncapiService

from .helpers import publish_tool

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "mapping_seq,assessment_seq,expected",
    [(1, 2, "accepted"), (2, 1, "rejected")],
    ids=["mapping first", "mapping second"],
)
def test_the_mapping_must_carry_the_lower_seq_in_a_shared_batch(mapping_seq, assessment_seq, expected):
    publish_tool("mob04_community", 1)
    publish_tool("mob09_needs", 1)
    device = f"dev-seq-{mapping_seq}{assessment_seq}"
    mapping_uuid = uuid.uuid4()

    records = [
        {"client_uuid": mapping_uuid, "tool_code": "mob04_community", "form_version": 1, "payload": {}, "seq": mapping_seq},
        {
            "client_uuid": uuid.uuid4(),
            "tool_code": "mob09_needs",
            "form_version": 1,
            # Both places the device names it: the envelope anchor and the payload
            # the back-fill later matches on.
            "community": str(mapping_uuid),
            "payload": {"community": str(mapping_uuid)},
            "seq": assessment_seq,
        },
    ]

    result = SyncapiService.push_batch(UserFactory(), device, 1, records, token_device_id=device)
    assessment = next(r for r in result["data"]["results"] if r["client_uuid"] != mapping_uuid)

    assert assessment["status"] == expected
