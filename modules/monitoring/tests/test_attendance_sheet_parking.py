"""
MON-04 path (c), device half — a handset parks a photographed sheet (M-MON04-030,
FR-M-042).

The mobile requirement is that mobile's role *ends at the photo*, and until this seam
existed that sentence had nowhere to land: a device could upload bytes to media_svc and
then had no way to attach the id to anything. The only route into the paper pipeline
demanded `MANAGE_MONITORING` and a live Tier B — a reviewer's permission and an
instance feature — and `uploaded` was a state with no exit, because both `save_review`
and `commit` refused anything that was not `ready_for_review`.

So the two claims here are:

  * a field worker with none of that can hand a sheet in, and only for a community
    they are actually assigned to;
  * a parked sheet reaches an ordinary AttendanceSession **with Tier B off**, by a
    reviewer typing it in — which is also the answer when Tier B is on and the model
    cannot read the page.
"""

import pytest
from django.test import override_settings

from ai_gateway.tests.factories import StubVisionClient, sheet_image_bytes
from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import user_with_permissions
from media_svc.tests.factories import MediaObjectFactory
from monitoring.enums import ExtractState
from monitoring.services import AttendanceExtractService, AttendanceService
from projects.tests.factories import make_community
from refdata.tests.factories import WardFactory

from .test_attendance_extraction import GOLDEN

pytestmark = pytest.mark.django_db

TIER_B = override_settings(AI_TIER="b", AI_TEXT_MODEL="stub-model:7b", AI_VISION_MODEL="stub-vlm:7b")


@pytest.fixture(autouse=True)
def extraction_runs_inline(monkeypatch):
    from ai_gateway import tasks
    from ai_gateway.services import AIGatewayService

    monkeypatch.setattr(tasks.run_extract_job, "delay", lambda job_id: AIGatewayService.run_extract_job(job_id))
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((600, 800))))


@pytest.fixture
def vlm(monkeypatch):
    client = StubVisionClient(GOLDEN)
    monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: client)
    return client


def _field_worker(email="worker@test.local"):
    """A field worker holds no monitoring permission — that is the point."""
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, email=email)


def _reviewer(email="reviewer@test.local"):
    return user_with_permissions(Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, email=email)


def _park(user, community=None, **overrides):
    data = {
        "source_image": str(MediaObjectFactory(created_by=user).id),
        "community": str(community.id) if community else None,
        "activity_title": "Ward stakeholder dialogue",
        "activity_location": "Gwarzo ward centre",
        "activity_start": "2026-09-10",
    }
    data.update(overrides)
    return AttendanceExtractService.park(user, data)


# --------------------------------------------------------------------------- #
# Parking — the device's half
# --------------------------------------------------------------------------- #
def test_a_field_worker_can_park_a_sheet_without_tier_b_or_monitoring_permission():
    worker = _field_worker()
    community = make_community()

    res = _park(worker, community)

    assert res["success"], res
    assert res["http_status"] == 201
    assert res["data"]["state"] == ExtractState.UPLOADED
    # No transcription yet — that is what "ends at the photo" means.
    assert res["data"]["rows"] == []


def test_parking_is_refused_for_a_community_outside_the_devices_scope():
    """Same rule and same helper as the MON-01 row delta: a device may only file
    against communities it could have been given."""
    theirs = make_community(settlement_name="Someone else's ward")
    outsider = _field_worker()
    assign_geo_scope(outsider, ward_id=WardFactory().id)

    assert _park(outsider, theirs)["error_code"] == "FORBIDDEN"

    insider = _field_worker(email="insider@test.local")
    assign_geo_scope(insider, ward_id=theirs.ward_id)
    assert _park(insider, theirs)["success"]


def test_parking_needs_a_real_image():
    worker = _field_worker()
    import uuid

    assert _park(worker, source_image=str(uuid.uuid4()))["error_code"] == "VALIDATION_ERROR"


def test_parking_requires_authentication():
    from django.contrib.auth.models import AnonymousUser

    assert AttendanceExtractService.park(AnonymousUser(), {"activity_title": "x"})["error_code"] == "UNAUTHORIZED"


