"""
Field reports become Studio instances on ingest (W-REP-008, M-REP-005..007).

The three payload→report mappings are pinned by golden fixtures shared with the
mobile repo (`golden/field_reports/<tool>.payload.json` is what a handset sends;
`.expected.json` is what the Studio must hold afterwards). Around them: the
submission stays `synced`, the facts build waits for the commit, a refusal costs
only its own record, and a correction retires the report it replaces.
"""

import datetime as dt
import json
import pathlib
import uuid

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.services import ImplementationTrackerService, TransitionTrackerService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.enums import FactsState, ReportSource, ReportState
from reporting.models import ReportFacts, ReportInstance
from workflow.enums import SubmissionState
from workflow.services import WorkflowService

pytestmark = pytest.mark.django_db

GOLDEN = pathlib.Path(__file__).parent / "golden" / "field_reports"
DEVICE = "handset-field-reports"


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


def _worker():
    return user_with_permissions(Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_REPORTS)


def _setting(*, with_plan=True):
    user = _worker()
    ward = WardFactory()
    project = ProjectFactory(name="Kano Measles Campaign")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    row = transition = None
    if with_plan:
        ImplementationTrackerService.create(user, community.id, {"activity_location": "Ward centre"})
        row_data = {"activity": "Household sensitisation drive", "status": "ongoing", "start_date": "2026-09-10", "end_date": "2026-09-11"}
        row = ImplementationTrackerService.add_row(user, community.id, row_data)["data"]["row"]
        TransitionTrackerService.create(user, community.id, {})
        transition = TransitionTrackerService.add_row(user, community.id, {"activity": "Hand over ward register", "status": "planned", "activity_date": "2026-09-20"})["data"]["row"]
    return user, project, community, row, transition


def _push(user, project, community, tool_code, payload, **extra):
    if community is not None and tool_code == "rep05_activity":
        # The handset writes the community into a community-scoped payload as well as
        # onto the envelope (draft_repository.dart); the schema requires it there.
        payload = {**payload, "community": str(community.id)}
    data = {
        "device_id": DEVICE,
        "client_uuid": uuid.uuid4(),
        "tool_code": tool_code,
        "form_version": 1,
        "payload": payload,
        "project": str(project.id),
        "community": str(community.id) if community else None,
        "captured_at": dt.datetime(2026, 9, 12, 10, 0, tzinfo=dt.timezone.utc),
    }
    data.update(extra)
    return WorkflowService.create_submission(user, data)


def _payload(tool_code: str) -> dict:
    return json.loads((GOLDEN / f"{tool_code}.payload.json").read_text())


def _expected(tool_code: str) -> dict:
    return json.loads((GOLDEN / f"{tool_code}.expected.json").read_text())


def _shape(report: ReportInstance) -> dict:
    """The parts of the instance the mapping decides — what the golden pins."""
    sections = {k: {"text": v["text"], "field_authored": v["field_authored"]} for k, v in report.sections.items()}
    scope = {k: v for k, v in report.scope.items() if k not in ("community", "tracker_row", "transition_row")}
    return {
        "template": report.template,
        "period_start": str(report.period_start),
        "period_end": str(report.period_end),
        "title": report.title,
        "prepared_by": report.prepared_by,
        "scope": scope,
        "sections": sections,
        "overrides": {o["path"]: {"value": o["edited_value"], "justified": bool(o["justification"])} for o in report.prefill_overrides},
        "field_grids": report.field_grids,
    }


