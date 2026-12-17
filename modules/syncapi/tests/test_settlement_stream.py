"""
Settlements at national scale (contract §7.19, M-SYS-011).

Phase 61 loaded the eHA master list of settlements — ~300k rows — into the geo
seed, and the reference stream sent every one in the caller's access scope inside
a single snapshot. A worker with no geo assignment is instance-wide by design, so
a handset's first sync asked for 78 MB that took the server 264 s to build (each
row also paid several COUNT queries for an admin-only `referenced_count`). No
gateway lets that finish: the sync gate on a field phone simply failed.

What is pinned here:

* settlements are bounded by the states the caller's projects cover;
* a handset that asks `?settlements=paged` gets them from their own keyset-paged
  stream, which quiesces, carries retirements and deletions, and restarts with
  `reset` when the caller's scope changes;
* nothing on either stream pays for `referenced_count`.
"""

import pytest

from identity.tests.factories import UserFactory, assign_to_project
from projects.tests.factories import ProjectFactory, cover_states
from refdata.tests.factories import LGAFactory, SettlementFactory, StateFactory, WardFactory
from syncapi.services import SyncapiService

pytestmark = pytest.mark.django_db


def _worker_in(*states):
    """A field worker on a project covering `states`, with no geo assignment —
    instance-wide by access scope, which is the case that broke."""
    user = UserFactory()
    project = ProjectFactory()
    cover_states(project, *states)
    assign_to_project(user, project.id)
    return user, project


def _settlement_in(state, code):
    ward = WardFactory(lga=LGAFactory(state=state))
    return SettlementFactory(ward=ward, code=code)


def _drain(user, cursor=None, limit=None):
    pages = []
    for _ in range(50):
        data = SyncapiService.pull_settlements(user, cursor, limit)["data"]
        pages.append(data)
        cursor = data["next_cursor"]
        if data["complete"]:
            break
    return pages, cursor


def _codes(pages):
    return [i["code"] for p in pages for i in p["items"]]


# ---------------------------------------------------------- reference stream --


def test_inline_settlements_are_bounded_by_the_projects_states():
    kano, kaduna = StateFactory(), StateFactory()
    _settlement_in(kano, "IN-KANO")
    _settlement_in(kaduna, "IN-KADUNA")
    user, _ = _worker_in(kano)

    items = SyncapiService.pull_reference(user, None)["data"]["items"]

    assert [i["code"] for i in items if i["kind"] == "settlement"] == ["IN-KANO"]


def test_a_handset_that_pages_settlements_gets_none_inline():
    kano = StateFactory()
    _settlement_in(kano, "S-1")
    user, _ = _worker_in(kano)

    items = SyncapiService.pull_reference(user, None, settlements_paged=True)["data"]["items"]

    assert not [i for i in items if i["kind"] == "settlement"]
    assert [i for i in items if i["kind"] == "ward"], "the rest of the geo snapshot still rides here"


def test_a_settlement_edit_does_not_move_a_paging_handsets_reference_cursor():
    kano = StateFactory()
    s = _settlement_in(kano, "S-1")
    user, _ = _worker_in(kano)
    cursor = SyncapiService.pull_reference(user, None, settlements_paged=True)["data"]["next_cursor"]

    s.name_en = "Renamed"
    s.save()

    again = SyncapiService.pull_reference(user, cursor, settlements_paged=True)["data"]
    assert again["items"] == [] and again["tombstones"] == []


def test_reference_rows_carry_no_referenced_count():
    """It costs queries per row and no handset reads it — at 300k rows it was most
    of the 264 seconds."""
    kano = StateFactory()
    _settlement_in(kano, "S-1")
    user, _ = _worker_in(kano)

    items = SyncapiService.pull_reference(user, None)["data"]["items"]

    geo = [i for i in items if i["kind"] in {"state", "lga", "ward", "settlement"}]
    assert geo and not [i for i in geo if "referenced_count" in i]
    settlement = next(i for i in geo if i["kind"] == "settlement")
    assert set(settlement) == {"kind", "id", "code", "name_en", "name_ha", "active", "sort_order", "is_system", "ward"}
    assert settlement["ward"] == str(settlement["ward"])  # an id string, as the serializer sent


# -------------------------------------------------------- settlements stream --


def test_the_stream_is_bounded_by_the_projects_states():
    kano, kaduna = StateFactory(), StateFactory()
    _settlement_in(kano, "IN")
    _settlement_in(kaduna, "OUT")
    user, _ = _worker_in(kano)

    pages, _ = _drain(user)

    assert _codes(pages) == ["IN"]
    assert pages[0]["reset"] is True, "a first page tells the device to replace, not merge"