# --------------------------------------------------------------------------- #
# The exit from `uploaded` — the half that did not exist
# --------------------------------------------------------------------------- #
def test_a_parked_sheet_becomes_a_session_with_tier_b_off():
    """The path an instance without the AI tier has to have.

    A reviewer types the rows off the photograph and commits; what comes out is an
    ordinary AttendanceSession, the same as web direct entry and the same as a
    model-read sheet. Before this, `save_review` refused an `uploaded` extract and the
    sheet could never leave the state a device put it in.
    """
    worker = _field_worker()
    community = make_community()
    parked = _park(worker, community)["data"]

    reviewer = _reviewer()
    typed = [
        {"values": {"full_name": "Amina Bello", "sex": "F", "phone": "08031112222", "signature_present": True}},
        {"values": {"full_name": "Musa Sani", "sex": "M", "phone": "08034445555", "signature_present": True}},
    ]
    saved = AttendanceExtractService.save_review(reviewer, parked["id"], {"rows": typed})
    assert saved["success"], saved
    # Entering it is what makes it reviewable — commit's gate is then untouched.
    assert saved["data"]["state"] == ExtractState.READY_FOR_REVIEW

    committed = AttendanceExtractService.commit(reviewer, parked["id"])
    assert committed["success"], committed

    sessions = AttendanceService.list_sessions(reviewer, community.id)["data"]
    assert len(sessions) == 1
    assert sessions[0]["attendee_count"] == 2


def test_a_hand_typed_sheet_still_cannot_commit_a_nameless_row():
    """The deterministic gate does not care where the rows came from."""
    worker = _field_worker()
    parked = _park(worker, make_community())["data"]
    reviewer = _reviewer()

    AttendanceExtractService.save_review(reviewer, parked["id"], {"rows": [{"values": {"full_name": "", "phone": "08031112222"}}]})
    refused = AttendanceExtractService.commit(reviewer, parked["id"])
    assert not refused["success"]


def test_a_reviewer_cannot_type_into_someone_elses_sheet_without_permission():
    worker = _field_worker()
    parked = _park(worker, make_community())["data"]

    assert AttendanceExtractService.save_review(worker, parked["id"], {"rows": []})["error_code"] == "FORBIDDEN"


# --------------------------------------------------------------------------- #
# Digitizing a parked sheet (Tier B)
# --------------------------------------------------------------------------- #
@TIER_B
def test_a_reviewer_can_send_a_parked_sheet_to_the_model(vlm):
    worker = _field_worker()
    parked = _park(worker, make_community())["data"]
    assert parked["state"] == ExtractState.UPLOADED

    res = AttendanceExtractService.digitize(_reviewer(), parked["id"])

    assert res["success"], res
    assert res["data"]["state"] == ExtractState.READY_FOR_REVIEW
    assert res["data"]["row_count"] == 6  # the pinned synthetic sheet


@TIER_B
def test_digitizing_twice_is_refused(vlm):
    worker = _field_worker()
    parked = _park(worker, make_community())["data"]
    reviewer = _reviewer()

    AttendanceExtractService.digitize(reviewer, parked["id"])
    again = AttendanceExtractService.digitize(reviewer, parked["id"])
    assert again["error_code"] == "INVALID_TRANSITION"


def test_digitizing_answers_the_same_way_as_the_rest_of_the_tier_when_it_is_off():
    """An instance without Tier B gives one answer about the instance, never
    "your image is invalid" for a feature it does not have (W-MON04-110)."""
    worker = _field_worker()
    parked = _park(worker, make_community())["data"]

    assert AttendanceExtractService.digitize(_reviewer(), parked["id"])["error_code"] == "SERVICE_UNAVAILABLE"


@TIER_B
def test_a_field_worker_cannot_start_a_digitization(vlm):
    worker = _field_worker()
    parked = _park(worker, make_community())["data"]

    assert AttendanceExtractService.digitize(worker, parked["id"])["error_code"] == "FORBIDDEN"


# --------------------------------------------------------------------------- #
# Over HTTP — the route a handset actually calls
# --------------------------------------------------------------------------- #
@override_settings(AI_TIER="none")
def test_parking_answers_201_over_http_with_the_tier_off(api_client):
    """The contrast that matters (§7.7): `POST /attendance-extracts` answers 503 on
    this instance because digitization is genuinely unavailable, while handing the
    sheet in must still work — otherwise the paper a worker collected has nowhere to
    go on any instance that has not bought a GPU."""
    worker = _field_worker()
    api_client.force_authenticate(user=worker)
    photo = MediaObjectFactory(created_by=worker)

    response = api_client.post(
        "/api/v1/attendance-sheets",
        {"source_image": str(photo.id), "activity_title": "Ward stakeholder dialogue"},
        format="json",
    )

    assert response.status_code == 201, response.json()
    assert response.json()["data"]["state"] == ExtractState.UPLOADED

    # And the reviewer's upload-and-digitize route still refuses, on the same instance.
    assert api_client.post("/api/v1/attendance-extracts", {"source_image": str(photo.id), "activity_title": "x"}, format="json").status_code == 503