# --- golden mappings ------------------------------------------------------- #
@pytest.mark.parametrize("tool_code", ["rep01_weekly", "rep02_monthly", "rep05_activity"])
def test_payload_maps_to_the_golden_report_shape(tool_code, django_capture_on_commit_callbacks):
    user, project, community, row, _transition = _setting()
    payload = _payload(tool_code)
    if tool_code == "rep05_activity":
        payload["activity_source_id"] = row["row_id"]

    with django_capture_on_commit_callbacks(execute=True):
        result = _push(user, project, community, tool_code, payload)

    assert result["success"], result
    report = ReportInstance.objects.get(submission_id=result["data"]["id"])
    expected = _expected(tool_code)
    if tool_code == "rep05_activity":
        expected["prepared_by"] = user.get_full_name() or user.email
    if tool_code == "rep01_weekly":
        expected["prepared_by"] = user.get_full_name() or user.email
    assert _shape(report) == expected
    assert report.source == ReportSource.FIELD
    assert report.state == ReportState.IN_REVIEW
    assert report.submitted_by_id == user.id
    assert str(report.community_id) == str(community.id)
    # The facts build ran once the batch committed.
    assert report.facts_state == FactsState.READY
    assert report.current_facts_version == 1


def test_the_submission_stays_synced_and_leaves_the_generic_queue(django_capture_on_commit_callbacks):
    user, project, community, _row, _t = _setting(with_plan=False)
    with django_capture_on_commit_callbacks(execute=True):
        result = _push(user, project, community, "rep01_weekly", _payload("rep01_weekly"))
    assert result["success"], result

    submission_id = result["data"]["id"]
    assert WorkflowService.submission_state(submission_id) == SubmissionState.SYNCED
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    assert submission_id not in {row["id"] for row in WorkflowService.list_queue(reviewer)["data"]["items"]}
    assert WorkflowService.review(reviewer, submission_id, "approve")["error_code"] == "INVALID_TRANSITION"


def test_weekly_and_monthly_accept_no_community(django_capture_on_commit_callbacks):
    user, project, _community, _row, _t = _setting(with_plan=False)
    with django_capture_on_commit_callbacks(execute=True):
        weekly = _push(user, project, None, "rep01_weekly", _payload("rep01_weekly"))
        monthly = _push(user, project, None, "rep02_monthly", _payload("rep02_monthly"))
    assert weekly["success"] and monthly["success"], (weekly, monthly)
    assert ReportInstance.objects.filter(source=ReportSource.FIELD, community__isnull=True).count() == 2


def test_an_activity_report_without_a_community_is_refused_and_leaves_no_row():
    user, project, _community, _row, _t = _setting(with_plan=False)
    payload = {**_payload("rep05_activity"), "activity_source_kind": "unplanned"}
    payload.pop("activity_source_id", None)

    result = _push(user, project, None, "rep05_activity", payload)

    assert result["success"] is False
    assert result["error_code"] == "VALIDATION_ERROR"
    # The schema refuses first (community is a required property); the ingest
    # handler's own check covers an envelope that names none either.
    assert "community" in result["message"] or any("community" in e["message"] for e in result["data"]["errors"])
    assert WorkflowService.id_map_for_device(DEVICE) == {}
    assert ReportInstance.objects.count() == 0


def test_an_activity_report_naming_an_unknown_plan_row_is_refused():
    user, project, community, _row, _t = _setting(with_plan=False)
    payload = {**_payload("rep05_activity"), "activity_source_id": str(uuid.uuid4())}

    result = _push(user, project, community, "rep05_activity", payload)

    assert result["success"] is False
    assert result["error_code"] == "NOT_FOUND"
    assert WorkflowService.id_map_for_device(DEVICE) == {}


