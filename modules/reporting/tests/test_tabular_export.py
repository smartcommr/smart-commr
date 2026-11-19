"""Tabular CSV/XLSX export honouring filters + async threshold (W-SYS-031)."""

import pytest
from django.test import override_settings

from common.testing import requires_minio
from identity.tests.factories import UserFactory
from projects.tests.factories import ProjectFactory, make_community
from reporting.services import ExportService

pytestmark = [pytest.mark.django_db, requires_minio]


def test_csv_export_renders_inline():
    user = UserFactory(is_superuser=True, is_staff=True)  # superuser sees all (scope bypass)
    project = ProjectFactory()
    make_community(project=project, settlement_name="Alpha")
    make_community(project=project, settlement_name="Bravo")

    res = ExportService.start_export(user, "communities", "csv", {"project": str(project.id)})
    assert res["success"] is True
    assert res["data"]["status"] == "done"
    assert res["data"]["row_count"] == 2
    assert res["data"]["download_url"]


def test_xlsx_export_renders_inline():
    user = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    make_community(project=project, settlement_name="Alpha")
    res = ExportService.start_export(user, "communities", "xlsx", {"project": str(project.id)})
    assert res["success"] is True
    assert res["data"]["status"] == "done"


def test_unknown_resource_is_not_found():
    assert ExportService.start_export(UserFactory(is_superuser=True), "widgets", "csv", {})["error_code"] == "NOT_FOUND"


@override_settings(EXPORT_ASYNC_ROW_THRESHOLD=1)
def test_async_path_kicks_in_over_threshold():
    user = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    make_community(project=project, settlement_name="Alpha")
    make_community(project=project, settlement_name="Bravo")

    started = ExportService.start_export(user, "communities", "csv", {"project": str(project.id)})
    # 2 rows > threshold(1) → deferred (no broker in tests, so it stays pending).
    assert started["data"]["status"] == "pending"

    # Running the job (what the Celery worker would do) completes it.
    ExportService.run_job_by_id(started["data"]["id"])
    done = ExportService.get_job(user, started["data"]["id"])
    assert done["data"]["status"] == "done"
    assert done["data"]["download_url"]
