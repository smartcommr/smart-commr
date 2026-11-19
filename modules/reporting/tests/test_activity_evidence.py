"""
A planned activity's gallery and MOVs, opened from a plan or tracker row (phase 50).

  1. **Either row id opens the same activity** — the tracker's, or the plan's via the
     tracker row's `source_link.plan_row_id`.
  2. **The gallery collects every picture of the activity**, across reports.
  3. **MOVs list the photographed attendance sheets with their pages and whether the AI
     has read them**, plus sessions typed in with no photograph.
  4. **Payment sheets carry bank details**: they appear only for finance/report holders.
  5. **Community scope is enforced at the service** (W-SYS-002).
"""

import uuid

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from media_svc.tests.factories import MediaObjectFactory
from monitoring.enums import ActivitySource, ExtractState
from monitoring.services import AttendanceExtractService, AttendanceService
from reporting.services import ActivityEvidenceService, ActivityPhotoService, PaymentExtractService
from reporting.tests.field_helpers import setting

pytestmark = pytest.mark.django_db

PLANNED = ActivitySource.ACTION_PLAN.value


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    monkeypatch.setattr(
        "media_svc.services.MediaService.resolve_display_urls",
        staticmethod(lambda ids: {str(i): {"url": f"https://media.test/{i}", "thumbnail_url": f"https://media.test/{i}?t"} for i in ids}),
    )


def _manager():
    return user_with_permissions(Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_REPORTS, Permission.MANAGE_PAYMENTS)


def _field_officer():
    return user_with_permissions(Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def _photos(user, project, community, row_id, count=2):
    media = [str(MediaObjectFactory(created_by=user).id) for _ in range(count)]
    result = ActivityPhotoService.attach(
        user,
        {"media_ids": media, "community": str(community.id), "project": str(project.id), "activity_source": PLANNED, "activity_row_id": row_id, "report_client_uuid": uuid.uuid4()},
    )
    assert result["success"], result
    return media


def _attendance_sheet(user, project, community, row_id, pages=2):
    result = AttendanceExtractService.park(
        user,
        {
            "source_images": [str(MediaObjectFactory(created_by=user).id) for _ in range(pages)],
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Household sensitisation drive",
            "activity_start": "2026-09-10",
            "activity_source": PLANNED,
            "activity_row_id": row_id,
        },
    )
    assert result["success"], result
    return result["data"]


def test_the_gallery_shows_every_picture_of_the_activity():
    user = _manager()
    project, community, row = setting(with_plan=True)
    first = _photos(user, project, community, row["row_id"])
    second = _photos(user, project, community, row["row_id"], count=1)

    result = ActivityEvidenceService.gallery(user, community.id, PLANNED, row["row_id"])

    assert result["success"], result
    assert {p["media_id"] for p in result["data"]["photos"]} == set(first + second)
    assert all(p["url"].startswith("https://media.test/") for p in result["data"]["photos"])


def test_a_plan_row_id_opens_the_tracker_rows_gallery(monkeypatch):
    """The plan row resolves through monitoring (`tracker_row_ids_for`, tested there);
    what is pinned here is that the gallery collects by what it resolves to."""
    user = _manager()
    project, community, row = setting(with_plan=True)
    plan_row_id = str(uuid.uuid4())
    from monitoring.services import MonitoringFactsService

    real = MonitoringFactsService.tracker_row_ids_for
    monkeypatch.setattr(
        MonitoringFactsService,
        "tracker_row_ids_for",
        staticmethod(lambda requester, community_id, source, rid: [row["row_id"]] if str(rid) == plan_row_id else real(requester, community_id, source, rid)),
    )
    media = _photos(user, project, community, row["row_id"])

    result = ActivityEvidenceService.gallery(user, community.id, PLANNED, plan_row_id)

    assert result["data"]["tracker_row_ids"] == [row["row_id"]]
    assert {p["media_id"] for p in result["data"]["photos"]} == set(media)


def test_an_unplanned_activity_has_no_gallery():
    user = _manager()
    _, community, _ = setting()
    result = ActivityEvidenceService.gallery(user, community.id, ActivitySource.UNPLANNED.value, uuid.uuid4())
    assert result["error_code"] == "VALIDATION_ERROR"


def test_an_out_of_scope_community_is_forbidden(monkeypatch):
    user = _manager()
    _, community, row = setting(with_plan=True)
    monkeypatch.setattr("projects.services.CommunityService.in_scope", staticmethod(lambda requester, community_id: False))
    assert ActivityEvidenceService.gallery(user, community.id, PLANNED, row["row_id"])["error_code"] == "FORBIDDEN"
    assert ActivityEvidenceService.movs(user, community.id, PLANNED, row["row_id"])["error_code"] == "FORBIDDEN"


def test_movs_list_photographed_sheets_with_pages_and_processing_state():
    user = _manager()
    project, community, row = setting(with_plan=True)
    sheet = _attendance_sheet(user, project, community, row["row_id"], pages=3)

    result = ActivityEvidenceService.movs(user, community.id, PLANNED, row["row_id"])

    assert result["success"], result
    [item] = result["data"]["attendance"]
    assert item["extract_id"] == sheet["id"]
    assert item["state"] == ExtractState.UPLOADED
    assert item["processed"] is False
    assert [p["page_number"] for p in item["pages"]] == [1, 2, 3]
    assert all(p["thumbnail_url"] for p in item["pages"])


def test_movs_include_a_session_typed_in_without_a_photograph():
    user = _manager()
    project, community, row = setting(with_plan=True)
    created = AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Household sensitisation drive",
            "activity_start": "2026-09-10",
            "activity_source": PLANNED,
            "activity_row_id": row["row_id"],
            "attendees": [{"full_name": "Aisha Bello", "sex": "female", "signature_present": True}],
        },
    )
    assert created["success"], created

    [item] = ActivityEvidenceService.movs(user, community.id, PLANNED, row["row_id"])["data"]["attendance"]
    assert item["kind"] == "attendance_session"
    assert item["processed"] is True
    assert item["pages"] == []


def test_payment_sheets_appear_only_for_finance_or_report_holders():
    manager = _manager()
    project, community, row = setting(with_plan=True)
    parked = PaymentExtractService.park(
        manager,
        {
            "source_images": [str(MediaObjectFactory(created_by=manager).id)],
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Household sensitisation drive",
            "activity_source": PLANNED,
            "activity_row_id": row["row_id"],
        },
    )
    assert parked["success"], parked

    seen = ActivityEvidenceService.movs(manager, community.id, PLANNED, row["row_id"])["data"]
    assert seen["payments_visible"] is True
    assert [p["extract_id"] for p in seen["payments"]] == [parked["data"]["id"]]

    hidden = ActivityEvidenceService.movs(_field_officer(), community.id, PLANNED, row["row_id"])["data"]
    assert hidden["payments_visible"] is False
    assert hidden["payments"] is None


def test_another_activitys_sheets_are_not_listed():
    user = _manager()
    project, community, row = setting(with_plan=True)
    from monitoring.services import ImplementationTrackerService

    other = ImplementationTrackerService.add_row(user, community.id, {"activity": "Another activity", "status": "ongoing"})["data"]["row"]
    _attendance_sheet(user, project, community, other["row_id"])
    assert ActivityEvidenceService.movs(user, community.id, PLANNED, row["row_id"])["data"]["attendance"] == []
