"""REP-04 Program Handover Form — deliverables grid, dual acknowledgement, immutability.

The acceptance-critical behaviour: the form finalizes only when **both**
signatories have acknowledged, and is immutable afterwards — every further write
rejected server-side (W-REP-004, the DIP sign-off pattern).
"""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.services import TransitionTrackerService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.enums import FactsState
from reporting.services import ReportService

pytestmark = pytest.mark.django_db

PERIOD = {"period_start": "2026-10-01", "period_end": "2026-12-31"}


def _author():
    return user_with_permissions(
        Permission.MANAGE_REPORTS,
        Permission.APPROVE_REPORTS,
        Permission.MANAGE_MONITORING,
        Permission.EDIT_COMMUNITY_MAPPING,
    )


def _project_with_transition(user, *, rows=True):
    ward = WardFactory()
    project = ProjectFactory(name="Kano Transition Phase")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    TransitionTrackerService.create(user, community.id, {})
    if rows:
        TransitionTrackerService.add_row(
            user, community.id, {"activity": "Hand over cold-chain equipment", "status": "completed", "activity_date": "2026-11-02", "responsible": "L. Ibrahim"}
        )
        TransitionTrackerService.add_row(user, community.id, {"activity": "Transfer volunteer register", "status": "ongoing", "responsible": "A. Bello", "timeline": "December"})
    return project, community


def _report(user, project, **overrides):
    result = ReportService.create_report(user, "handover", {"project": str(project.id), **PERIOD, **overrides})
    assert result["success"], result
    return ReportService.get_report(user, result["data"]["id"], template="handover")["data"]


def _grid(report, path="deliverables.rows"):
    return next(g for g in report["grids"] if g["path"] == path)


def _finalized(user, project):
    """A handover with both acknowledgements recorded — the immutable end state."""
    report = _report(user, project)
    assert ReportService.submit_for_review(user, report["id"], template="handover")["success"]
    ReportService.approve(user, report["id"], "handing_over", template="handover", signatory={"name": "L. Ibrahim", "role": "Outgoing coordinator"})
    ReportService.approve(user, report["id"], "receiving", template="handover", signatory={"name": "Dr. S. Mohammed", "role": "PHC director"})
    return ReportService.get_report(user, report["id"], template="handover")["data"]


# --- Deliverables grid ------------------------------------------------------ #
def test_deliverables_are_suggested_from_the_transition_tracker():
    user = _author()
    project, _community = _project_with_transition(user)
    report = _report(user, project)
    grid = _grid(report)

    assert report["facts_state"] == FactsState.READY
    assert [r["cells"]["deliverable"]["value"] for r in grid["rows"]] == ["Hand over cold-chain equipment", "Transfer volunteer register"]
    assert grid["rows"][0]["cells"]["responsible_person"]["value"] == "L. Ibrahim"
    # Only two of the columns come from the platform; the rest are the author's.
    manual = {c["key"] for c in grid["columns"] if c["manual"]}
    assert manual == {"receiving_institution", "handover_date", "notes"}
    prefill = {r["path"]: r for r in report["prefill"]}
    assert prefill["deliverables.count"]["value"] == 2
    assert prefill["deliverables.completed_count"]["value"] == 1


def test_deliverables_are_not_period_filtered():
    """A handover closes a phase: a deliverable dated outside the stated period must
    still appear, or a closure document silently omits what was handed over."""
    user = _author()
    project, _community = _project_with_transition(user)
    # The cold-chain row is dated 2026-11-02; report a period that excludes it.
    result = ReportService.create_report(user, "handover", {"project": str(project.id), "period_start": "2026-12-01", "period_end": "2026-12-31"})
    assert result["success"], result
    report = ReportService.get_report(user, result["data"]["id"], template="handover")["data"]

    assert "Hand over cold-chain equipment" in [r["cells"]["deliverable"]["value"] for r in _grid(report)["rows"]]


def test_author_supplied_columns_need_no_justification():
    user = _author()
    project, _community = _project_with_transition(user)
    report = _report(user, project)
    path = _grid(report)["rows"][0]["cells"]["receiving_institution"]["path"]

    saved = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": path, "value": "Kano State PHCDA"}]}, template="handover")
    assert saved["success"], saved
    assert _grid(saved["data"])["rows"][0]["cells"]["receiving_institution"]["value"] == "Kano State PHCDA"


def test_a_handover_with_no_deliverables_cannot_be_reviewed():
    """REP-04: deliverables ≥ 1."""
    user = _author()
    project, _community = _project_with_transition(user, rows=False)
    report = _report(user, project)

    result = ReportService.submit_for_review(user, report["id"], template="handover")
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")
    assert "deliverables" in result["message"].lower()


