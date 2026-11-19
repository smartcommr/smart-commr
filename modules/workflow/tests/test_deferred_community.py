"""
A capture that names a community the server does not have yet (W-SYS-026).

A handset mints its own UUIDs, and a community mapped in the field is named by a
client_uuid for as long as the device has nothing better — which is a long time,
because `materialize_community` runs on **approval**. Between capture and review,
the id the device holds is the only one that exists anywhere.

That made the most ordinary sequence in the workbook unfileable: map a community,
then assess it in the same visit with no signal. Both records queue, both push
together, the MOB-04 is accepted, and the MOB-09 naming it is refused with
UNKNOWN_REFERENCE — because `community_id` is a foreign key and a client_uuid is
not one. Retrying cannot help, and neither can the worker, who has nothing to
edit. Reported from the field 2026-08-17; it cost a completed needs assessment.

The reference cannot be resolved at ingest because there is genuinely nothing to
resolve to. So it is **deferred**: accepted with a null anchor, the client_uuid
left untouched in the payload, and filled in the moment the community exists.

These tests reach the back-fill the way production does — by materializing a
community and letting `projects` publish `community.materialized`, which
`WorkflowConfig.ready()` subscribes to. Going through the bus is the point: the
two halves live in different layers, and a direct call between them is the one
thing the architecture forbids (W-BE-001).
"""

import uuid

import pytest

from projects.services import CommunityService, materialize_community
from projects.tests.factories import ProjectFactory, cover_states
from refdata.tests.factories import WardFactory
from workflow.services import backfill_deferred_communities, resolve_deferred_community

from .factories import SubmissionFactory

pytestmark = pytest.mark.django_db


def _mapping(**kwargs):
    """A mob04 capture carrying the geo the materializer needs."""
    ward = WardFactory()
    project = kwargs.pop("project", None) or ProjectFactory()
    cover_states(project, ward.lga.state)
    return SubmissionFactory(
        tool_code="mob04_community",
        project=project,
        community=None,
        payload={
            "state": str(ward.lga.state_id),
            "lga": str(ward.lga_id),
            "ward": str(ward.id),
            "settlement_name": "Fixture Settlement",
        },
        **kwargs,
    )


def _approve(mapping) -> str:
    """Materialize `mapping`'s community, as approval does, and return its id.

    This is also what fires `community.materialized`, so anything waiting on this
    community is linked by the time it returns.
    """
    materialize_community(mapping)
    return CommunityService.id_for_source_submission(mapping.id)


def _waiting(client_uuid, **kwargs):
    """A record captured against a community that does not exist yet."""
    return SubmissionFactory(tool_code="mob09_needs", community=None, payload={"community": str(client_uuid)}, **kwargs)


# --------------------------------------------------------------------------- #
# Ingest: resolve, defer, or refuse
# --------------------------------------------------------------------------- #
def test_a_reference_to_an_unmaterialized_community_is_deferred_not_refused():
    mapping = SubmissionFactory(tool_code="mob04_community")

    resolved, deferred = resolve_deferred_community(str(mapping.client_uuid))

    # Null anchor rather than a refusal: the record is good, its anchor is not
    # knowable yet, and those are different things.
    assert resolved is None
    assert deferred is True


def test_a_reference_to_a_materialized_community_resolves_immediately():
    # Once review has caught up this is the common case, and it needs no deferral
    # at all — the id is knowable, so it is simply resolved.
    mapping = _mapping()
    community_id = _approve(mapping)

    assert resolve_deferred_community(str(mapping.client_uuid)) == (community_id, False)


def test_a_real_community_id_passes_through_untouched():
    community_id = _approve(_mapping())

    assert resolve_deferred_community(community_id) == (community_id, False)


def test_a_reference_to_nothing_at_all_is_left_to_fail_loudly():
    # The one case that must NOT be deferred. Silently nulling a reference this
    # instance has never heard of would file the record against nothing and
    # report success — worse than the refusal it replaces, because nobody would
    # ever find out.
    stranger = str(uuid.uuid4())

    assert resolve_deferred_community(stranger) == (stranger, False)


# --------------------------------------------------------------------------- #
# Approval: the back-fill, reached through the event bus
# --------------------------------------------------------------------------- #
def test_approval_links_every_record_that_was_waiting_on_the_community():
    """The whole field sequence, in the order it actually happens."""
    mapping = _mapping()

    waiting = [_waiting(mapping.client_uuid) for _ in range(2)]
    unrelated = _waiting(uuid.uuid4())

    community_id = _approve(mapping)

    for row in waiting:
        row.refresh_from_db()
        assert str(row.community_id) == community_id
    unrelated.refresh_from_db()
    assert unrelated.community_id is None


def test_the_subscriber_is_actually_registered():
    """The back-fill is only reached if `WorkflowConfig.ready()` subscribed it.

    Worth its own test because the wiring is invisible: every assertion above
    would still pass if the two halves called each other directly, which is
    precisely what the layering forbids.
    """
    from common import events

    names = [getattr(fn, "__name__", "") for fn in events.subscribers("community.materialized")]
    assert "_on_community_materialized" in names


def test_the_backfill_never_reanchors_a_record_that_already_has_one():
    """Only records still waiting are filled — an anchor already set is somebody
    else's answer, and moving it would silently refile approved work."""
    mapping = _mapping()
    other_id = _approve(_mapping())  # a distinct community, already materialized

    already = SubmissionFactory(
        tool_code="mob09_needs",
        community_id=other_id,
        payload={"community": str(mapping.client_uuid)},
    )

    _approve(mapping)

    already.refresh_from_db()
    assert str(already.community_id) == other_id


def test_the_source_mapping_is_never_anchored_to_its_own_community():
    """A MOB-04 whose payload happens to carry its own client_uuid must not be
    linked to the community it produced — a record is not its own anchor."""
    mapping = _mapping()
    mapping.payload = {**mapping.payload, "community": str(mapping.client_uuid)}
    mapping.save(update_fields=["payload"])

    _approve(mapping)

    mapping.refresh_from_db()
    assert mapping.community_id is None


def test_a_materialization_with_no_client_uuid_links_nothing():
    """Web CRUD and fixtures materialize from a stand-in with no client_uuid.
    Nothing was captured by a handset, so nothing can be waiting on it."""
    assert backfill_deferred_communities(uuid.uuid4(), None) == 0
    assert backfill_deferred_communities(uuid.uuid4(), "") == 0
