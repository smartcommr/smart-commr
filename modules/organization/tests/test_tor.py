"""ToR versioning (edit creates version, one active) + permission gate (W-MOB01)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from organization.models import ToRDocument
from organization.services import OrganizationService, ToRService

pytestmark = pytest.mark.django_db


def _org_admin():
    return user_with_permissions(Permission.MANAGE_ORGANIZATION, Permission.MANAGE_TOR)


def _seed_org(admin):
    OrganizationService.update_profile(admin, {"org_name": "eHA"})


def test_shell_is_seeded_with_six_responsibilities():
    admin = _org_admin()
    data = ToRService.get_active(admin)["data"]
    assert data["version"] == 0
    assert len(data["key_responsibilities"]) == 6


def test_edit_creates_version_and_keeps_one_active():
    admin = _org_admin()
    _seed_org(admin)

    v1 = ToRService.update(admin, {"reports_to": "PM"})
    assert v1["data"]["version"] == 1

    v2 = ToRService.update(admin, {"position_title": "Senior Community Mobilizer"})
    assert v2["data"]["version"] == 2

    assert ToRDocument.objects.count() == 2
    assert ToRDocument.objects.filter(is_active=True).count() == 1
    assert ToRService.get_active(admin)["data"]["version"] == 2
    assert len(ToRService.list_versions(admin)["data"]) == 2


def test_edit_requires_manage_tor():
    org_only = user_with_permissions(Permission.MANAGE_ORGANIZATION)
    _seed_org(org_only)
    assert ToRService.update(org_only, {"reports_to": "PM"})["error_code"] == "FORBIDDEN"


def test_edit_requires_org_first():
    admin = user_with_permissions(Permission.MANAGE_TOR)
    assert ToRService.update(admin, {"reports_to": "PM"})["error_code"] == "VALIDATION_ERROR"
