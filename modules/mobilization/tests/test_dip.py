"""DIP planner (MOB-13): state machine, per-day validation, audited sign-offs,
and approved-only inbox delivery scoped to the device-user (W-MOB13-010..030)."""

import pytest

from audit.services import AuditService
from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import UserFactory, assign_to_project, user_with_permissions
from mobilization.enums import SignOffRole
from mobilization.services import DIPService
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db


def _editor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS)


def _make_dip(editor, ward=None):
    ward = ward or WardFactory()
    project = ProjectFactory()
    payload = {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T1"}
    res = DIPService.create_dip(editor, payload)
    assert res["success"], res
    assign_to_project(editor, project.id)
    return res["data"], ward


def _one_day(editor, date="2026-09-01"):
    return {"day_date": date, "assigned_to": str(editor.id), "settlement_name": "Zone A", "transport": "walk", "households_planned": 40}


# --- CRUD + edit gating ---------------------------------------------------- #

def test_create_requires_permission():
    project = ProjectFactory()
    ward = WardFactory()
    res = DIPService.create_dip(UserFactory(), {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id)})
    assert res["error_code"] == "FORBIDDEN"


def test_create_and_get_roundtrip():
    editor = _editor()
    dip, _ = _make_dip(editor)
    got = DIPService.get_dip(editor, dip["id"])
    assert got["success"] and got["data"]["round_type"] == "ipd"
    assert got["data"]["status"] == "draft"
    assert got["data"]["days"] == [] and got["data"]["places"] == []


# --- Per-day validation (W-MOB13-010) -------------------------------------- #

def test_save_days_requires_date():
    editor = _editor()
    dip, _ = _make_dip(editor)
    res = DIPService.save_days(editor, dip["id"], [{"settlement_name": "no date"}])
    assert res["error_code"] == "VALIDATION_ERROR"
    assert any(e["field"] == "day_date" for e in res["data"]["errors"])


def test_save_days_persists_and_counts_nonnegative():
    editor = _editor()
    dip, _ = _make_dip(editor)
    res = DIPService.save_days(editor, dip["id"], [_one_day(editor, "2026-09-01"), _one_day(editor, "2026-09-02")])
    assert res["success"] and len(res["data"]["days"]) == 2
    assert res["data"]["days"][0]["households_planned"] == 40


def test_list_rows_carry_a_day_count():
    """The list grid shows how many days a DIP has; the summary serializer never
    ships day rows, so the count has to travel with it."""
    editor = _editor()
    dip, _ = _make_dip(editor)
    DIPService.save_days(editor, dip["id"], [_one_day(editor, "2026-09-01"), _one_day(editor, "2026-09-02")])

    row = next(d for d in DIPService.list_dips(editor)["data"] if d["id"] == dip["id"])
    assert row["day_count"] == 2
    assert "days" not in row  # still a summary — no day rows shipped
    assert DIPService.get_dip(editor, dip["id"])["data"]["day_count"] == 2


def test_distance_and_travel_time_are_captured_separately():
    """The sheet's single distance+time cell is captured as two fields; the Excel
    export re-joins them so the official workbook still mirrors the paper form."""
    editor = _editor()
    dip, _ = _make_dip(editor)
    day = dict(_one_day(editor, "2026-09-01"), distance_from_meeting_point="3 km", estimated_travel_time="45 minutes")
    saved = DIPService.save_days(editor, dip["id"], [day])
    assert saved["success"], saved

    stored = saved["data"]["days"][0]
    assert stored["distance_from_meeting_point"] == "3 km"
    assert stored["estimated_travel_time"] == "45 minutes"
    assert "distance_time_from_takeoff" not in stored

    ctx = DIPService.dip_export_context(editor, dip["id"])["data"]
    assert ctx["days"][0]["distance_time_from_takeoff"] == "3 km · 45 minutes"


def test_export_joins_only_the_distance_or_time_that_was_captured():
    editor = _editor()
    dip, _ = _make_dip(editor)
    DIPService.save_days(editor, dip["id"], [dict(_one_day(editor, "2026-09-01"), distance_from_meeting_point="3 km")])
    ctx = DIPService.dip_export_context(editor, dip["id"])["data"]
    assert ctx["days"][0]["distance_time_from_takeoff"] == "3 km"  # no stray separator


def test_places_link_to_day():
    editor = _editor()
    dip, _ = _make_dip(editor)
    saved = DIPService.save_days(editor, dip["id"], [_one_day(editor)])
    day_id = saved["data"]["days"][0]["id"]
    res = DIPService.save_places(editor, dip["id"], [{"day": day_id, "settlement": "Zone A", "school_primary": True, "market_type": "weekly", "number_target": 12}])
    assert res["success"]
    place = res["data"]["places"][0]
    assert place["day"] == day_id and place["school_primary"] is True and place["number_target"] == 12


# --- State machine (W-MOB13-020) ------------------------------------------- #

def test_submit_requires_at_least_one_day():
    editor = _editor()
    dip, _ = _make_dip(editor)
    assert DIPService.submit(editor, dip["id"])["error_code"] == "VALIDATION_ERROR"


def test_full_flow_draft_submitted_approved_with_two_signoffs():
    editor = _editor()
    dip, _ = _make_dip(editor)
    DIPService.save_days(editor, dip["id"], [_one_day(editor)])
    sub = DIPService.submit(editor, dip["id"])
    assert sub["data"]["status"] == "submitted" and sub["data"]["submitted_at"]

    a1 = DIPService.approve(editor, dip["id"], SignOffRole.TEAM_SUPERVISOR)
    assert a1["data"]["status"] == "approved"
    a2 = DIPService.approve(editor, dip["id"], SignOffRole.GROUP_SUPERVISOR)
    assert len(a2["data"]["sign_offs"]) == 2
    roles = {s["role"] for s in a2["data"]["sign_offs"]}
    assert roles == {"team_supervisor", "group_supervisor"}