def test_an_activity_report_can_anchor_to_a_roadmap_row_or_to_nothing(django_capture_on_commit_callbacks):
    user, project, community, _row, transition = _setting()
    roadmap = {**_payload("rep05_activity"), "activity_source_kind": "transition_roadmap", "activity_source_id": transition["row_id"]}
    unplanned = {**_payload("rep05_activity"), "activity_source_kind": "unplanned", "activity_title": "Emergency town-hall"}
    unplanned.pop("activity_source_id")

    with django_capture_on_commit_callbacks(execute=True):
        a = _push(user, project, community, "rep05_activity", roadmap)
        b = _push(user, project, community, "rep05_activity", unplanned)
    assert a["success"] and b["success"], (a, b)

    from_roadmap = ReportInstance.objects.get(submission_id=a["data"]["id"])
    assert from_roadmap.scope["transition_row"] == transition["row_id"]
    assert from_roadmap.scope["activity_source"] == "transition_roadmap"
    facts = ReportFacts.objects.filter(report=from_roadmap).order_by("-version").first().document
    assert facts["header"]["activity"] == "Hand over ward register"
    assert facts["header"]["source"] == "Transition Road Map"
    assert facts["header"]["ward"] == community.ward.name_en

    from_nowhere = ReportInstance.objects.get(submission_id=b["data"]["id"])
    assert from_nowhere.scope["activity_title"] == "Emergency town-hall"
    assert "tracker_row" not in from_nowhere.scope and "transition_row" not in from_nowhere.scope
    facts = ReportFacts.objects.filter(report=from_nowhere).order_by("-version").first().document
    assert facts["header"]["activity"] == "Emergency town-hall"
    assert facts["header"]["source"] == "Unplanned activity"


def test_field_prose_is_flagged_not_blocked_when_its_numerals_have_no_facts(django_capture_on_commit_callbacks):
    """The worker wrote '412 households'. No fact says 412. The report exists, in
    review, with a flag on that section — approval, not ingest, is where it blocks."""
    user, project, community, _row, _t = _setting(with_plan=False)
    payload = {**_payload("rep01_weekly"), "summary_of_activities": "We reached 412 households this week."}
    with django_capture_on_commit_callbacks(execute=True):
        result = _push(user, project, community, "rep01_weekly", payload)
    assert result["success"], result
    report = ReportInstance.objects.get(submission_id=result["data"]["id"])
    flags = report.sections["summary_of_activities"]["flags"]
    assert any(f["numeral"] == "412" for f in flags), flags
    assert report.state == ReportState.IN_REVIEW


def test_a_correction_retires_the_report_of_the_record_it_replaces(django_capture_on_commit_callbacks):
    user, project, community, _row, _t = _setting(with_plan=False)
    original = uuid.uuid4()
    with django_capture_on_commit_callbacks(execute=True):
        first = _push(user, project, community, "rep01_weekly", _payload("rep01_weekly"), client_uuid=original)
        second = _push(user, project, community, "rep01_weekly", {**_payload("rep01_weekly"), "successes": "Corrected."}, supersedes=original)
    assert first["success"] and second["success"], (first, second)

    old = ReportInstance.objects.get(submission_id=first["data"]["id"])
    new = ReportInstance.objects.get(submission_id=second["data"]["id"])
    assert old.state == ReportState.SUPERSEDED
    assert str(old.superseded_by_id) == str(new.id)
    assert new.scope["supersedes_report"] == str(old.id)
    assert WorkflowService.submission_state(first["data"]["id"]) == SubmissionState.SUPERSEDED


def test_a_deferred_community_is_linked_when_it_materializes(django_capture_on_commit_callbacks):
    """The handset named a community the server had not seen (§7.9): the report is
    accepted without one and picks it up when the community arrives."""
    from common import events

    user, project, community, _row, _t = _setting(with_plan=False)
    pending_uuid = str(uuid.uuid4())
    with django_capture_on_commit_callbacks(execute=True):
        result = _push(user, project, None, "rep02_monthly", {**_payload("rep02_monthly"), "community": pending_uuid})
    assert result["success"], result
    report = ReportInstance.objects.get(submission_id=result["data"]["id"])
    assert report.community_id is None
    assert report.scope["community_pending"] is True

    with django_capture_on_commit_callbacks(execute=True):
        events.publish("community.materialized", {"community": str(community.id), "source_client_uuid": pending_uuid, "source_submission": None, "project": str(project.id)})

    report.refresh_from_db()
    assert str(report.community_id) == str(community.id)
    assert "community_pending" not in report.scope
    assert report.current_facts_version == 2
