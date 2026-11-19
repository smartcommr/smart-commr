"""MOB-07 resources · MOB-11 problem tree (depth + auto-offer) · MOB-12 analysis."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from mobilization.models import ProblemAnalysisEntry, ProblemTree, ResourceItem, ResourceMappingEntry
from mobilization.services import (
    ProblemAnalysisService,
    ProblemTreeService,
    ResourceService,
    register_mobilization_materializers,
)
from projects.tests.factories import make_community
from workflow.services import WorkflowService
from workflow.tests.factories import SubmissionFactory

pytestmark = pytest.mark.django_db


def _reviewer():
    return user_with_permissions(Permission.REVIEW_SUBMISSIONS)


# --- Problem-tree depth validation (W-MOB11) ------------------------------- #

def test_tree_depth_accepts_two_levels():
    nodes = [{"text": "Poverty", "children": [{"text": "No jobs"}, {"text": "Poor harvest"}]}]
    assert ProblemTreeService.validate_tree(nodes)["valid"] is True


def test_tree_depth_rejects_three_levels():
    nodes = [{"text": "Poverty", "children": [{"text": "No jobs", "children": [{"text": "too deep"}]}]}]
    res = ProblemTreeService.validate_tree(nodes)
    assert res["valid"] is False


def test_tree_rejects_empty_text():
    assert ProblemTreeService.validate_tree([{"text": ""}])["valid"] is False


# --- Materialization round trips ------------------------------------------- #

def test_resources_materialize_from_submission():
    register_mobilization_materializers()
    community = make_community()
    payload = {"completed_by": "Field Officer", "resources": [
        {"resource_type_name": "Borehole", "available": "yes", "status": "functional", "location": "Centre"},
        {"resource_type_name": "Clinic", "available": "no", "status": "non_functional"},
    ]}
    sub = SubmissionFactory(tool_code="mob07_resource", community=community, project=community.project, payload=payload)
    WorkflowService.review(_reviewer(), sub.id, "approve")

    entry = ResourceMappingEntry.objects.get(source_submission_id=sub.id)
    assert entry.items.count() == 2
    borehole = ResourceItem.objects.get(entry=entry, resource_type_name="Borehole")
    assert borehole.available is True and borehole.status == "functional"


def test_resources_materialization_is_idempotent():
    register_mobilization_materializers()
    community = make_community()
    payload = {"resources": [{"resource_type_name": "Borehole", "available": True}]}
    sub = SubmissionFactory(tool_code="mob07_resource", community=community, project=community.project, payload=payload)
    WorkflowService.review(_reviewer(), sub.id, "approve")
    from mobilization.services import materialize_resources

    materialize_resources(sub)  # re-run
    entry = ResourceMappingEntry.objects.get(source_submission_id=sub.id)
    assert entry.items.count() == 1  # not duplicated


def test_problem_tree_materializes_and_normalizes():
    register_mobilization_materializers()
    community = make_community()
    payload = {
        "core_problem": "Low immunization coverage",
        "root_causes": [{"text": "Vaccine hesitancy", "children": [{"text": "Rumours"}]}],
        "effects": [{"text": "Disease outbreaks"}],
    }
    sub = SubmissionFactory(tool_code="mob11_problem_tree", community=community, project=community.project, payload=payload)
    WorkflowService.review(_reviewer(), sub.id, "approve")

    tree = ProblemTree.objects.get(source_submission_id=sub.id)
    assert tree.core_problem == "Low immunization coverage"
    assert tree.causes[0]["text"] == "Vaccine hesitancy"
    assert tree.causes[0]["children"][0]["text"] == "Rumours"


def test_root_cause_auto_offer_returns_approved_tree_causes():
    register_mobilization_materializers()
    community = make_community()
    payload = {
        "core_problem": "Low coverage",
        "root_causes": [{"text": "Hesitancy", "children": [{"text": "Rumours"}]}, {"text": "Access"}],
        "effects": [{"text": "Outbreaks"}],
    }
    sub = SubmissionFactory(tool_code="mob11_problem_tree", community=community, project=community.project, payload=payload)
    WorkflowService.review(_reviewer(), sub.id, "approve")

    viewer = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    causes = ProblemTreeService.root_causes(viewer, community.id)["data"]
    assert set(causes) == {"Hesitancy", "Rumours", "Access"}


def test_root_cause_offer_empty_when_no_tree():
    community = make_community()
    viewer = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    assert ProblemTreeService.root_causes(viewer, community.id)["data"] == []


# --- The field contract's own rules, as published (D6/D7) ------------------ #

def _push(tool_code, payload):
    """A push shaped like the device's: the envelope's community comes from the
    payload's own answer (mobile stamps it at submit), so a payload with no
    community arrives with no community anywhere."""
    import uuid

    from django.core.management import call_command

    call_command("seed_form_schemas")
    return WorkflowService.create_submission(
        UserFactory(),
        {
            "device_id": "handset-field-1",
            "client_uuid": str(uuid.uuid4()),
            "tool_code": tool_code,
            "form_version": 1,
            "community": payload.get("community"),
            "payload": payload,
        },
    )


@pytest.mark.parametrize(
    "tool_code,payload",
    [
        ("mob11_problem_tree", {"core_problem": "Low coverage", "root_causes": [{"text": "Hesitancy"}], "effects": [{"text": "Outbreaks"}]}),
        ("mob12_problem_analysis", {"completed_by": "PO", "problems": [{"reported_problem": "No nurses"}]}),
        ("mob07_resource", {"resources": [{"resource_type_name": "Borehole"}]}),
        ("mob09_needs", {"sections": {"schools_available": "no"}}),
        ("mob10_prioritization", {"items": [{"need": "Roof", "negative_impact": "high", "actionable": "yes", "resources": "available"}]}),
    ],
)
def test_capture_without_a_community_is_rejected_not_silently_dropped(tool_code, payload):
    """Every community-scoped mobile tool: the materializer drops a community-less
    record with nothing but a log line (the D4 silent-loss shape), so the schema
    refuses it instead and the device gets a per-record rejection it can show.

    MOB-07's field contract says `community` is required in as many words.
    MOB-09's and MOB-10's do not list the field at all — their render blocks
    publish it and their materializers cannot proceed without it, which is the
    same thing said less clearly. Requiring it on all five was Salim's call;
    the SRD wording is the part still to catch up."""
    result = _push(tool_code, payload)
    assert result["success"] is False
    assert result["error_code"] == "VALIDATION_ERROR"
    assert any("community" in str(e) for e in result["data"]["errors"])


def test_problem_analysis_timeline_is_a_date_picker():
    """M-MOB12-010: `timeline` is a date, not free text — a row whose timeline
    reads "next quarter" cannot be sorted, filtered or chased."""
    from forms_engine.management.commands.seed_form_schemas import build_documents

    _code, _cat, document = build_documents()[("mob12_problem_analysis", 1)]
    rows = document["render"]["sections"][0]["fields"][2]
    assert rows["id"] == "problems"
    timeline = next(f for f in rows["fields"] if f["id"] == "timeline")
    assert timeline["widget"] == "date"


def test_problem_analysis_materializes_and_filters():
    register_mobilization_materializers()
    community = make_community()
    payload = {"completed_by": "PO", "problems": [
        {"reported_problem": "No nurses", "category": "institutional", "priority_level": "high"},
        {"reported_problem": "Bad road", "category": "technical", "priority_level": "low"},
    ]}
    sub = SubmissionFactory(tool_code="mob12_problem_analysis", community=community, project=community.project, payload=payload)
    WorkflowService.review(_reviewer(), sub.id, "approve")

    entry = ProblemAnalysisEntry.objects.get(source_submission_id=sub.id)
    assert len(entry.rows) == 2

    viewer = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    high = ProblemAnalysisService.list_analyses(viewer, community.id, {"priority": "high"})["data"]
    assert len(high[0]["rows"]) == 1
    assert high[0]["rows"][0]["reported_problem"] == "No nurses"


def test_problem_analysis_export_rows_flatten():
    register_mobilization_materializers()
    community = make_community()
    payload = {"problems": [
        {"reported_problem": "No nurses", "category": "institutional", "priority_level": "high", "proposed_action": "Post staff"},
        {"reported_problem": "Bad road", "category": "technical", "priority_level": "low"},
    ]}
    sub = SubmissionFactory(tool_code="mob12_problem_analysis", community=community, project=community.project, payload=payload)
    WorkflowService.review(_reviewer(), sub.id, "approve")

    viewer = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    headers, rows = ProblemAnalysisService.export_rows(viewer, {"community": str(community.id)})
    assert "Reported problem" in headers
    assert len(rows) == 2  # rows flattened across the entry
    nurse = next(r for r in rows if r["Reported problem"] == "No nurses")
    assert nurse["Category"] == "Institutional" and nurse["Priority"] == "High"


def test_resource_list_and_csv_rows():
    register_mobilization_materializers()
    community = make_community()
    payload = {"resources": [{"resource_type_name": "Borehole", "available": True, "status": "functional"}]}
    sub = SubmissionFactory(tool_code="mob07_resource", community=community, project=community.project, payload=payload)
    WorkflowService.review(_reviewer(), sub.id, "approve")

    viewer = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    listed = ResourceService.list_resources(viewer, community.id, {"status": "functional"})
    assert len(listed["data"]) == 1

    headers, rows = ResourceService.export_rows(viewer, {"community": str(community.id)})
    assert rows[0]["resource_type_name"] == "Borehole"
    assert rows[0]["available"] == "Yes"
