"""The DIP workbook carries each day's implementation outcome in its own block, after
the verbatim form rows (W-MOB13-060)."""

import datetime as dt
import io
import uuid
from unittest import mock

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.tests.factories import assign_to_project, user_with_permissions
from mobilization.services import DIPService, apply_day_outcome_delta
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory
from reporting import dip_render

pytestmark = pytest.mark.django_db


class _FakeSubmission:
    def __init__(self, payload, created_by):
        self.id = uuid.uuid4()
        self.payload = payload
        self.created_by = created_by
        self.project_id = None
        self.community_id = None


def test_workbook_has_the_outcome_block_per_day():
    from openpyxl import load_workbook

    call_command("seed_option_lists", verbosity=0)
    user = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS)
    ward = WardFactory()
    project = ProjectFactory()
    dip = DIPService.create_dip(
        user,
        {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T-04"},
    )["data"]
    assign_to_project(user, project.id)
    days = DIPService.save_days(
        user, dip["id"], [{"day_date": "2026-10-05", "assigned_to": str(user.id), "settlement_name": "A"}, {"day_date": "2026-10-06", "assigned_to": str(user.id), "settlement_name": "B"}]
    )["data"]["days"]
    DIPService.submit(user, dip["id"])
    DIPService.approve(user, dip["id"], "team_supervisor")
    with mock.patch("mobilization.services.timezone.localdate", return_value=dt.date(2026, 10, 5)):
        assert apply_day_outcome_delta(_FakeSubmission({"dip_day": days[0]["id"], "outcome_version": 1, "status": "partially_achieved", "reason_code": "weather", "comment": "Rain"}, user))["success"]
        ctx = DIPService.dip_export_context(user, dip["id"])["data"]

    ws = load_workbook(io.BytesIO(dip_render.build_dip_workbook(ctx, {"name": "eHA"}))).active
    cells = {(c.row, c.column): c.value for row in ws.iter_rows() for c in row if c.value not in (None, "")}
    heading_row = next(r for (r, c), v in cells.items() if v == "Implementation outcome (recorded after the day)")
    labels = {cells.get((heading_row + i, 1)): heading_row + i for i in range(1, 5)}
    assert set(labels) == {"Implementation status", "Reason (if not fully achieved)", "Comment", "Recorded by / at"}
    status_row = labels["Implementation status"]
    assert cells[(status_row, 2)] == "Partially achieved"
    assert cells[(status_row, 3)] == "Upcoming"
    assert cells[(labels["Reason (if not fully achieved)"], 2)] == "Weather / flooding"
    assert cells[(labels["Comment"], 2)] == "Rain"
    assert cells[(labels["Recorded by / at"], 2)]