# --- Dual acknowledgement (acceptance) -------------------------------------- #
def test_both_signatories_are_required_before_the_form_finalizes():
    user = _author()
    project, _community = _project_with_transition(user)
    report = _report(user, project)
    assert [g["key"] for g in report["gates"]] == ["handing_over", "receiving"]

    assert ReportService.submit_for_review(user, report["id"], template="handover")["success"]

    first = ReportService.approve(user, report["id"], "handing_over", template="handover", signatory={"name": "L. Ibrahim", "role": "Outgoing coordinator"})
    assert first["success"], first
    # One acknowledgement is not a handover: still in review, not yet immutable.
    assert first["data"]["state"] == "in_review"
    assert "remaining gates" in first["message"]

    second = ReportService.approve(user, report["id"], "receiving", template="handover", signatory={"name": "Dr. S. Mohammed", "role": "PHC director"})
    assert second["success"], second
    assert second["data"]["state"] == "approved"

    stamps = {a["gate"]: a for a in second["data"]["approvals"]}
    assert stamps["handing_over"]["signatory_name"] == "L. Ibrahim"
    assert stamps["handing_over"]["signatory_role"] == "Outgoing coordinator"
    assert stamps["receiving"]["signatory_name"] == "Dr. S. Mohammed"
    assert stamps["receiving"]["signatory_role"] == "PHC director"
    # Each acknowledgement records its own date and the facts version it saw.
    assert all(s["at"] and s["facts_version"] == 1 for s in stamps.values())


def test_the_same_gate_cannot_be_acknowledged_twice():
    user = _author()
    project, _community = _project_with_transition(user)
    report = _report(user, project)
    ReportService.submit_for_review(user, report["id"], template="handover")
    ReportService.approve(user, report["id"], "handing_over", template="handover")

    again = ReportService.approve(user, report["id"], "handing_over", template="handover")
    assert (again["success"], again["error_code"]) == (False, "VALIDATION_ERROR")


def test_an_unknown_acknowledgement_gate_is_refused():
    user = _author()
    project, _community = _project_with_transition(user)
    report = _report(user, project)
    ReportService.submit_for_review(user, report["id"], template="handover")

    result = ReportService.approve(user, report["id"], "witness", template="handover")
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")


# --- Immutable after finalizing (acceptance) -------------------------------- #
def test_a_finalized_handover_rejects_every_further_write():
    """PATCH, flag-justify, facts regeneration, another approval and delete are all
    refused server-side with INVALID_TRANSITION."""
    user = _author()
    project, _community = _project_with_transition(user)
    report = _finalized(user, project)
    rid = report["id"]
    assert report["state"] == "approved"

    assert ReportService.update_report(user, rid, {"sections": {"key_objectives": {"text": "late edit"}}}, template="handover")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.update_report(user, rid, {"title": "renamed"}, template="handover")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.regenerate_facts(user, rid, template="handover")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.approve(user, rid, template="handover")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.submit_for_review(user, rid, template="handover")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.delete_report(user, rid, template="handover")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.justify_flag(user, rid, "key_objectives", "1", "because", template="handover")["error_code"] == "INVALID_TRANSITION"


def test_a_finalized_handover_keeps_its_deliverable_edits_and_acknowledgements():
    """Immutability must preserve the record, not just refuse writes."""
    user = _author()
    project, _community = _project_with_transition(user)
    report = _report(user, project)
    path = _grid(report)["rows"][0]["cells"]["receiving_institution"]["path"]
    ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": path, "value": "Kano State PHCDA"}]}, template="handover")
    ReportService.submit_for_review(user, report["id"], template="handover")
    ReportService.approve(user, report["id"], "handing_over", template="handover", signatory={"name": "L. Ibrahim"})
    ReportService.approve(user, report["id"], "receiving", template="handover", signatory={"name": "Dr. S. Mohammed"})

    final = ReportService.get_report(user, report["id"], template="handover")["data"]
    assert _grid(final)["rows"][0]["cells"]["receiving_institution"]["value"] == "Kano State PHCDA"
    assert len(final["approvals"]) == 2


def test_a_finalized_handover_exports_a_pdf():
    user = _author()
    project, _community = _project_with_transition(user)
    report = _finalized(user, project)

    pdf = ReportService.export_pdf(user, report["id"], template="handover")
    assert pdf["success"], pdf
    assert pdf["data"]["bytes"][:5] == b"%PDF-"
