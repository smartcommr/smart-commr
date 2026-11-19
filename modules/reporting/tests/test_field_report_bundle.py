"""The zip of field reports (W-REP-010, FR-W-074): approved only, one .docx per
report plus a manifest, through the export-job machinery."""

import io
import zipfile

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from media_svc import services as media_services
from reporting.enums import ExportStatus
from reporting.services import ExportService, ReportService

from .field_helpers import field_report, payload, reviewer, setting, worker

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


@pytest.fixture
def bucket(monkeypatch):
    objects: dict = {}
    monkeypatch.setattr(media_services.MediaService, "put_bytes", staticmethod(lambda key, data, content_type: objects.__setitem__(key, data) or f"https://media.test/{key}"))
    monkeypatch.setattr(media_services.MediaService, "read_key_bytes", staticmethod(lambda key: objects.get(key)))
    monkeypatch.setattr(media_services.MediaService, "signed_url", staticmethod(lambda key: f"https://media.test/{key}"))
    return objects


def _two_approved_one_not(boss):
    project, community, _ = setting()
    user = worker()
    a = field_report(user, project, community, body={**payload("rep01_weekly"), "period": {"start": "2026-08-24", "end": "2026-08-30"}})
    b = field_report(user, project, community, tool_code="rep02_monthly")
    pending = field_report(user, project, community, body={**payload("rep01_weekly"), "period": {"start": "2026-09-07", "end": "2026-09-13"}})
    assert ReportService.approve(boss, a.id, template="weekly")["success"]
    assert ReportService.approve(boss, b.id, template="monthly")["success"]
    return project, [a, b], pending


def test_a_selection_bundles_the_approved_reports_and_counts_the_skipped(bucket):
    boss = reviewer()
    _project, approved, pending = _two_approved_one_not(boss)

    result = ExportService.start_export(boss, "field-reports", "zip", {"ids": [str(r.id) for r in [*approved, pending]]})
    assert result["success"], result
    assert result["http_status"] == 200  # two documents: inline
    job = result["data"]
    assert job["status"] == ExportStatus.DONE
    assert job["row_count"] == 2
    assert job["meta"] == {"included": 2, "skipped_unapproved": 1, "capped": False}

    download = ExportService.download_job(boss, job["id"])
    assert download["success"], download
    assert download["data"]["content_type"] == "application/zip"
    assert download["data"]["filename"].endswith(".zip")
    with zipfile.ZipFile(io.BytesIO(download["data"]["bytes"])) as archive:
        names = sorted(archive.namelist())
        assert "manifest.csv" in names
        docx = [n for n in names if n.endswith(".docx")]
        assert len(docx) == 2
        assert any(n.startswith("weekly_Unguwar-Rimi_2026-08-24_Amina-Yusuf") for n in docx)
        assert any(n.startswith("monthly_Unguwar-Rimi_2026-08-01_Amina-Yusuf") for n in docx)
        manifest = archive.read("manifest.csv").decode()
        assert manifest.splitlines()[0].startswith("id,template,project,community,lga,state,period_start,period_end,submitted_by,approved_at,facts_version,filename")
        assert len(manifest.splitlines()) == 3


def test_a_filter_bundles_everything_approved_that_matches(bucket):
    boss = reviewer()
    _project, approved, _pending = _two_approved_one_not(boss)

    result = ExportService.start_export(boss, "field-reports", "zip", {"template": "weekly", "year": "2026"})
    assert result["success"], result
    assert result["data"]["meta"] == {"included": 1, "skipped_unapproved": 1, "capped": False}


def test_a_selection_with_nothing_approved_is_refused_before_a_job_exists(bucket):
    from reporting.models import ExportJob

    boss = reviewer()
    project, community, _ = setting()
    pending = field_report(worker(), project, community)

    result = ExportService.start_export(boss, "field-reports", "zip", {"ids": [str(pending.id)]})
    assert result["success"] is False and result["error_code"] == "VALIDATION_ERROR"
    assert "approved" in result["message"]
    assert ExportJob.objects.count() == 0


def test_the_cap_refuses_an_oversized_bundle(bucket, settings):
    settings.FIELD_REPORT_ZIP_MAX = 1
    boss = reviewer()
    _two_approved_one_not(boss)
    result = ExportService.start_export(boss, "field-reports", "zip", {})
    assert result["success"] is False
    assert "capped" in result["message"]


def test_the_bundle_is_zip_only_and_permission_gated(bucket):
    boss = reviewer()
    _two_approved_one_not(boss)
    assert ExportService.start_export(boss, "field-reports", "csv", {})["error_code"] == "VALIDATION_ERROR"
    approver = user_with_permissions(Permission.APPROVE_REPORTS)
    assert ExportService.start_export(approver, "field-reports", "zip", {})["error_code"] == "FORBIDDEN"
    # Ordinary tabular resources still refuse a zip.
    assert ExportService.start_export(boss, "reports", "zip", {})["error_code"] == "VALIDATION_ERROR"


def test_a_large_bundle_goes_async_and_a_worker_finishes_it(bucket, settings, monkeypatch):
    from reporting import tasks

    settings.EXPORT_ASYNC_BUNDLE_THRESHOLD = 1
    queued = []
    monkeypatch.setattr(tasks.run_export_job, "delay", lambda job_id: queued.append(job_id))
    boss = reviewer()
    _two_approved_one_not(boss)

    result = ExportService.start_export(boss, "field-reports", "zip", {})
    assert result["success"] and result["http_status"] == 202
    assert result["data"]["status"] == ExportStatus.PENDING
    assert ExportService.download_job(boss, result["data"]["id"])["error_code"] == "NOT_READY"

    ExportService.run_job_by_id(queued[0])
    job = ExportService.get_job(boss, result["data"]["id"])["data"]
    assert job["status"] == ExportStatus.DONE and job["row_count"] == 2
    assert job["meta"]["skipped_unapproved"] == 1
