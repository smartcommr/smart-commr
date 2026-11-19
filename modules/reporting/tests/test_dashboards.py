"""Reporting DashboardService — the access gate (VIEW_DASHBOARDS), the manager-only
operational toggle (W-DASH-040), donor safety (W-SYS-004), community-mapped
composition, and provenance drill-down routing (W-NFR-006)."""

import uuid

import pytest
from django.urls import reverse

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.services import DashboardService

pytestmark = pytest.mark.django_db

# Person-level keys that must never appear in a donor-visible dashboard payload.
_PII_KEYS = {"phone", "email", "actor_email", "first_name", "last_name", "full_name"}


def _assert_pii_free(node):
    if isinstance(node, dict):
        for key, value in node.items():
            assert key not in _PII_KEYS, f"PII key '{key}' leaked into dashboard payload"
            _assert_pii_free(value)
    elif isinstance(node, list):
        for item in node:
            _assert_pii_free(item)


def test_view_dashboards_permission_required():
    project = ProjectFactory()
    field_worker = UserFactory()  # no roles → no permissions
    denied = DashboardService.mobilization(field_worker, project.id)
    assert denied["success"] is False
    assert denied["error_code"] == "FORBIDDEN"

    donor = user_with_permissions(Permission.VIEW_DASHBOARDS)
    allowed = DashboardService.mobilization(donor, project.id)
    assert allowed["success"] is True
    assert allowed["data"]["meta"]["approved_only"] is True
    assert allowed["data"]["meta"]["operational"] is False


def test_operational_toggle_is_manager_gated():
    project = ProjectFactory()
    donor = user_with_permissions(Permission.VIEW_DASHBOARDS)
    denied = DashboardService.mobilization(donor, project.id, include_unreviewed=True)
    assert denied["success"] is False
    assert denied["error_code"] == "FORBIDDEN"

    manager = user_with_permissions(Permission.VIEW_DASHBOARDS, Permission.REVIEW_SUBMISSIONS)
    allowed = DashboardService.mobilization(manager, project.id, include_unreviewed=True)
    assert allowed["success"] is True
    assert allowed["data"]["meta"]["approved_only"] is False
    assert allowed["data"]["meta"]["operational"] is True


def test_dashboard_payload_is_pii_free():
    project = ProjectFactory()
    make_community(project=project)
    donor = user_with_permissions(Permission.VIEW_DASHBOARDS)
    result = DashboardService.mobilization(donor, project.id)
    _assert_pii_free(result["data"])


def test_mapped_count_and_provenance_ids_match():
    admin = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    c1 = make_community(project=project)
    c2 = make_community(project=project, ward=WardFactory(), settlement_name="Second")

    data = DashboardService.mobilization(admin, project.id)["data"]
    assert data["communities"]["mapped"] == 2
    assert len(data["geo_points"]) == 2

    prov = DashboardService.provenance(admin, project.id, "communities.mapped")
    assert prov["success"] is True
    assert prov["data"]["entity_type"] == "projects.Community"
    assert set(prov["data"]["record_ids"]) == {str(c1.id), str(c2.id)}


def test_provenance_requires_view_dashboards():
    project = ProjectFactory()
    field_worker = UserFactory()
    result = DashboardService.provenance(field_worker, project.id, "communities.mapped")
    assert result["success"] is False
    assert result["error_code"] == "FORBIDDEN"


def test_provenance_operational_bucket_manager_gated():
    project = ProjectFactory()
    donor = user_with_permissions(Permission.VIEW_DASHBOARDS)
    denied = DashboardService.provenance(donor, project.id, "dip.submitted")
    assert denied["success"] is False
    assert denied["error_code"] == "FORBIDDEN"


def test_unknown_project_is_not_found():
    donor = user_with_permissions(Permission.VIEW_DASHBOARDS)
    result = DashboardService.mobilization(donor, uuid.uuid4())
    assert result["success"] is False
    assert result["error_code"] == "NOT_FOUND"


def test_dashboard_routes_resolve():
    pid = uuid.uuid4()
    assert reverse("dashboard-mobilization", args=[pid]).endswith(f"/dashboards/mobilization/{pid}")
    assert reverse("dashboard-provenance", args=[pid]).endswith("/provenance")
    assert reverse("dashboard-campaign", args=[pid]).endswith(f"/dashboards/campaign/{pid}")


# --- Campaign execution (W-REP-007) ---------------------------------------- #
def test_campaign_dashboard_is_gated_and_scoped_to_a_real_project():
    donor = user_with_permissions(Permission.VIEW_DASHBOARDS)
    project = ProjectFactory()

    assert DashboardService.campaign(UserFactory(), project.id)["error_code"] == "FORBIDDEN"
    assert DashboardService.campaign(donor, uuid.uuid4())["error_code"] == "NOT_FOUND"

    result = DashboardService.campaign(donor, project.id)
    assert result["success"]
    data = result["data"]
    assert data["project"] == str(project.id)
    assert data["tally_count"] == 0
    assert data["meta"]["approved_only"] is True
    _assert_pii_free(data)


def test_timeseries_aligns_series_onto_one_period_axis():
    admin = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    make_community(project=project)

    result = DashboardService.timeseries(admin, project.id, interval="month")
    assert result["success"] is True
    data = result["data"]
    assert data["interval"] == "month"
    assert "communities" in data["series"]
    assert "stakeholders" in data["series"]
    # Each aligned point carries every series key (missing → 0).
    for point in data["points"]:
        assert "period" in point
        for name in data["series"]:
            assert name in point


def test_timeseries_requires_view_dashboards():
    project = ProjectFactory()
    field_worker = UserFactory()
    result = DashboardService.timeseries(field_worker, project.id)
    assert result["success"] is False
    assert result["error_code"] == "FORBIDDEN"


def test_dashboard_reports_active_date_window_in_meta():
    from datetime import date

    admin = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    result = DashboardService.mobilization(admin, project.id, date_from=date(2026, 1, 1), date_to=date(2026, 6, 30))
    assert result["data"]["meta"]["date_from"] == "2026-01-01"
    assert result["data"]["meta"]["date_to"] == "2026-06-30"


def test_donor_denied_on_gated_non_dashboard_services():
    """A donor holds view_dashboards only, so gated non-dashboard services 403 (W-SYS-004)."""
    from identity.services import search_audit
    from projects.services import CommunityService

    project = ProjectFactory()
    donor = user_with_permissions(Permission.VIEW_DASHBOARDS)

    audit = search_audit(donor, {})  # needs VIEW_AUDIT
    assert audit["success"] is False and audit["error_code"] == "FORBIDDEN"

    created = CommunityService.create_community(donor, project.id, {})  # needs EDIT_COMMUNITY_MAPPING
    assert created["success"] is False and created["error_code"] == "FORBIDDEN"
