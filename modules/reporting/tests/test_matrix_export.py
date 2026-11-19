"""MOB-06 matrix export + MOB-05 report + MOB-02 detail PDF (W-SYS-032, W-BE-013)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from mobilization.enums import Level
from mobilization.services import ScreeningService, StakeholderService
from organization.services import OrganizationService
from projects.tests.factories import make_community
from reporting.services import ExportService
from workflow.tests.factories import SubmissionFactory

pytestmark = pytest.mark.django_db


def _captor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_ORGANIZATION)


def _seed_community_with_stakeholders():
    captor = _captor()
    OrganizationService.update_profile(captor, {"org_name": "eHealth Africa"})
    community = make_community()
    StakeholderService.create_stakeholder(
        captor, community.id, {"name": "Chief Musa", "role_in_community": "Leader", "influence_level": Level.HIGH, "interest_level": Level.HIGH, "reason": "Key", "engagement_strategy": ["meetings"]}
    )
    StakeholderService.create_stakeholder(
        captor, community.id, {"name": "Nurse Ada", "role_in_community": "Health worker", "influence_level": Level.LOW, "interest_level": Level.HIGH, "reason": "Cares", "engagement_strategy": ["awareness"]}  # noqa: E501
    )
    return captor, community


def test_matrix_json():
    captor, community = _seed_community_with_stakeholders()
    result = ExportService.render_stakeholder_matrix(captor, community.id, "json")
    assert result["success"] is True
    assert result["data"]["stakeholder_count"] == 2


def test_matrix_jpeg_bytes():
    captor, community = _seed_community_with_stakeholders()
    result = ExportService.render_stakeholder_matrix(captor, community.id, "jpeg")
    assert result["success"] is True
    assert result["data"]["bytes"][:3] == b"\xff\xd8\xff"  # JPEG SOI marker
    assert result["data"]["filename"].endswith(".jpg")


def test_matrix_pdf_bytes():
    captor, community = _seed_community_with_stakeholders()
    result = ExportService.render_stakeholder_matrix(captor, community.id, "pdf")
    assert result["success"] is True
    assert result["data"]["bytes"][:5] == b"%PDF-"


def test_only_approved_stakeholders_plotted():
    captor, community = _seed_community_with_stakeholders()
    # An unapproved (synced) mobile submission must NOT appear on the matrix.
    SubmissionFactory(tool_code="mob05_stakeholder", community=community, project=community.project, payload={"name": "Ghost", "influence_level": "high", "interest_level": "high"})
    result = ExportService.render_stakeholder_matrix(captor, community.id, "json")
    assert result["data"]["stakeholder_count"] == 2  # not 3


def test_empty_matrix_renders():
    captor = _captor()
    OrganizationService.update_profile(captor, {"org_name": "eHA"})
    community = make_community()
    result = ExportService.render_stakeholder_matrix(captor, community.id, "jpeg")
    assert result["success"] is True
    assert result["data"]["bytes"][:3] == b"\xff\xd8\xff"


def test_stakeholder_report_pdf():
    captor, community = _seed_community_with_stakeholders()
    result = ExportService.render_stakeholder_report(captor, community.id)
    assert result["success"] is True
    assert result["data"]["bytes"][:5] == b"%PDF-"


def test_screening_pdf():
    captor = _captor()
    OrganizationService.update_profile(captor, {"org_name": "eHealth Africa"})
    created = ScreeningService.create_screening(captor, {"name": "Amina", "phone": "08030001234", "qualifications": ["hnd_bsc"], "languages": ["hausa"], "experience_band": "5-10"})
    result = ExportService.render_screening_pdf(captor, created["data"]["id"])
    assert result["success"] is True
    assert result["data"]["bytes"][:5] == b"%PDF-"


def test_problem_tree_png_and_pdf():
    from mobilization.services import ProblemTreeService, register_mobilization_materializers
    from workflow.services import WorkflowService

    register_mobilization_materializers()
    captor = _captor()
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    OrganizationService.update_profile(captor, {"org_name": "eHealth Africa"})
    community = make_community()
    payload = {"core_problem": "Low coverage", "root_causes": [{"text": "Hesitancy", "children": [{"text": "Rumours"}]}], "effects": [{"text": "Outbreaks"}]}
    sub = SubmissionFactory(tool_code="mob11_problem_tree", community=community, project=community.project, payload=payload)
    WorkflowService.review(reviewer, sub.id, "approve")
    tree_id = ProblemTreeService.list_trees(captor, community.id)["data"][0]["id"]

    png = ExportService.render_problem_tree(captor, tree_id, "png")
    assert png["success"] is True
    assert png["data"]["bytes"][:8] == b"\x89PNG\r\n\x1a\n"

    pdf = ExportService.render_problem_tree(captor, tree_id, "pdf")
    assert pdf["success"] is True
    assert pdf["data"]["bytes"][:5] == b"%PDF-"


def test_plan_pdf():
    from mobilization.services import PlanService

    captor = _captor()
    OrganizationService.update_profile(captor, {"org_name": "eHealth Africa"})
    community = make_community()
    PlanService.save_plan(captor, community.id, "action", {"rows": [{"activity": "Outreach", "status": "planned"}], "completed_by": "PO"}, finalize=True)
    result = ExportService.render_plan_pdf(captor, community.id, "action")
    assert result["success"] is True
    assert result["data"]["bytes"][:5] == b"%PDF-"


def test_plan_tabular_export_rows():
    from reporting.services import ExportService as ES

    captor = _captor()
    community = make_community()
    from mobilization.services import PlanService

    PlanService.save_plan(captor, community.id, "action", {"rows": [{"activity": "Outreach", "status": "ongoing"}]}, finalize=True)
    # Registered as a tabular export resource.
    started = ES.start_export(captor, "action-plan", "csv", {"community": str(community.id)})
    assert started["success"] is True


def test_needs_assessment_pdf():
    # Build the assessment through the public approve→materialize path (reporting
    # must not import mobilization.models — module boundary W-BE-001).
    from mobilization.services import NeedsAssessmentService, register_mobilization_materializers
    from workflow.services import WorkflowService

    register_mobilization_materializers()
    captor = _captor()
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    OrganizationService.update_profile(captor, {"org_name": "eHealth Africa"})
    community = make_community()
    payload = {"sections": {"hf_available": "no", "schools_available": "no"}, "weightset_version": 1, "identified_needs": {"health": "Clinic needed"}}
    sub = SubmissionFactory(tool_code="mob09_needs", community=community, project=community.project, payload=payload)
    WorkflowService.review(reviewer, sub.id, "approve")

    assessment_id = NeedsAssessmentService.list_assessments(captor, community.id)["data"][0]["id"]
    result = ExportService.render_needs_assessment_pdf(captor, assessment_id)
    assert result["success"] is True
    assert result["data"]["bytes"][:5] == b"%PDF-"
