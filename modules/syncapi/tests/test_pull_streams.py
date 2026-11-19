"""Pull-stream shapes: reserved slots, wipe flag, device-scoped inbox."""

import pytest

from identity.tests.factories import UserFactory, assign_to_project
from syncapi.services import SyncapiService

from .factories import DeviceFactory

pytestmark = pytest.mark.django_db


def test_reference_scoring_weights_distributed():
    # Phase 8 (W-BE-011): the reference stream carries the versioned weight-sets
    # plus the shared deficit constants so mobile scores match the server.
    res = SyncapiService.pull_reference(UserFactory(), None)
    weights = res["data"]["scoring_weights"]
    assert len(weights) >= 1
    v1 = next(w for w in weights if w["version"] == 1)
    assert v1["weights"]["health"]["hf_available"] == 3
    assert v1["constants"]["common_disease_threshold"] == 3


def test_inbox_dip_schedule_empty_when_none_approved():
    # No approved DIPs → the schedule slot is empty (Phase 12 wired, W-MOB13-030).
    res = SyncapiService.pull_inbox(UserFactory(), token_device_id="dev-x", cursor=None)
    assert res["data"]["dip_schedule"] == []


def test_inbox_delivers_approved_dip_schedule_and_advances_cursor():
    """An approved DIP surfaces on /sync/inbox and the shared cursor excludes it next pull."""
    from identity.enums import Permission
    from identity.tests.factories import user_with_permissions
    from mobilization.enums import SignOffRole
    from mobilization.services import DIPService
    from projects.tests.factories import ProjectFactory
    from refdata.tests.factories import WardFactory

    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS)
    ward = WardFactory()
    project = ProjectFactory()
    created = DIPService.create_dip(editor, {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id)})
    dip_id = created["data"]["id"]
    assign_to_project(editor, project.id)
    DIPService.save_days(editor, dip_id, [{"day_date": "2026-09-01", "assigned_to": str(editor.id), "settlement_name": "Zone A"}])
    DIPService.submit(editor, dip_id)

    viewer = UserFactory()
    # Before approval the DIP must never be delivered.
    assert SyncapiService.pull_inbox(viewer, token_device_id="dev-1", cursor=None)["data"]["dip_schedule"] == []

    DIPService.approve(editor, dip_id, SignOffRole.TEAM_SUPERVISOR)
    first = SyncapiService.pull_inbox(viewer, token_device_id="dev-1", cursor=None)
    assert len(first["data"]["dip_schedule"]) == 1
    cursor = first["data"]["next_cursor"]
    assert cursor
    # Re-pull with the cursor: the already-delivered DIP is not replayed.
    assert SyncapiService.pull_inbox(viewer, token_device_id="dev-1", cursor=cursor)["data"]["dip_schedule"] == []


def test_every_pull_stream_key_is_declared_in_its_typed_slice():
    """The output serializers document the frozen response shapes (SRD-M §5), so a
    key the endpoint returns and the serializer does not is a contract defect — a
    generated client simply drops it.

    This is the general check, not a spot fix: `tracker_rows` had been returned since
    phase 16 and declared nowhere, and only the prose contract (§7.3) knew about it.
    Written to catch the *next* stream slot as well as that one, in both directions —
    an undeclared key is invisible to clients, and a declared key that no longer
    exists is a promise the server has quietly stopped keeping.
    """
    from syncapi.serializers import SyncInboxStreamSerializer, SyncReferenceStreamSerializer, SyncSchemaStreamSerializer

    user = UserFactory()
    cases = [
        (SyncSchemaStreamSerializer, SyncapiService.pull_schemas(user, None)),
        (SyncReferenceStreamSerializer, SyncapiService.pull_reference(user, None)),
        (SyncInboxStreamSerializer, SyncapiService.pull_inbox(user, token_device_id="dev-slice", cursor=None)),
    ]
    for serializer, res in cases:
        declared = set(serializer().fields)
        returned = set(res["data"])
        assert returned == declared, f"{serializer.__name__}: undeclared {returned - declared}, missing {declared - returned}"


def test_inbox_requires_device_claim():
    res = SyncapiService.pull_inbox(UserFactory(), token_device_id=None, cursor=None)
    assert res["error_code"] == "FORBIDDEN"


def test_inbox_wipe_flag_delivered():
    dev = "dev-wipe"
    DeviceFactory(device_id=dev, wipe_requested=True)
    res = SyncapiService.pull_inbox(UserFactory(), token_device_id=dev, cursor=None)
    assert res["data"]["wipe"] is True


def test_unauthenticated_pull_rejected():
    from django.contrib.auth.models import AnonymousUser

    assert SyncapiService.pull_schemas(AnonymousUser(), None)["error_code"] == "UNAUTHORIZED"
