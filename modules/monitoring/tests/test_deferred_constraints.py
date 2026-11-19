"""
Unresolvable geo references degrade politely instead of 500-ing (W-NFR-003, §7.5).

Django creates PostgreSQL foreign keys `DEFERRABLE INITIALLY DEFERRED`, so a row
that references a geo id which does not exist **saves without complaint** and only
fails at `COMMIT`. Every `except IntegrityError:` in the codebase that meant to turn
that into a `VALIDATION_ERROR`, or into a record with its geo fields cleared, was
therefore unreachable — the failure arrived after the handler, as a 500 for a web
caller and as a rolled-back *approval* for a reviewer.

`common.db.assert_constraints()` closes it. These tests are the reason it stays
closed; they live in `monitoring` because the fix spans projects, mobilization and
monitoring, and only the highest of those may import the other two (W-BE-001).
"""

import uuid

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from projects.services import CommunityService
from projects.tests.factories import ProjectFactory, cover_states, make_community
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db

GHOST = str(uuid.uuid4())  # a geo id that was never seeded — or was deleted since


def _mapper():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS)


def _community_payload(node, **overrides) -> dict:
    return {
        "state": str(node.lga.state_id),
        "lga": str(node.lga_id),
        "ward": str(node.id),
        "settlement_name": "Unguwar Rimi",
        **overrides,
    }


# --------------------------------------------------------------------------- #
# Web paths answer VALIDATION_ERROR
# --------------------------------------------------------------------------- #
def test_mapping_a_community_against_a_ghost_ward_is_a_validation_error():
    mapper = _mapper()
    ward = WardFactory()
    project = ProjectFactory()
    cover_states(project, ward.lga.state)

    result = CommunityService.create_community(mapper, project.id, _community_payload(ward, ward=GHOST))

    assert result["success"] is False
    assert result["error_code"] == "VALIDATION_ERROR"
    assert "geo reference" in result["message"]
    # The savepoint rolled back cleanly — the connection is still usable, which is
    # the half of the fix a bare constraint check would have missed.
    assert CommunityService.create_community(mapper, project.id, _community_payload(ward))["success"] is True


def test_updating_a_community_onto_a_ghost_lga_is_a_validation_error():
    mapper = _mapper()
    community = make_community()

    result = CommunityService.update_community(mapper, community.id, {"lga": GHOST})

    assert result["error_code"] == "VALIDATION_ERROR"
    community.refresh_from_db()
    assert str(community.lga_id) != GHOST  # nothing was written

    # …and an ordinary edit still works afterwards.
    assert CommunityService.update_community(mapper, community.id, {"settlement_name": "Renamed"})["success"] is True


def test_screening_capture_rejects_a_ghost_ward_rather_than_crashing():
    from mobilization.services import ScreeningService

    mapper = _mapper()
    ward = WardFactory()
    created = ScreeningService.create_screening(mapper, {"name": "Amina Bello", "phone": "08031234567", "state": str(ward.lga.state_id), "ward": GHOST})
    assert created["error_code"] == "VALIDATION_ERROR"

    good = ScreeningService.create_screening(mapper, {"name": "Amina Bello", "phone": "08031234567", "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id)})
    assert good["success"] is True
    assert ScreeningService.update_screening(mapper, good["data"]["id"], {"ward": GHOST})["error_code"] == "VALIDATION_ERROR"


def test_adding_a_stakeholder_still_succeeds_through_the_new_savepoint():
    """The guard wraps every stakeholder create — prove the ordinary path is intact."""
    from mobilization.services import StakeholderService

    community = make_community()
    added = StakeholderService.create_stakeholder(_mapper(), community.id, {"name": "Ward head", "influence": "high", "interest": "high"})
    assert added["success"] is True


# --------------------------------------------------------------------------- #
# Materializer paths keep the approval
# --------------------------------------------------------------------------- #
class _Submission:
    """An approved submission carrying a geo id that no longer resolves."""

    def __init__(self, payload, project_id=None, community_id=None):
        self.id = uuid.uuid4()
        self.payload = payload
        self.project_id = project_id
        self.community_id = community_id
        self.created_by = None


def test_materializing_a_community_with_a_ghost_ward_is_skipped_not_fatal(caplog):
    """The reviewer's approval must commit; the record simply does not materialize."""
    from django.apps import apps

    # Another module's table, so it is reached through the app registry rather than
    # imported — the boundary applies to tests too (W-BE-001).
    Community = apps.get_model("projects", "Community")
    project = ProjectFactory()
    before = Community.objects.count()

    with caplog.at_level("WARNING"):
        materialized = _materialize_community(_Submission({"state": GHOST, "ward": GHOST, "settlement_name": "Ghost"}, project_id=project.id))

    assert materialized is None
    assert Community.objects.count() == before
    assert any("not materialised" in record.getMessage() for record in caplog.records)


def test_materializing_a_screening_drops_the_bad_geo_and_keeps_the_record():
    """A screening is a person: keep the identity columns, lose the unresolved geo."""
    from django.apps import apps

    from mobilization.services import materialize_screening
    from workflow.tests.factories import SubmissionFactory

    MobilizerScreening = apps.get_model("mobilization", "MobilizerScreening")

    # A real Submission row: `MobilizerScreening.source_submission_id` is a true FK,
    # and the constraint check now validates *every* deferred reference, not just geo.
    submission = SubmissionFactory(tool_code="mob02_screening", payload={"name": "Sani Abubakar", "phone": "08031234567", "state": GHOST, "ward": GHOST})
    materialize_screening(submission)

    screening = MobilizerScreening.objects.get(source_submission_id=submission.id)
    assert screening.name == "Sani Abubakar"
    assert screening.state_id is None and screening.ward_id is None


def test_materializing_a_supervision_visit_with_a_ghost_community_is_skipped(caplog):
    """`SupervisionVisit.community` is NOT NULL — a visit to nowhere is not a record."""
    from monitoring.models import SupervisionVisit  # this module's own table
    from monitoring.services import materialize_supervision_visit

    submission = _Submission({"community": GHOST, "visit_date": "2026-08-03", "supervisors": "A. Bello", "focus_areas": []})

    with caplog.at_level("WARNING"):
        materialize_supervision_visit(submission)

    assert not SupervisionVisit.objects.filter(source_submission_id=submission.id).exists()
    assert any("not materialised" in record.getMessage() for record in caplog.records)


def test_materializing_an_attendance_session_keeps_the_row_without_its_community():
    """`AttendanceSession.community` *is* nullable — the attendees are the record."""
    from monitoring.models import AttendanceSession  # this module's own table
    from monitoring.services import materialize_attendance

    submission = _Submission({"community": GHOST, "activity_title": "Ward dialogue", "attendees": [{"full_name": "Amina Bello"}]})
    materialize_attendance(submission)

    session = AttendanceSession.objects.get(source_submission_id=submission.id)
    assert session.community_id is None
    assert session.activity_title == "Ward dialogue"


def _materialize_community(submission):
    from projects.services import materialize_community

    return materialize_community(submission)
