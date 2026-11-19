"""The campaign dashboard says what became of each planned day (W-MOB13-060):
`plan_vs_actual[].implementation_status` and the `days` counts, read through the DIP
seam so they agree with the planner."""

import datetime as dt
import uuid
from unittest import mock

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.tests.factories import assign_to_project, user_with_permissions
from mobilization.services import DIPService, apply_day_outcome_delta
from monitoring.services import CampaignDashboardService
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db


class _FakeSubmission:
    def __init__(self, payload, created_by):
        self.id = uuid.uuid4()
        self.payload = payload
        self.created_by = created_by
        self.project_id = None
        self.community_id = None


def test_dashboard_counts_days_by_what_became_of_them():
    call_command("seed_option_lists", verbosity=0)
    user = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS, Permission.VIEW_DASHBOARDS)
    ward = WardFactory()
    project = ProjectFactory()
    dip = DIPService.create_dip(
        user,
        {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T-04"},
    )["data"]
    assign_to_project(user, project.id)
    days = DIPService.save_days(
        user,
        dip["id"],
        [
            {"day_date": "2026-10-03", "assigned_to": str(user.id), "settlement_name": "A"},  # will be achieved
            {"day_date": "2026-10-04", "assigned_to": str(user.id), "settlement_name": "B"},  # passed, unreported
            {"day_date": "2026-10-05", "assigned_to": str(user.id), "settlement_name": "C"},  # today: not achieved
            {"day_date": "2026-10-06", "assigned_to": str(user.id), "settlement_name": "D"},  # upcoming
        ],
    )["data"]["days"]
    DIPService.submit(user, dip["id"])
    DIPService.approve(user, dip["id"], "team_supervisor")

    with mock.patch("mobilization.services.timezone.localdate", return_value=dt.date(2026, 10, 5)):
        assert apply_day_outcome_delta(_FakeSubmission({"dip_day": days[0]["id"], "outcome_version": 1, "status": "achieved"}, user))["success"]
        assert apply_day_outcome_delta(_FakeSubmission({"dip_day": days[2]["id"], "outcome_version": 1, "status": "not_achieved", "reason_code": "insecurity"}, user))["success"]
        summary = CampaignDashboardService.project_summary(user, project.id)["data"]

    assert summary["days"] == {"planned": 4, "achieved": 1, "partially_achieved": 0, "not_achieved": 1, "not_reported": 1, "upcoming": 1}
    by_settlement = {row["settlement"]: row for row in summary["plan_vs_actual"]}
    assert by_settlement["A"]["implementation_status"] == "achieved" and by_settlement["A"]["tally_count"] == 0
    assert by_settlement["B"]["implementation_status"] == "not_reported"
    assert by_settlement["C"]["outcome"]["reason_code"] == "insecurity"
    assert by_settlement["D"]["implementation_status"] == "upcoming"
