"""Streaming a finished tabular export through the API (W-SYS-031).

`test_tabular_export.py` covers rendering, but it needs a real MinIO and is skipped
in CI. The download path is the half that broke in user testing — "Export as CSV
does nothing" — so it is tested here against a stubbed storage seam and runs in the
ordinary suite.

The reason the bytes come through the API at all: the job also carries a presigned
MinIO URL, and fetching that is cross-origin, so it needs the media host reachable,
its CORS headers present and the page's `connect-src` naming it. When any of those
is wrong the browser's fetch rejects and there is nothing to show the user. Streamed
same-origin, none of it applies.
"""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from media_svc import services as media_services
from projects.tests.factories import ProjectFactory, make_community
from reporting.enums import ExportStatus
from reporting.models import ExportJob
from reporting.services import ExportService

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    """An in-memory bucket: `put_bytes`/`read_key_bytes` round-trip through a dict."""
    objects: dict[str, bytes] = {}
    monkeypatch.setattr(media_services.MediaService, "put_bytes", staticmethod(lambda key, data, content_type: objects.__setitem__(key, data) or f"https://media.test/{key}"))
    monkeypatch.setattr(media_services.MediaService, "read_key_bytes", staticmethod(lambda key: objects.get(key)))
    monkeypatch.setattr(media_services.MediaService, "signed_url", staticmethod(lambda key: f"https://media.test/{key}"))
    return objects


def _export(user, resource="communities", fmt="csv", filters=None):
    return ExportService.start_export(user, resource, fmt, filters or {})


def test_a_finished_csv_export_streams_its_bytes():
    user = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    make_community(project=project, settlement_name="Alpha")
    started = _export(user, filters={"project": str(project.id)})

    res = ExportService.download_job(user, started["data"]["id"])

    assert res["success"] is True
    assert res["data"]["content_type"] == "text/csv"
    assert res["data"]["filename"].startswith("communities-")
    assert res["data"]["filename"].endswith(".csv")
    # The real rows, not an error page — the old client saved a 403 body as the .csv.
    assert b"Alpha" in res["data"]["bytes"]


def test_an_xlsx_export_streams_with_the_spreadsheet_content_type():
    user = UserFactory(is_superuser=True, is_staff=True)
    project = ProjectFactory()
    make_community(project=project, settlement_name="Alpha")
    started = _export(user, fmt="xlsx", filters={"project": str(project.id)})

    res = ExportService.download_job(user, started["data"]["id"])

    assert res["data"]["content_type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert res["data"]["bytes"][:2] == b"PK"  # a zip container, i.e. a real workbook


def test_a_job_still_rendering_is_not_ready_rather_than_failed():
    """The distinction matters: told "failed", a user starts the whole export again."""
    user = UserFactory(is_superuser=True, is_staff=True)
    job = ExportJob.objects.create(resource="communities", export_format="csv", status=ExportStatus.PENDING, created_by=user)

    res = ExportService.download_job(user, job.id)

    assert res["error_code"] == "NOT_READY"
    assert "still being prepared" in res["message"]


def test_a_failed_job_reports_its_own_error():
    user = UserFactory(is_superuser=True, is_staff=True)
    job = ExportJob.objects.create(resource="communities", export_format="csv", status=ExportStatus.FAILED, error="rows blew up", created_by=user)

    res = ExportService.download_job(user, job.id)

    assert res["success"] is False
    assert res["message"] == "rows blew up"


def test_a_vanished_object_asks_for_a_re_run_rather_than_serving_nothing():
    user = UserFactory(is_superuser=True, is_staff=True)
    job = ExportJob.objects.create(resource="communities", export_format="csv", status=ExportStatus.DONE, download_key="exports/gone.csv", created_by=user)

    res = ExportService.download_job(user, job.id)

    assert res["error_code"] == "NOT_FOUND"


def test_missing_job_is_not_found():
    import uuid

    assert ExportService.download_job(UserFactory(is_superuser=True), uuid.uuid4())["error_code"] == "NOT_FOUND"


def test_anonymous_download_is_unauthorized():
    job = ExportJob.objects.create(resource="communities", export_format="csv", status=ExportStatus.DONE, download_key="k")
    assert ExportService.download_job(None, job.id)["error_code"] == "UNAUTHORIZED"


def test_the_resource_permission_is_re_checked_on_download():
    """`get_job` gates on authentication alone, so without this check any signed-in
    user could read any permission-gated export's contents by job id (W-SYS-002)."""
    owner = user_with_permissions(Permission.MANAGE_REPORTS)
    started = _export(owner, resource="reports")
    assert started["success"] is True

    outsider = UserFactory()  # authenticated, but holds no reporting permission

    assert ExportService.download_job(outsider, started["data"]["id"])["error_code"] == "FORBIDDEN"
    assert ExportService.download_job(owner, started["data"]["id"])["success"] is True
