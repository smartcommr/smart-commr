"""Screenings and DIP headers pin geo rows against a refdata delete (W-SYS-011; phase 54)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from mobilization.services import DIPService
from mobilization.tests.factories import MobilizerScreeningFactory
from projects.tests.factories import ProjectFactory
from refdata.services import GeoService, reference_count
from refdata.tests.factories import SettlementFactory, WardFactory

pytestmark = pytest.mark.django_db


def test_a_screening_pins_its_settlement():
    settlement = SettlementFactory()
    MobilizerScreeningFactory(settlement=settlement)
    assert reference_count(settlement) == 1


def test_a_dip_pins_its_ward():
    ward = WardFactory()
    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA)
    project = ProjectFactory()
    res = DIPService.create_dip(UserFactory(is_superuser=True), {"project": project.id, "round_type": "ipd", "year": 2026, "state": ward.lga.state_id, "lga": ward.lga_id, "ward": ward.id})
    assert res["success"] is True, res
    assert reference_count(ward) == 1
    assert GeoService.delete_node(admin, type(ward), ward.id)["error_code"] == "VALIDATION_ERROR"
