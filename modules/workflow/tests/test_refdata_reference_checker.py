"""A submission's reference field pins the registry / geo row it names (W-SYS-011; phase 54)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from refdata.services import RegistryService, reference_count
from refdata.tests.factories import HealthFacilityFactory
from workflow.tests.factories import SubmissionFactory

pytestmark = pytest.mark.django_db


def test_a_submission_naming_a_facility_blocks_its_delete():
    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA)
    facility = HealthFacilityFactory()
    SubmissionFactory(payload={"referral_facility": str(facility.id)})

    # Too slow for every listed row, so the list count leaves it out ...
    assert reference_count(facility) == 0
    # ... but the delete asks, and is refused.
    assert reference_count(facility, deep=True) == 1
    assert RegistryService.delete_entry(admin, "health-facilities", facility.id)["error_code"] == "VALIDATION_ERROR"


def test_an_unreferenced_facility_still_deletes():
    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA)
    SubmissionFactory(payload={"referral_facility": "someone-else"})
    assert RegistryService.delete_entry(admin, "health-facilities", HealthFacilityFactory().id)["success"] is True