def test_pages_drain_without_gaps_or_repeats_then_go_quiet():
    kano = StateFactory()
    for n in range(5):
        _settlement_in(kano, f"S-{n}")
    user, _ = _worker_in(kano)

    pages, cursor = _drain(user, limit=2)

    assert [len(p["items"]) for p in pages] == [2, 2, 1]
    assert [p["complete"] for p in pages] == [False, False, True]
    assert sorted(_codes(pages)) == [f"S-{n}" for n in range(5)]
    assert [p["reset"] for p in pages] == [True, False, False]

    quiet = SyncapiService.pull_settlements(user, cursor)["data"]
    assert quiet["items"] == [] and quiet["tombstones"] == [] and quiet["complete"] is True


def test_an_edit_arrives_once_as_a_delta():
    kano = StateFactory()
    s = _settlement_in(kano, "S-1")
    _settlement_in(kano, "S-2")
    user, _ = _worker_in(kano)
    _, cursor = _drain(user)

    s.name_en = "Renamed"
    s.save()

    data = SyncapiService.pull_settlements(user, cursor)["data"]
    assert [(i["code"], i["name_en"]) for i in data["items"]] == [("S-1", "Renamed")]
    assert data["reset"] is False


def test_a_retirement_arrives_as_a_tombstone():
    kano = StateFactory()
    s = _settlement_in(kano, "S-1")
    user, _ = _worker_in(kano)
    _, cursor = _drain(user)

    s.active = False
    s.save()

    data = SyncapiService.pull_settlements(user, cursor)["data"]
    assert data["items"] == []
    assert data["tombstones"] == [{"kind": "settlement", "id": str(s.id)}]


def test_a_hard_deletion_arrives_once():
    kano = StateFactory()
    s = _settlement_in(kano, "S-1")
    user, _ = _worker_in(kano)
    _, cursor = _drain(user)

    from identity.enums import Permission
    from identity.tests.factories import user_with_permissions
    from refdata.services import GeoService

    gone = s.id
    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA)
    assert GeoService.delete_node(admin, type(s), gone)["success"]

    first = SyncapiService.pull_settlements(user, cursor)["data"]
    assert {"kind": "settlement", "id": str(gone)} in first["tombstones"]
    second = SyncapiService.pull_settlements(user, first["next_cursor"])["data"]
    assert second["tombstones"] == []


def test_a_changed_scope_restarts_the_stream_with_reset():
    """A keyset cursor cannot see rows that entered scope with an old `updated_at`
    — re-assigning a worker to a new state would otherwise never deliver it."""
    kano, kaduna = StateFactory(), StateFactory()
    _settlement_in(kano, "KANO-1")
    _settlement_in(kaduna, "KADUNA-1")
    user, project = _worker_in(kano)
    _, cursor = _drain(user)

    cover_states(project, kaduna)

    pages, _ = _drain(user, cursor)
    assert pages[0]["reset"] is True
    assert sorted(_codes(pages)) == ["KADUNA-1", "KANO-1"]


def test_a_malformed_cursor_starts_over_instead_of_failing():
    kano = StateFactory()
    _settlement_in(kano, "S-1")
    user, _ = _worker_in(kano)

    data = SyncapiService.pull_settlements(user, "not-a-cursor")["data"]

    assert data["reset"] is True and _codes([data]) == ["S-1"]


def test_a_user_with_no_project_falls_back_to_access_scope():
    kano = StateFactory()
    _settlement_in(kano, "S-1")

    pages, _ = _drain(UserFactory())

    assert _codes(pages) == ["S-1"]


def test_the_page_size_is_capped():
    from refdata.services import SETTLEMENT_PAGE_MAX

    kano = StateFactory()
    _settlement_in(kano, "S-1")
    user, _ = _worker_in(kano)

    # An absurd limit is clamped, not obeyed; a junk one falls back to the default.
    assert SyncapiService.pull_settlements(user, None, str(SETTLEMENT_PAGE_MAX * 10))["success"]
    assert SyncapiService.pull_settlements(user, None, "lots")["success"]


def test_the_stream_is_declared_in_its_typed_slice():
    from syncapi.serializers import SyncSettlementStreamSerializer

    user, _ = _worker_in(StateFactory())
    returned = set(SyncapiService.pull_settlements(user, None)["data"])
    assert returned == set(SyncSettlementStreamSerializer().fields)


def test_the_stream_refuses_the_anonymous():
    from django.contrib.auth.models import AnonymousUser

    assert SyncapiService.pull_settlements(AnonymousUser(), None)["error_code"] == "UNAUTHORIZED"


def test_the_endpoint_is_routed(client):
    from django.urls import reverse

    assert reverse("sync-settlements").endswith("/sync/settlements")
