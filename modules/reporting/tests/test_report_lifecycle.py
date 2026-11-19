"""The ReportInstance lifecycle end-to-end on REP-01 (W-REP-001..005, FR-W-070).

Everything here runs with the AI tier absent — prose sections are empty rich text
and the flow still completes (ADD-REP §1.1). The numeric post-check, the
justification requirement on prefilled edits, the approval gate and the PDF
export are all exercised through the service layer.
"""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.management import call_command

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.enums import FactsState, FlagStatus, ReportState
from reporting.models import ReportInstance
from reporting.services import ReportService

from .field_helpers import approved_activity_report

pytestmark = pytest.mark.django_db

PERIOD = {"period_start": "2026-08-01", "period_end": "2026-08-07"}


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    """The field activity reports the weekly rolls up arrive through the sync path,
    which validates against the published `rep05_activity` schema."""
    call_command("seed_form_schemas", verbosity=0)


def _author():
    return user_with_permissions(Permission.MANAGE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def _approver():
    return user_with_permissions(Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def _project(user):
    """A project with one approved activity report in the week — enough for the
    weekly's facts to carry real figures (3 participants, 2 female, 1 special need).
    Phase 38: the weekly rolls up the field's activity reports, not attendance."""
    ward = WardFactory()
    # Deliberately digit-free names: the post-check grounds numerals found in facts
    # strings, so a factory name like "Project 3" would ground the number 3.
    project = ProjectFactory(name="Kano Polio Mobilization")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    approved_activity_report(project, community, nd_female=2, d_male=1)
    return project, community


def _report(user, project, **overrides):
    result = ReportService.create_report(user, "weekly", {"project": str(project.id), **PERIOD, **overrides})
    assert result["success"], result
    return ReportService.get_report(user, result["data"]["id"], template="weekly")["data"]


def _ready_for_review(user, project):
    report = _report(user, project)
    submitted = ReportService.submit_for_review(user, report["id"], template="weekly")
    assert submitted["success"], submitted
    return submitted["data"]


# --- Gallery + creation ---------------------------------------------------- #
def test_gallery_lists_the_catalogue_and_marks_availability():
    gallery = ReportService.templates(_author())["data"]
    by_template = {row["template"]: row for row in gallery}
    assert by_template["weekly"]["available"] is True
    assert by_template["weekly"]["section_count"] == 8
    # Phase 20 completed the catalogue: all four workbook templates are buildable.
    # The synthesis report (W-REP-011) is drafted with AI or not at all, so its tile
    # follows the tier — locked in this suite, which runs at AI_TIER=none.
    assert all(row["available"] for row in gallery if row["template"] != "project_synthesis")
    assert by_template["project_synthesis"]["available"] is False
    assert by_template["project_synthesis"]["requires_ai"] is True
    assert {t for t in by_template} == {"weekly", "activity", "monthly", "handover", "project_synthesis"}
    assert by_template["handover"]["scope_fields"] == []
    # W-REP-008: the activity anchor is one of three, never a fixed field.
    assert by_template["activity"]["scope_fields"] == []
    assert by_template["activity"]["scope_any_of"] == ["tracker_row", "transition_row", "activity_title"]


def test_create_seeds_empty_prose_and_queues_facts():
    user = _author()
    project, _community = _project(user)
    report = _report(user, project)

    assert report["state"] == ReportState.DRAFTING
    assert report["facts_state"] == FactsState.READY
    assert report["facts_version"] == 1
    # ADD-REP §1.1: without the AI tier the prose starts empty — and nothing here
    # advertises AI.
    assert [s["key"] for s in report["sections"]] == [
        "summary_of_activities",
        "community_feedback",
        "successes",
        "challenges",
        "recommendations_next_week",
        "planned_target",
        "target_achieved",
        "means_of_verification",
    ]
    assert all(s["text"] == "" and s["ai_drafted"] is False and s["model_tag"] == "" for s in report["sections"])
    assert report["prepared_by"]  # auto-filled from the session user
    # Prefilled elements resolve from the facts document.
    prefill = {row["path"]: row for row in report["prefill"]}
    assert prefill["participants.total"]["deterministic_value"] == 3
    assert prefill["participants.total"]["value"] == 3
    assert prefill["participants.total"]["edited"] is False
    assert prefill["participants.by_sex.female"]["justification_required"] is True
    assert prefill["locations_covered.names"]["value"] == ["Unguwar Rimi"]


def test_a_section_the_template_gained_later_still_reads_as_a_full_body():
    """A row written before its template grew a section stores no body for it; the
    detail must still hand the editor a complete section (found 2026-09-06 on a
    pre-phase-35 activity report — the editor crashed on `flags` of undefined)."""
    user = _author()
    project, _community = _project(user)
    report = _report(user, project)
    instance = ReportInstance.objects.get(id=report["id"])
    instance.sections = {k: v for k, v in instance.sections.items() if k != "successes"}
    instance.save(update_fields=["sections"])

    detail = ReportService.get_report(user, report["id"], template="weekly")["data"]
    body = next(s for s in detail["sections"] if s["key"] == "successes")
    assert body["flags"] == [] and body["text"] == "" and body["ai_drafted"] is False and body["justifications"] == []


def test_an_unknown_template_cannot_be_created():
    """The catalogue is closed: a template outside it is not a report type at all."""
    user = _author()
    project, _community = _project(user)
    result = ReportService.create_report(user, "quarterly", {"project": str(project.id), **PERIOD})
    assert result["error_code"] == "NOT_FOUND"


def test_period_must_not_end_before_it_starts():
    user = _author()
    project, _community = _project(user)
    result = ReportService.create_report(user, "weekly", {"project": str(project.id), "period_start": "2026-08-07", "period_end": "2026-08-01"})
    assert result["error_code"] == "VALIDATION_ERROR"


def test_authoring_requires_the_manage_reports_permission():
    outsider = UserFactory()
    project = ProjectFactory()
    assert ReportService.create_report(outsider, "weekly", {"project": str(project.id), **PERIOD})["error_code"] == "FORBIDDEN"
    assert ReportService.templates(AnonymousUser())["error_code"] == "UNAUTHORIZED"


# --- Prefilled-value edits (W-REP-005, acceptance) ------------------------- #
def test_prefill_edit_without_justification_is_rejected():
    user = _author()
    project, _community = _project(user)
    report = _report(user, project)

    result = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": "participants.total", "value": 11}]}, template="weekly")
    assert result["error_code"] == "VALIDATION_ERROR"
    assert "justification" in result["message"].lower()
    # Nothing was written.
    assert ReportInstance.objects.get(id=report["id"]).prefill_overrides == []


def test_justified_prefill_edit_retains_the_deterministic_value():
    user = _author()
    project, _community = _project(user)
    report = _report(user, project)

    result = ReportService.update_report(
        user,
        report["id"],
        {"prefill_overrides": [{"path": "participants.total", "value": 11, "justification": "Two attendance sheets were not yet digitized."}]},
        template="weekly",
    )
    assert result["success"], result
    row = {r["path"]: r for r in result["data"]["prefill"]}["participants.total"]
    assert row["value"] == 11
    assert row["deterministic_value"] == 3  # re-read from facts, never overwritten
    assert row["edited"] is True
    assert row["justification"].startswith("Two attendance sheets")
    assert row["actor"]

    stored = ReportInstance.objects.get(id=report["id"]).prefill_overrides[0]
    assert stored["deterministic_value"] == 3 and stored["edited_value"] == 11 and stored["at"]


def test_prefill_edit_can_be_reset_to_the_deterministic_value():
    user = _author()
    project, _community = _project(user)
    report = _report(user, project)
    ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": "participants.total", "value": 11, "justification": "Late sheets."}]}, template="weekly")

    result = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": "participants.total", "reset": True}]}, template="weekly")
    row = {r["path"]: r for r in result["data"]["prefill"]}["participants.total"]
    assert row["edited"] is False and row["value"] == 3


def test_unknown_prefill_path_is_rejected():
    user = _author()
    project, _community = _project(user)
    report = _report(user, project)
    result = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": "achieved.invented", "value": 1, "justification": "x"}]}, template="weekly")
    assert result["error_code"] == "VALIDATION_ERROR"


def test_unknown_section_is_rejected():
    user = _author()
    project, _community = _project(user)
    report = _report(user, project)
    result = ReportService.update_report(user, report["id"], {"sections": {"invented": {"text": "hello"}}}, template="weekly")
    assert result["error_code"] == "VALIDATION_ERROR"


# --- Numeric post-check (W-REP-003, acceptance) ---------------------------- #
def test_ungrounded_numeral_flags_the_section_and_blocks_approval():
    user = _approver()
    project, _community = _project(user)
    report = _report(user, project)

    saved = ReportService.update_report(
        user,
        report["id"],
        {"sections": {"summary_of_activities": {"text": "We reached 3 participants at 1 dialogue, and 250 more by radio."}}},
        template="weekly",
    )
    assert saved["success"], saved
    section = {s["key"]: s for s in saved["data"]["sections"]}["summary_of_activities"]
    # 3 (participants) and 1 (session count) are in facts; 250 is not.
    assert [f["canonical"] for f in section["flags"]] == ["250"]
    assert saved["data"]["open_flags"] == 1

    ReportService.submit_for_review(user, report["id"], template="weekly")
    blocked = ReportService.approve(user, report["id"], template="weekly")
    assert blocked["error_code"] == "VALIDATION_ERROR"
    assert "not in the facts" in blocked["message"]
    assert ReportInstance.objects.get(id=report["id"]).state == ReportState.IN_REVIEW


def test_editing_the_prose_clears_the_flag_and_unblocks_approval():
    user = _approver()
    project, _community = _project(user)
    report = _report(user, project)
    ReportService.update_report(user, report["id"], {"sections": {"successes": {"text": "Reached 250 people."}}}, template="weekly")
    ReportService.submit_for_review(user, report["id"], template="weekly")

    fixed = ReportService.update_report(user, report["id"], {"sections": {"successes": {"text": "Reached 3 people."}}}, template="weekly")
    assert fixed["data"]["open_flags"] == 0
    assert fixed["data"]["can_approve"] is True
    assert ReportService.approve(user, report["id"], template="weekly")["success"]


def test_justified_override_unblocks_approval_and_is_audited():
    from audit.services import AuditService

    user = _approver()
    project, _community = _project(user)
    report = _report(user, project)
    ReportService.update_report(user, report["id"], {"sections": {"challenges": {"text": "Fuel cost rose to 1,200 naira."}}}, template="weekly")
    ReportService.submit_for_review(user, report["id"], template="weekly")
    assert ReportService.approve(user, report["id"], template="weekly")["error_code"] == "VALIDATION_ERROR"

    justified = ReportService.justify_flag(user, report["id"], "challenges", "1,200", "Market price quoted by the team lead; not a platform figure.", template="weekly")
    assert justified["success"], justified
    section = {s["key"]: s for s in justified["data"]["sections"]}["challenges"]
    assert section["flags"][0]["status"] == FlagStatus.JUSTIFIED
    assert section["flags"][0]["justification"].startswith("Market price")
    assert justified["data"]["open_flags"] == 0
    assert ReportService.approve(user, report["id"], template="weekly")["success"]

    # The override is an audited action, not a silent edit (W-REP-003).
    events = AuditService.search(filters={"entity_type": "reporting.ReportInstance", "entity_id": str(report["id"])})["data"]["results"]
    assert any("numeric_override" in (event.get("metadata") or {}) for event in events)


def test_justifying_an_unflagged_number_is_refused():
    user = _author()
    project, _community = _project(user)
    report = _report(user, project)
    ReportService.update_report(user, report["id"], {"sections": {"challenges": {"text": "Nothing numeric here."}}}, template="weekly")
    assert ReportService.justify_flag(user, report["id"], "challenges", "42", "because", template="weekly")["error_code"] == "NOT_FOUND"
    assert ReportService.justify_flag(user, report["id"], "challenges", "42", "", template="weekly")["error_code"] == "VALIDATION_ERROR"


def test_a_justified_prefill_edit_grounds_that_number_in_prose():
    """Once an edit is justified and audited it IS the report's figure, so quoting
    it must not read as ungrounded (W-REP-003 ∩ W-REP-005)."""
    user = _author()
    project, _community = _project(user)
    report = _report(user, project)
    ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": "participants.total", "value": 11, "justification": "Late sheets."}]}, template="weekly")

    saved = ReportService.update_report(user, report["id"], {"sections": {"successes": {"text": "We reached 11 participants."}}}, template="weekly")
    assert saved["data"]["open_flags"] == 0


def test_regeneration_re_evaluates_prose_flags():
    """Flags are recomputed against the NEW facts version, not left as they were
    (FR-W-070 alternate flow: 'prose flags re-evaluate')."""
    user = _author()
    project, community = _project(user)
    report = _report(user, project)
    saved = ReportService.update_report(user, report["id"], {"sections": {"successes": {"text": "We reached 12 participants this week."}}}, template="weekly")
    section = {s["key"]: s for s in saved["data"]["sections"]}["successes"]
    assert [f["canonical"] for f in section["flags"]] == ["12"]  # only 3 reported so far

    # A second activity report with nine more participants is approved; 12 is now
    # a real figure once the facts are regenerated.
    approved_activity_report(project, community, title="Follow-up dialogue", start="2026-08-05", end="2026-08-05", nd_male=9)
    ReportService.run_facts_build(report["id"])

    refreshed = ReportService.get_report(user, report["id"], template="weekly")["data"]
    assert refreshed["facts"]["document"]["participants"]["total"] == 12
    assert {s["key"]: s for s in refreshed["sections"]}["successes"]["flags"] == []
    assert refreshed["open_flags"] == 0


# --- State machine + approval provenance (W-REP-004, acceptance) ----------- #
def test_state_machine_rejects_illegal_transitions():
    user = _approver()
    project, _community = _project(user)
    report = _report(user, project)

    # drafting → approved is not an edge. Illegal transitions carry the same code as
    # every other state machine in the platform (the DIP sign-off precedent).
    assert ReportService.approve(user, report["id"], template="weekly")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.submit_for_review(user, report["id"], template="weekly")["success"]
    # in_review → in_review is not an edge either.
    assert ReportService.submit_for_review(user, report["id"], template="weekly")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.approve(user, report["id"], template="weekly")["success"]
    # An approved report is terminal.
    assert ReportService.submit_for_review(user, report["id"], template="weekly")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.approve(user, report["id"], template="weekly")["error_code"] == "INVALID_TRANSITION"


def test_submitting_before_facts_exist_is_refused():
    user = _author()
    project, _community = _project(user)
    report = ReportInstance.objects.create(template="weekly", project_id=project.id, **PERIOD, created_by=user)
    result = ReportService.submit_for_review(user, report.id, template="weekly")
    assert result["error_code"] == "VALIDATION_ERROR"
    assert "facts" in result["message"].lower()


def test_approval_stamps_the_facts_version_and_approver():
    user = _approver()
    project, _community = _project(user)
    report = _ready_for_review(user, project)

    approved = ReportService.approve(user, report["id"], template="weekly")
    assert approved["success"], approved
    data = approved["data"]
    assert data["state"] == ReportState.APPROVED
    assert len(data["approvals"]) == 1
    stamp = data["approvals"][0]
    assert stamp["gate"] == "approver"
    assert stamp["facts_version"] == 1
    assert stamp["user"] == str(user.pk)
    assert stamp["at"]
    assert data["gates"] == [{"key": "approver", "label": "Approving officer", "recorded": True, "approval": stamp}]


def test_approval_requires_the_approve_permission():
    author = _author()
    project, _community = _project(author)
    report = _ready_for_review(author, project)
    assert ReportService.approve(author, report["id"], template="weekly")["error_code"] == "FORBIDDEN"


def test_unknown_gate_is_refused():
    user = _approver()
    project, _community = _project(user)
    report = _ready_for_review(user, project)
    assert ReportService.approve(user, report["id"], gate="chairman", template="weekly")["error_code"] == "VALIDATION_ERROR"


def test_an_approved_report_is_frozen():
    user = _approver()
    project, _community = _project(user)
    report = _ready_for_review(user, project)
    ReportService.approve(user, report["id"], template="weekly")

    assert ReportService.update_report(user, report["id"], {"sections": {"successes": {"text": "late edit"}}}, template="weekly")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.regenerate_facts(user, report["id"], template="weekly")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.delete_report(user, report["id"], template="weekly")["error_code"] == "INVALID_TRANSITION"
    assert ReportService.justify_flag(user, report["id"], "successes", "1", "x", template="weekly")["error_code"] == "INVALID_TRANSITION"
    # The stamped facts version is exactly what the approver read.
    assert ReportInstance.objects.get(id=report["id"]).current_facts_version == 1


# --- List, scoping, PDF ---------------------------------------------------- #
def test_list_filters_by_project_and_state():
    user = _approver()
    project, _community = _project(user)
    drafting = _report(user, project)
    approved = _ready_for_review(user, project)
    ReportService.approve(user, approved["id"], template="weekly")

    all_rows = ReportService.list_reports(user, "weekly", {"project": str(project.id)})["data"]
    assert {r["id"] for r in all_rows} == {drafting["id"], approved["id"]}
    only_approved = ReportService.list_reports(user, "weekly", {"project": str(project.id), "state": ReportState.APPROVED})["data"]
    assert [r["id"] for r in only_approved] == [approved["id"]]
    assert ReportService.list_reports(user, "nonsense", {})["error_code"] == "NOT_FOUND"


def test_a_mismatched_template_in_the_url_is_a_not_found():
    user = _author()
    project, _community = _project(user)
    report = _report(user, project)
    assert ReportService.get_report(user, report["id"], template="monthly")["error_code"] == "NOT_FOUND"


def test_pdf_export_is_approved_only_and_branded():
    from organization.services import OrganizationService

    user = _approver()
    OrganizationService.update_profile(user_with_permissions(Permission.MANAGE_ORGANIZATION), {"org_name": "eHealth Africa"})
    project, _community = _project(user)
    report = _ready_for_review(user, project)

    assert ReportService.export_pdf(user, report["id"], template="weekly")["error_code"] == "VALIDATION_ERROR"

    ReportService.approve(user, report["id"], template="weekly")
    result = ReportService.export_pdf(user, report["id"], template="weekly")
    assert result["success"], result
    assert result["data"]["bytes"][:5] == b"%PDF-"
    assert result["data"]["filename"].endswith(".pdf")


def test_pdf_prints_list_figures_as_prose_not_a_python_repr():
    """A list-valued prefill element must read as a line of text in the PDF.

    The API hands the editor raw JSON so it can render its own controls; printing
    that straight into the document put `['Unguwar Rimi']` — quotes, brackets and
    all — into the one artefact that leaves the platform.
    """
    from reporting.services import _printable_prefill

    row = _printable_prefill({"path": "locations_covered.names", "value": ["Unguwar Rimi", "Sabon Gari"], "deterministic_value": ["Unguwar Rimi", "Sabon Gari"]})
    assert row["value"] == "Unguwar Rimi, Sabon Gari"
    assert row["deterministic_value"] == "Unguwar Rimi, Sabon Gari"
    # Scalars and blanks are left exactly as the template expects to receive them.
    assert _printable_prefill({"value": 7, "deterministic_value": None})["value"] == 7
    assert _printable_prefill({"value": 7, "deterministic_value": None})["deterministic_value"] is None


def test_changing_the_period_rebuilds_the_facts():
    user = _author()
    project, _community = _project(user)
    report = _report(user, project)

    result = ReportService.update_report(user, report["id"], {"period_start": "2026-08-08", "period_end": "2026-08-14"}, template="weekly")
    assert result["success"], result
    assert ReportInstance.objects.get(id=report["id"]).current_facts_version == 2
    # The new week has no approved activity report, so the figures move to zero.
    document = ReportService.get_report(user, report["id"], template="weekly")["data"]["facts"]["document"]
    assert document["participants"]["total"] == 0
    assert document["scope"]["period_start"] == "2026-08-08"


def test_facts_build_falls_back_to_inline_without_a_broker(monkeypatch):
    """With no broker reachable the build must still happen — a queued-forever
    report would leave the manager staring at a progress bar (the export-job
    precedent)."""
    from reporting import tasks

    def _no_broker(_report_id):
        raise OSError("connection refused")

    monkeypatch.setattr(tasks.build_report_facts, "delay", _no_broker)
    user = _author()
    project, _community = _project(user)

    result = ReportService.create_report(user, "weekly", {"project": str(project.id), **PERIOD})
    assert result["success"], result
    assert result["data"]["facts_state"] == FactsState.READY
    assert result["data"]["facts_version"] == 1


def test_the_facts_build_is_dispatched_only_after_the_write_commits(monkeypatch):
    """A worker must never be handed a report the database has not committed yet.

    Dispatching from inside the service's own `atomic` block lets a real broker give
    the task to a worker that cannot see the instance, whose build then fails with
    NOT_FOUND and leaves the report pending forever behind a spinner. Pinned
    structurally rather than by behaviour: at dispatch time none of the service's own
    savepoints may still be open. (The surrounding depth is the test's own
    transaction, hence the baseline.)
    """
    from django.db import connection

    from reporting import tasks

    baseline = len(connection.savepoint_ids)
    depths: list[int] = []

    def _record_then_build(report_id):
        depths.append(len(connection.savepoint_ids))
        return ReportService.run_facts_build(report_id)

    monkeypatch.setattr(tasks.build_report_facts, "delay", _record_then_build)
    user = _author()
    project, _community = _project(user)

    report = _report(user, project)  # create dispatches build #1
    result = ReportService.update_report(user, report["id"], {"period_start": "2026-08-08", "period_end": "2026-08-14"}, template="weekly")
    assert result["success"], result  # a period change dispatches build #2

    assert depths == [baseline, baseline], "the facts build was enqueued inside an open transaction"
    assert ReportInstance.objects.get(id=report["id"]).current_facts_version == 2


def test_a_build_no_worker_ever_runs_is_reported_as_stalled(monkeypatch):
    """A vanished build must not masquerade as one still in progress.

    The broker can accept a task no worker will run — down, or running code that
    predates the task and discards it as unregistered. Nothing raises, so the
    instance sits at `pending` with an empty `facts_error`, and both the progress bar
    and the disabled Regenerate button read as "still working". Past the timeout the
    server calls it stalled so the Studio can offer the retry instead.
    """
    from django.test import override_settings

    from reporting import tasks

    monkeypatch.setattr(tasks.build_report_facts, "delay", lambda report_id: None)  # accepted, never run
    user = _author()
    project, _community = _project(user)

    created = ReportService.create_report(user, "weekly", {"project": str(project.id), **PERIOD})
    assert created["success"], created
    report_id = created["data"]["id"]

    # Freshly queued: genuinely in flight, so no retry is offered yet.
    assert created["data"]["facts_state"] == FactsState.PENDING
    assert created["data"]["facts_stalled"] is False

    with override_settings(REPORT_FACTS_BUILD_TIMEOUT_SECONDS=0):
        detail = ReportService.get_report(user, report_id, template="weekly")["data"]
        assert detail["facts_stalled"] is True

        # And the way out actually works: regenerating builds the facts for real.
        monkeypatch.setattr(tasks.build_report_facts, "delay", lambda rid: ReportService.run_facts_build(rid))
        again = ReportService.regenerate_facts(user, report_id, template="weekly")
        assert again["success"], again

    recovered = ReportService.get_report(user, report_id, template="weekly")["data"]
    assert (recovered["facts_state"], recovered["facts_version"], recovered["facts_stalled"]) == (FactsState.READY, 1, False)


def test_a_finished_or_approved_report_is_never_stalled():
    """Staleness is about a build in flight — a ready or approved report has none."""
    from django.test import override_settings

    user = _approver()
    project, _community = _project(user)
    report = _ready_for_review(user, project)

    with override_settings(REPORT_FACTS_BUILD_TIMEOUT_SECONDS=0):
        assert ReportService.get_report(user, report["id"], template="weekly")["data"]["facts_stalled"] is False
        approved = ReportService.approve(user, report["id"], template="weekly")
        assert approved["data"]["facts_stalled"] is False


def test_a_failing_builder_surfaces_on_the_instance(monkeypatch):
    """A failed assembly is reported, not swallowed — the Studio shows the error
    instead of a spinner that never resolves."""
    from reporting import facts as facts_mod

    user = _author()
    project, _community = _project(user)
    report = _report(user, project)

    def _boom(*_args, **_kwargs):
        raise RuntimeError("source unavailable")

    monkeypatch.setattr(facts_mod, "build_document", _boom)
    assert ReportService.run_facts_build(report["id"])["error_code"] == "INTERNAL_ERROR"

    instance = ReportInstance.objects.get(id=report["id"])
    assert instance.facts_state == FactsState.FAILED
    assert "source unavailable" in instance.facts_error
    assert instance.current_facts_version == 1  # the last good version is untouched
