"""A photographed sheet is visible only inside the caller's area (phase 50, W-SYS-002).

Every by-id read and action on an attendance or payment sheet used to check
authentication only. An out-of-area sheet now reads as not found — the answer a
missing sheet gives — and the lists show only sheets in the caller's area.
"""

import pytest

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import user_with_permissions
from media_svc.tests.factories import MediaObjectFactory
from monitoring.services import AttendanceExtractService
from projects.tests.factories import make_community
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db

PERMS = (Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_PAYMENTS)
SERVICES = [AttendanceExtractService]


def _park(user, community, service):
    data = {"source_images": [str(MediaObjectFactory(created_by=user).id)], "community": str(community.id), "activity_title": "Dialogue"}
    result = service.park(user, data)
    assert result["success"], result
    return result["data"]["id"]


def _people():
    community = make_community()
    insider = user_with_permissions(*PERMS, email="in@test.local")
    assign_geo_scope(insider, ward_id=community.ward_id)
    outsider = user_with_permissions(*PERMS, email="out@test.local")
    assign_geo_scope(outsider, ward_id=WardFactory().id)
    return community, insider, outsider


@pytest.mark.parametrize("service", SERVICES)
def test_another_areas_sheet_reads_as_not_found(service):
    community, insider, outsider = _people()
    extract_id = _park(insider, community, service)

    assert service.get(insider, extract_id)["success"]
    assert service.get(outsider, extract_id)["error_code"] == "NOT_FOUND"
    assert service.reject(outsider, extract_id, "unreadable")["error_code"] == "NOT_FOUND"


@pytest.mark.parametrize("service", SERVICES)
def test_the_list_shows_only_the_callers_area(service):
    community, insider, outsider = _people()
    extract_id = _park(insider, community, service)

    assert [e["id"] for e in service.list_extracts(insider)["data"]] == [extract_id]
    assert service.list_extracts(outsider)["data"] == []


def test_a_user_with_no_area_sees_every_sheet():
    community, insider, _ = _people()
    extract_id = _park(insider, community, AttendanceExtractService)
    unscoped = user_with_permissions(*PERMS, email="admin@test.local")
    assert AttendanceExtractService.get(unscoped, extract_id)["success"]
