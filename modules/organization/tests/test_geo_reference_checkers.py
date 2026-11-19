"""A ToR's location pins its state and LGA against a refdata delete (W-SYS-011; phase 54)."""

import pytest

from identity.tests.factories import UserFactory
from organization.services import ToRService
from organization.tests.factories import OrganizationFactory
from refdata.services import reference_count
from refdata.tests.factories import LGAFactory

pytestmark = pytest.mark.django_db


def test_a_tor_location_pins_state_and_lga():
    OrganizationFactory(org_name="Acme Health")
    lga = LGAFactory()
    res = ToRService.update(UserFactory(is_superuser=True), {"location_state": lga.state_id, "location_lga": lga.id})
    assert res["success"] is True, res
    assert reference_count(lga) == 1
    assert reference_count(lga.state) == 2  # its LGA + the ToR