def test_illegal_transitions_rejected():
    editor = _editor()
    dip, _ = _make_dip(editor)
    DIPService.save_days(editor, dip["id"], [_one_day(editor)])
    # Cannot approve a draft.
    assert DIPService.approve(editor, dip["id"], SignOffRole.WFP)["error_code"] == "INVALID_TRANSITION"
    DIPService.submit(editor, dip["id"])
    # Cannot submit an already-submitted DIP.
    assert DIPService.submit(editor, dip["id"])["error_code"] == "INVALID_TRANSITION"
    DIPService.approve(editor, dip["id"], SignOffRole.WFP)
    # Cannot edit an approved DIP.
    assert DIPService.update_dip(editor, dip["id"], {"team_code": "X"})["error_code"] == "VALIDATION_ERROR"


def test_approve_requires_review_permission():
    editor = _editor()
    dip, _ = _make_dip(editor)
    DIPService.save_days(editor, dip["id"], [_one_day(editor)])
    DIPService.submit(editor, dip["id"])
    # A user with only edit rights cannot approve.
    edit_only = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    assert DIPService.approve(edit_only, dip["id"], SignOffRole.WFP)["error_code"] == "FORBIDDEN"


def test_signoff_recorded_as_audited_action():
    editor = _editor()
    dip, _ = _make_dip(editor)
    DIPService.save_days(editor, dip["id"], [_one_day(editor)])
    DIPService.submit(editor, dip["id"])
    DIPService.approve(editor, dip["id"], SignOffRole.TEAM_SUPERVISOR)
    # Sign-off recorded as an audited review action with the role in metadata.
    assert AuditService.exists(entity_type="mobilization.DIPlan", verb="review", metadata__role="team_supervisor")


# --- Inbox delivery (W-MOB13-030): approved-only, scoped, cursored --------- #

def test_inbox_delivers_only_approved_dip():
    editor = _editor()
    dip, ward = _make_dip(editor)
    DIPService.save_days(editor, dip["id"], [_one_day(editor)])
    DIPService.submit(editor, dip["id"])

    # A no-scope authenticated user sees instance-wide; submitted (unapproved) → not delivered.
    viewer = UserFactory()
    assert DIPService.inbox_payload(viewer) == []

    DIPService.approve(editor, dip["id"], SignOffRole.TEAM_SUPERVISOR)
    items = DIPService.inbox_payload(viewer)
    assert len(items) == 1 and items[0]["kind"] == "dip_schedule"
    assert items[0]["status"] == "approved" and items[0]["days"]


def test_inbox_omits_the_signed_map_url_but_keeps_the_media_id():
    """A presigned URL is clamped to ≤15 minutes (P-ADR-008), so one cached on a
    handset about to spend three days offline is dead before anybody opens it — and
    minting it costs a presign per DIP on every pull. The media id is what the device
    actually needs: it can ask for a fresh URL when someone wants to see the map.

    The detail read for the web keeps the URL, so this is the inbox's shape, not a
    removal.
    """
    editor = _editor()
    dip, _ward = _make_dip(editor)
    DIPService.save_days(editor, dip["id"], [_one_day(editor)])
    DIPService.submit(editor, dip["id"])
    DIPService.approve(editor, dip["id"], SignOffRole.TEAM_SUPERVISOR)

    item = DIPService.inbox_payload(UserFactory())[0]
    assert "catchment_map_url" not in item
    assert "catchment_map_media_id" in item

    # The web detail read is unchanged.
    assert "catchment_map_url" in DIPService.get_dip(editor, dip["id"])["data"]


def test_inbox_query_count_does_not_grow_with_the_number_of_plans(django_assert_max_num_queries):
    """`_serialize(detail=True)` walks `dip.days` and `dip.places` and falls back to
    `dip.days.count()`, so unprefetched it was three queries per plan on the endpoint
    every handset hits on every sync. Prefetched, the page costs a fixed number.
    """
    editor = _editor()
    ward = WardFactory()
    for _ in range(4):
        dip, _w = _make_dip(editor, ward=ward)
        DIPService.save_days(editor, dip["id"], [_one_day(editor)])
        DIPService.submit(editor, dip["id"])
        DIPService.approve(editor, dip["id"], SignOffRole.TEAM_SUPERVISOR)

    viewer = UserFactory()
    # Scope lookup + the plans + one prefetch each for days and places. Four plans
    # unprefetched cost 12 extra queries on top; the ceiling is deliberately loose
    # enough to survive an unrelated extra read and still fail on an N+1.
    with django_assert_max_num_queries(8):
        items = DIPService.inbox_payload(viewer)
    assert len(items) == 4
    assert all(i["day_count"] == 1 for i in items)


def test_inbox_scoped_to_device_user_geo():
    editor = _editor()
    dip, ward = _make_dip(editor)
    DIPService.save_days(editor, dip["id"], [_one_day(editor)])
    DIPService.submit(editor, dip["id"])
    DIPService.approve(editor, dip["id"], SignOffRole.TEAM_SUPERVISOR)

    # A user scoped to a DIFFERENT state must not receive this DIP.
    other = UserFactory()
    other_ward = WardFactory()
    assign_geo_scope(other, state_id=other_ward.lga.state_id)
    assert DIPService.inbox_payload(other) == []

    # A user scoped to the DIP's own state receives it.
    insider = UserFactory()
    assign_geo_scope(insider, state_id=ward.lga.state_id)
    assert len(DIPService.inbox_payload(insider)) == 1
