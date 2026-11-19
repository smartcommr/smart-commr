"""Shared builders for the field-report tests (phases 35–37): a project with one
community, a worker, and a push through the sync path's service."""

import datetime as dt
import json
import pathlib
import uuid

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.services import ImplementationTrackerService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.models import ReportInstance
from workflow.services import WorkflowService

GOLDEN = pathlib.Path(__file__).parent / "golden" / "field_reports"
DEVICE = "handset-field-reports"


def reviewer():
    return user_with_permissions(Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def worker():
    return user_with_permissions(Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, first_name="Amina", last_name="Yusuf")


def setting(*, with_plan: bool = False, project_name="Kano Measles Campaign", settlement="Unguwar Rimi"):
    ward = WardFactory()
    project = ProjectFactory(name=project_name)
    community = make_community(project=project, ward=ward, settlement_name=settlement)
    row = None
    if with_plan:
        user = reviewer()
        ImplementationTrackerService.create(user, community.id, {"activity_location": "Ward centre"})
        row_data = {"activity": "Household sensitisation drive", "status": "ongoing", "start_date": "2026-09-10", "end_date": "2026-09-11"}
        row = ImplementationTrackerService.add_row(user, community.id, row_data)["data"]["row"]
    return project, community, row


def payload(tool_code: str) -> dict:
    return json.loads((GOLDEN / f"{tool_code}.payload.json").read_text())


def push(user, project, community, tool_code, body, **extra):
    if community is not None and tool_code == "rep05_activity":
        body = {**body, "community": str(community.id)}
    data = {
        "device_id": extra.pop("device_id", DEVICE),
        "client_uuid": uuid.uuid4(),
        "tool_code": tool_code,
        "form_version": 1,
        "payload": body,
        "project": str(project.id),
        "community": str(community.id) if community else None,
        "captured_at": dt.datetime(2026, 9, 12, 10, 0, tzinfo=dt.timezone.utc),
    }
    data.update(extra)
    return WorkflowService.create_submission(user, data)


def activity_payload(
    *,
    title="Community dialogue",
    start="2026-08-04",
    end="2026-08-04",
    period=("2026-08-01", "2026-08-07"),
    status="completed",
    budgeted=0,
    spent=0,
    nd_male=0,
    nd_female=0,
    d_male=0,
    d_female=0,
    prose=None,
) -> dict:
    """A `rep05_activity` payload for an **unplanned** activity (no tracker row to
    look up), with digit-free prose so no numeral reaches the facts by accident.
    The GESI 2×2 is the officer's own count; the server re-derives the total."""
    words = prose or {}
    return {
        "activity_source_kind": "unplanned",
        "activity_title": title,
        "start_date": start,
        "end_date": end,
        "amount_budgeted": budgeted,
        "amount_spent": spent,
        "activity_status": status,
        "reporting_period": {"start": period[0], "end": period[1]},
        "intro_overview": words.get("intro_overview", "A dialogue with caregivers about the campaign."),
        "activity_brief": words.get("activity_brief", "Objective: raise awareness among caregivers."),
        "results_accomplishments": words.get("results_accomplishments", "Every planned compound was visited."),
        "challenges_mitigation": words.get("challenges_mitigation", "Some compounds were locked; revisited in the evening."),
        "lessons_recommendations": words.get("lessons_recommendations", "Evening visits reach more caregivers."),
        "gesi": {"non_disability_male": nd_male, "non_disability_female": nd_female, "disability_male": d_male, "disability_female": d_female, "total": nd_male + nd_female + d_male + d_female},
        "unintended_outcomes": words.get("unintended_outcomes", ""),
        "next_steps": [],
    }


def approved_activity_report(project, community, *, filer=None, approver=None, approve=True, **payload_kwargs) -> ReportInstance:
    """File one activity report from the field and, by default, approve it — the
    record a generated weekly or monthly rolls up (phase 38). Needs the form
    schemas seeded (`seed_form_schemas`)."""
    from reporting.services import ReportService

    report = field_report(filer or worker(), project, community, "rep05_activity", activity_payload(**payload_kwargs))
    if approve:
        result = ReportService.approve(approver or reviewer(), report.id, template="activity")
        assert result["success"], result
        report.refresh_from_db()
    return report


def field_report(user, project, community, tool_code="rep01_weekly", body=None, **extra) -> ReportInstance:
    """Push one field report and return its Studio instance (facts built)."""
    from reporting.services import ReportService

    result = push(user, project, community, tool_code, body if body is not None else payload(tool_code), **extra)
    assert result["success"], result
    report = ReportInstance.objects.get(submission_id=result["data"]["id"])
    ReportService.run_facts_build(report.id)
    report.refresh_from_db()
    return report
