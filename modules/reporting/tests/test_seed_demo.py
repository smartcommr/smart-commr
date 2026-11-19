"""seed_demo management command — builds an approved demo project and is idempotent.

Lives in `reporting` (the top layer) so it can read the composed DashboardService
without crossing module boundaries; project/community facts come from projects
services, never model imports."""

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command

from projects.services import CommunityService, ProjectService
from refdata.tests.factories import WardFactory
from reporting.services import DashboardService

pytestmark = pytest.mark.django_db


def test_seed_demo_builds_approved_project_and_is_idempotent():
    WardFactory()  # ensure geo exists so the command skips the heavy seed_geo fixture

    call_command("seed_demo")
    call_command("seed_demo")  # second run must not duplicate

    admin = get_user_model().objects.get(email="demo@commr.local")
    assert admin.is_superuser and admin.check_password("DashboardDemo!2026")

    demo = [p for p in ProjectService.list_projects(admin)["data"] if p["name"] == "Dashboard Demo"]
    assert len(demo) == 1
    project_id = demo[0]["id"]
    assert len(CommunityService.list_communities(admin, project_id=project_id)["data"]) == 6

    data = DashboardService.mobilization(admin, project_id)["data"]
    assert data["communities"]["mapped"] == 6
    assert data["communities"]["assessed"] == 4
    assert sum(p["final"] for p in data["plans_by_status"].values()) == 7
    assert data["dip_by_status"]["approved"] == 5
    assert sum(data["stakeholders_by_quadrant"].values()) > 0

    ts = DashboardService.timeseries(admin, project_id, interval="month")["data"]
    assert len(ts["points"]) >= 1
