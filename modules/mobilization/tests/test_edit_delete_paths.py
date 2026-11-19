"""
The edit and delete halves of the mobilization tools, and the materializer guards.

Two clusters of behaviour that the tool-by-tool suites skip past because they test
the *creating* path:

  * **update / delete** — every one of these audits, and `delete_dip` refuses an
    approved plan. A delete that silently succeeds on an approved DIP would remove
    a plan devices have already executed against.
  * **materializer guards** — a submission that reaches approval without a
    community is skipped with a log line rather than raising. That matters because
    the materializer runs *inside the review transaction* (§7.5): an exception there
    would roll the reviewer's approval back and read to them as a broken button.
"""

import uuid

import pytest

from audit.services import AuditService
from identity.enums import Permission
from identity.tests.factories import UserFactory, assign_to_project, user_with_permissions
from mobilization.services import (
    DIPService,
    ScreeningService,
    materialize_needs_assessment,
    materialize_prioritization,
    materialize_problem_analysis,
    materialize_problem_tree,
    materialize_resources,
)
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db


def _editor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS)


def _audited(entity_type: str, entity_id, verb: str) -> bool:
    return AuditService.search(filters={"entity_type": entity_type, "entity_id": str(entity_id), "verb": verb})["data"]["count"] >= 1


# --------------------------------------------------------------------------- #
# MOB-02 screening
# --------------------------------------------------------------------------- #
def _screening(editor):
    ward = WardFactory()
    result = ScreeningService.create_screening(
        editor,
        {"name": "Amina Bello", "phone": "08031234567", "gender": "female", "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id)},
    )
    assert result["success"], result
    return result["data"], ward


def test_update_screening_saves_and_audits():
    editor = _editor()
    screening, _ = _screening(editor)

    updated = ScreeningService.update_screening(editor, screening["id"], {"name": "Amina Bello-Sani"})

    assert updated["success"] is True
    assert updated["data"]["name"] == "Amina Bello-Sani"
    assert _audited("mobilization.MobilizerScreening", screening["id"], "update")


def test_update_screening_rejects_an_invalid_geo_reference():
    """A ward id that does not exist is a validation error, not a 500."""
    editor = _editor()
    screening, _ = _screening(editor)

    result = ScreeningService.update_screening(editor, screening["id"], {"ward": str(uuid.uuid4())})

    assert result["error_code"] == "VALIDATION_ERROR"


def test_delete_screening_audits_and_then_reads_as_missing():
    editor = _editor()
    screening, _ = _screening(editor)

    assert ScreeningService.delete_screening(editor, screening["id"])["success"] is True
    assert _audited("mobilization.MobilizerScreening", screening["id"], "delete")
    assert ScreeningService.delete_screening(editor, screening["id"])["error_code"] == "NOT_FOUND"


def test_screening_edits_are_permission_gated():
    screening, _ = _screening(_editor())
    outsider = UserFactory()
    assert ScreeningService.update_screening(outsider, screening["id"], {"name": "x"})["error_code"] == "FORBIDDEN"
    assert ScreeningService.delete_screening(outsider, screening["id"])["error_code"] == "FORBIDDEN"


# --------------------------------------------------------------------------- #
# MOB-13 DIP
# --------------------------------------------------------------------------- #
def _dip(editor):
    ward = WardFactory()
    project = ProjectFactory()
    result = DIPService.create_dip(
        editor,
        {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T-01"},
    )
    assign_to_project(editor, project.id)
    assert result["success"], result
    return result["data"]


def test_update_dip_writes_header_geo_and_map_fields():
    editor = _editor()
    dip = _dip(editor)
    ward = WardFactory()

    updated = DIPService.update_dip(editor, dip["id"], {"team_code": "T-42", "ward": str(ward.id), "catchment_map_media_id": None})

    assert updated["success"] is True
    assert updated["data"]["team_code"] == "T-42"
    assert updated["data"]["ward"] == str(ward.id)
    assert _audited("mobilization.DIPlan", dip["id"], "update")


def test_delete_dip_refuses_once_the_plan_is_approved():
    """Devices have already received an approved plan and captured against it."""
    editor = _editor()
    dip = _dip(editor)
    DIPService.save_days(editor, dip["id"], [{"day_date": "2026-09-01", "assigned_to": str(editor.id), "settlement_name": "Zone A", "households_planned": 40}])
    DIPService.submit(editor, dip["id"])
    DIPService.approve(editor, dip["id"], "team_supervisor")

    refused = DIPService.delete_dip(editor, dip["id"])

    assert refused["error_code"] == "VALIDATION_ERROR"
    assert "Approved" in refused["message"]
    assert DIPService.get_dip(editor, dip["id"])["success"] is True  # still there


def test_delete_dip_removes_a_draft_and_audits():
    editor = _editor()
    dip = _dip(editor)

    assert DIPService.delete_dip(editor, dip["id"])["success"] is True
    assert _audited("mobilization.DIPlan", dip["id"], "delete")
    assert DIPService.delete_dip(editor, dip["id"])["error_code"] == "NOT_FOUND"


def test_dip_edits_are_permission_gated():
    dip = _dip(_editor())
    outsider = UserFactory()
    assert DIPService.update_dip(outsider, dip["id"], {"team_code": "X"})["error_code"] == "FORBIDDEN"
    assert DIPService.delete_dip(outsider, dip["id"])["error_code"] == "FORBIDDEN"


# --------------------------------------------------------------------------- #
# Materializer guards — a missing anchor must not break an approval
# --------------------------------------------------------------------------- #
class _AnchorlessSubmission:
    """An approved submission whose community never resolved (§7.5 materializer contract)."""

    def __init__(self, payload=None):
        self.id = uuid.uuid4()
        self.payload = payload or {}
        self.community_id = None
        self.project_id = None
        self.created_by = None


@pytest.mark.parametrize(
    "materialize",
    [materialize_needs_assessment, materialize_prioritization, materialize_resources, materialize_problem_tree, materialize_problem_analysis],
    ids=["needs", "prioritization", "resources", "problem_tree", "problem_analysis"],
)
def test_materializers_skip_a_submission_with_no_community(materialize, caplog):
    """Skipped and logged — never raised. The reviewer's approval must still commit."""
    with caplog.at_level("WARNING"):
        assert materialize(_AnchorlessSubmission()) is None
    assert any("no community" in record.message or "no community" in record.getMessage() for record in caplog.records)
