"""Geo cascade integrity + deactivate-not-delete when referenced (W-SYS-011)."""

import uuid

import pytest
from django.db.models import ProtectedError

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from refdata.models import State, Ward
from refdata.services import GeoService

from .factories import LGAFactory, StateFactory, WardFactory

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_REFERENCE_DATA)


def test_cascade_ward_requires_lga_requires_state():
    admin = _admin()
    state = StateFactory()
    lga = GeoService.create_lga(admin, state.id, {"name_en": "New LGA", "code": "NL1"})
    assert lga["success"] is True
    ward = GeoService.create_ward(admin, lga["data"]["id"], {"name_en": "New Ward", "code": "NW1"})
    assert ward["success"] is True
    # A ward under a non-existent LGA is rejected.
    orphan = GeoService.create_ward(admin, uuid.uuid4(), {"name_en": "Orphan"})
    assert orphan["error_code"] == "NOT_FOUND"


def test_referenced_state_deactivates_not_deletes():
    admin = _admin()
    lga = LGAFactory()  # builds state + lga
    state = lga.state
    assert GeoService.delete_node(admin, State, state.id)["error_code"] == "VALIDATION_ERROR"
    assert GeoService.set_active(admin, State, state.id, False)["success"] is True
    state.refresh_from_db()
    assert state.active is False


def test_unreferenced_ward_hard_deletes():
    admin = _admin()
    assert GeoService.delete_node(admin, Ward, WardFactory().id)["success"] is True


def test_protect_blocks_orphaning_at_db_level():
    lga = LGAFactory()
    with pytest.raises(ProtectedError):
        lga.state.delete()


def test_create_requires_permission():
    from identity.tests.factories import UserFactory

    state = StateFactory()
    assert GeoService.create_lga(UserFactory(), state.id, {"name_en": "X"})["error_code"] == "FORBIDDEN"
