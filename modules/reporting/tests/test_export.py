"""ToR PDF export renders a branded document (W-SYS-030, W-MOB01-030)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from organization.services import OrganizationService, ToRService
from reporting.services import ExportService

pytestmark = pytest.mark.django_db


def test_export_requires_auth():
    from django.contrib.auth.models import AnonymousUser

    assert ExportService.render_tor_pdf(AnonymousUser())["error_code"] == "UNAUTHORIZED"


def test_export_requires_organization():
    # Authenticated user but no organization set up yet.
    assert ExportService.render_tor_pdf(UserFactory())["error_code"] == "VALIDATION_ERROR"


def test_tor_pdf_renders():
    admin = user_with_permissions(Permission.MANAGE_ORGANIZATION, Permission.MANAGE_TOR)
    OrganizationService.update_profile(admin, {"org_name": "eHealth Africa"})
    ToRService.update(admin, {"reports_to": "Programme Manager", "job_summary": "Mobilize communities."})

    result = ExportService.render_tor_pdf(admin)
    assert result["success"] is True
    assert result["data"]["pdf"][:5] == b"%PDF-"
    assert result["data"]["filename"].endswith(".pdf")
