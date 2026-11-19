"""Onboarding gate flag + profile permission + logo size cap (W-SYS-003, MOB-03)."""

import pytest
from django.conf import settings

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from media_svc.tests.factories import MediaObjectFactory
from organization.services import OrganizationService

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_ORGANIZATION)


def test_onboarding_required_until_org_name_saved():
    admin = _admin()
    assert OrganizationService.onboarding_status(admin)["data"]["onboarding_required"] is True
    OrganizationService.update_profile(admin, {"org_name": "eHealth Africa"})
    assert OrganizationService.onboarding_status(admin)["data"]["onboarding_required"] is False


def test_update_profile_requires_permission():
    res = OrganizationService.update_profile(UserFactory(), {"org_name": "X"})
    assert res["error_code"] == "FORBIDDEN"


def test_blank_org_name_rejected():
    admin = _admin()
    assert OrganizationService.update_profile(admin, {"org_name": "   "})["error_code"] == "VALIDATION_ERROR"


def test_logo_over_2mb_rejected():
    admin = _admin()
    OrganizationService.update_profile(admin, {"org_name": "eHA"})
    big = MediaObjectFactory(kind="image", size=settings.MEDIA_LOGO_MAX_BYTES + 1)
    res = OrganizationService.update_profile(admin, {"logo_media_id": str(big.id)})
    assert res["error_code"] == "VALIDATION_ERROR"


def test_logo_within_cap_accepted_and_marks_supplied():
    admin = _admin()
    OrganizationService.update_profile(admin, {"org_name": "eHA"})
    ok = MediaObjectFactory(kind="image", size=1024)
    res = OrganizationService.update_profile(admin, {"logo_media_id": str(ok.id)})
    assert res["success"] is True
    logo = next(e for e in res["data"]["compliance"]["elements"] if e["key"] == "org_logo")
    assert logo["supplied"] is True


def test_singleton_enforced():
    admin = _admin()
    OrganizationService.update_profile(admin, {"org_name": "First"})
    OrganizationService.update_profile(admin, {"org_name": "Renamed"})
    from organization.models import Organization

    assert Organization.objects.count() == 1
