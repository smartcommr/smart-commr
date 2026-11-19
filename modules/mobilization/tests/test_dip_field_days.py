"""MOB-13's field leg (W-MOB13-050, M-MOB13-020): a day plan captured on the
handset and attached to a web DIP header.

Service-level: the materializer, the ingest guard, the cross-field validator, the
`dip_plans` header stream, and the planner's replace-all leaving field-captured
days alone. The full push → review → approve path is in
syncapi/tests/test_day_plan_sync.py.
"""

import uuid

import pytest

from audit.services import AuditService
from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import UserFactory, assign_to_project, user_with_permissions
from mobilization.enums import DIPStatus, SignOffRole
from mobilization.models import DIPDayPlan, DIPlan
from mobilization.services import (
    CODE_DIP_DAY_DATE_TAKEN,
    CODE_DIP_NOT_FOUND,
    CODE_HEADS_WITHOUT_SCATTERED,
    DIPService,
    check_day_plan,
    dip_labels,
    ingest_day_plan,
    materialize_day_plan,
    resolve_day_plan_anchors,
)
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db


def _planner():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS)


def _header(user, *, ward=None, project=None, team_code="T-04"):
    ward = ward or WardFactory()
    project = project or ProjectFactory()
    dip = DIPService.create_dip(
        user,
        {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": team_code},
    )["data"]
    assign_to_project(user, project.id)
    return DIPlan.objects.get(id=dip["id"]), ward, project


class _FakeSubmission:
    """(id, payload, created_by, project_id) — the approved workflow.Submission's
    contract, so mobilization never imports workflow's model here (W-BE-001)."""

    def __init__(self, payload, created_by, project_id=None):
        self.id = uuid.uuid4()
        self.payload = payload
        self.created_by = created_by
        self.project_id = project_id
        self.community_id = None


def _payload(dip_id, **overrides):
    payload = {
        "dip": str(dip_id),
        "day_date": "2026-10-05",
        "settlement_name": "Unguwar Rimi",
        "distance_from_meeting_point": "3 km",
        "estimated_travel_time": "45 minutes",
        "transport": "motorcycle",
        "scattered_households": "yes",
        "scattered_household_heads": [{"head_name": "Malam Sani"}, {"head_name": " "}, {"head_name": "Hajiya Amina"}],
        "high_risk": "no",
        "start_point": "Blue mosque",
        "end_point": "Primary school",
        "important_places": [{"type": "market", "details": "Tuesday market"}, {"details": "no type — dropped"}],
        "households_planned": 40,
        "vials_given": 12,
    }
    payload.update(overrides)
    return payload


# --- Materializer ----------------------------------------------------------- #
def test_approved_day_plan_becomes_a_day_on_its_header():
    user = _planner()
    dip, _ward, project = _header(user)
    before = dip.updated_at

    materialize_day_plan(_FakeSubmission(_payload(dip.id), user, project_id=project.id))

    day = DIPDayPlan.objects.get(dip=dip)
    assert str(day.day_date) == "2026-10-05"
    assert day.settlement_name == "Unguwar Rimi"
    assert day.transport == "motorcycle"
    assert day.scattered_households is True
    # Cards become the planner's plain list of names; blanks are not names.
    assert day.scattered_household_heads == ["Malam Sani", "Hajiya Amina"]
    assert day.high_risk is False
    assert day.important_places == [{"type": "market", "details": "Tuesday market"}]
    assert day.households_planned == 40 and day.vials_given == 12 and day.safety_boxes == 0
    assert day.from_field

    # The header moved on the delta cursor, so both inbox streams mention it.
    dip.refresh_from_db()
    assert dip.updated_at > before
    detail = DIPService.get_dip(user, dip.id)["data"]
    assert detail["days"][0]["source"] == "field"
    assert detail["days"][0]["source_submission_id"]


def test_materializer_is_idempotent_on_replay():
    user = _planner()
    dip, _ward, _project = _header(user)
    submission = _FakeSubmission(_payload(dip.id), user)
    materialize_day_plan(submission)
    materialize_day_plan(submission)
    assert DIPDayPlan.objects.filter(dip=dip).count() == 1


def test_unknown_header_is_logged_not_materialized():
    user = _planner()
    materialize_day_plan(_FakeSubmission(_payload(uuid.uuid4()), user))
    assert DIPDayPlan.objects.count() == 0


# --- The planner leaves field days alone ------------------------------------ #
def test_planner_replace_all_keeps_field_captured_days():
    user = _planner()
    dip, _ward, _project = _header(user)
    materialize_day_plan(_FakeSubmission(_payload(dip.id), user))
    field_day = DIPDayPlan.objects.get(dip=dip)

    # The client posts back every day it was shown — the field day included, with
    # its source marker — plus a new web day.
    shown = DIPService.get_dip(user, dip.id)["data"]["days"]
    res = DIPService.save_days(user, dip.id, shown + [{"day_date": "2026-10-06", "assigned_to": str(user.id), "settlement_name": "Kofar Mata"}])
    assert res["success"], res

    days = list(DIPDayPlan.objects.filter(dip=dip).order_by("day_date"))
    assert [str(d.day_date) for d in days] == ["2026-10-05", "2026-10-06"]
    assert days[0].id == field_day.id  # the same row, not a web copy of it
    assert not days[1].from_field

    # Saving again with only the web day replaces the web day and keeps the field one.
    res = DIPService.save_days(user, dip.id, [{"day_date": "2026-10-07", "assigned_to": str(user.id), "settlement_name": "Zango"}])
    assert res["success"]
    assert sorted(str(d.day_date) for d in DIPDayPlan.objects.filter(dip=dip)) == ["2026-10-05", "2026-10-07"]
    assert DIPDayPlan.objects.filter(id=field_day.id).exists()


# --- Ingest guard ----------------------------------------------------------- #
def test_ingest_refuses_an_unknown_header():
    user = _planner()
    res = ingest_day_plan(_FakeSubmission(_payload(uuid.uuid4()), user))
    assert not res["success"]
    assert res["data"]["errors"][0]["code"] == CODE_DIP_NOT_FOUND


def test_ingest_refuses_a_header_outside_the_capturer_scope():
    user = _planner()
    dip, _ward, _project = _header(user)
    outsider = UserFactory()
    assign_geo_scope(outsider, ward_id=WardFactory().id)
    res = ingest_day_plan(_FakeSubmission(_payload(dip.id), outsider))
    assert not res["success"]
    assert res["error_code"] == "FORBIDDEN"

    insider = UserFactory()
    assign_geo_scope(insider, ward_id=dip.ward_id)
    assert ingest_day_plan(_FakeSubmission(_payload(dip.id), insider))["success"]


def test_one_date_carries_a_day_per_field_user_but_not_two_from_one_user():
    """Under one header every field user has their own day plans, so a date is
    shared between people and with the planner's own row — what one person cannot
    do is file the same date twice."""
    user = _planner()
    dip, ward, _project = _header(user)
    DIPService.save_days(user, dip.id, [{"day_date": "2026-10-05", "assigned_to": str(user.id), "settlement_name": "Planned on the web for the team"}])

    amina, sani = UserFactory(first_name="Amina", last_name="Yusuf"), UserFactory(first_name="Sani", last_name="Bello")
    for member in (amina, sani):
        assign_geo_scope(member, ward_id=ward.id)

    # The planner's day on that date blocks nobody; two people file the same date.
    first = _FakeSubmission(_payload(dip.id, settlement_name="Amina's route"), amina)
    assert ingest_day_plan(first)["success"]
    materialize_day_plan(first)
    second = _FakeSubmission(_payload(dip.id, settlement_name="Sani's route"), sani)
    assert ingest_day_plan(second)["success"]
    materialize_day_plan(second)
    days = DIPService.get_dip(user, dip.id)["data"]["days"]
    assert [(d["day_date"], d["source"], (d["captured_by"] or {}).get("name")) for d in days] == [
        ("2026-10-05", "web", user.get_full_name()),  # the planner assigned it to themselves
        ("2026-10-05", "field", "Amina Yusuf"),
        ("2026-10-05", "field", "Sani Bello"),
    ]

    # Amina filing 2026-10-05 again is refused — on that field, with the reason.
    res = ingest_day_plan(_FakeSubmission(_payload(dip.id), amina))
    assert not res["success"]
    assert res["data"]["errors"][0]["code"] == CODE_DIP_DAY_DATE_TAKEN
    assert res["data"]["errors"][0]["path"] == "day_date"
    assert "You already filed" in res["message"]
    # …another date is fine, and her own replay is never "taken".
    assert ingest_day_plan(_FakeSubmission(_payload(dip.id, day_date="2026-10-06"), amina))["success"]
    assert ingest_day_plan(first)["success"]


# --- Validator + anchors ----------------------------------------------------- #
def test_heads_are_only_listed_for_a_scattered_settlement():
    violations = check_day_plan(_payload(uuid.uuid4(), scattered_households="no"))
    assert [v["code"] for v in violations] == [CODE_HEADS_WITHOUT_SCATTERED]
    assert check_day_plan(_payload(uuid.uuid4(), scattered_households="yes")) == []
    assert check_day_plan(_payload(uuid.uuid4(), scattered_households="no", scattered_household_heads=[])) == []


def test_project_anchor_comes_from_the_header():
    user = _planner()
    dip, _ward, project = _header(user)
    assert resolve_day_plan_anchors({"dip": str(dip.id)}) == {"project": str(project.id)}
    assert resolve_day_plan_anchors({"dip": str(uuid.uuid4())}) == {}
    assert resolve_day_plan_anchors({}) == {}


def test_reviewer_sees_the_header_named_by_round_team_and_ward():
    user = _planner()
    dip, ward, _project = _header(user, team_code="T-09")
    assert dip_labels([str(dip.id)]) == {str(dip.id): f"IPD 2026 · T-09 · {ward.name_en}"}
    assert dip_labels([]) == {}


# --- dip_plans header stream ------------------------------------------------- #
def test_header_stream_carries_every_status_but_no_content():
    user = _planner()
    dip, ward, project = _header(user)
    DIPService.save_days(user, dip.id, [{"day_date": "2026-10-05", "assigned_to": str(user.id), "settlement_name": "Secret settlement"}])

    viewer = UserFactory()
    items = DIPService.plans_inbox_payload(viewer)
    assert [i["id"] for i in items] == [str(dip.id)]
    header = items[0]
    assert header["kind"] == "dip_plan"
    assert header["status"] == DIPStatus.DRAFT
    assert header["project"] == str(project.id)
    assert header["ward"] == ward.name_en and header["lga"] == ward.lga.name_en
    assert header["day_count"] == 1
    assert "days" not in header and "places" not in header and "Secret settlement" not in str(header)

    # The approved-only schedule stream still says nothing about a draft plan.
    assert DIPService.inbox_payload(viewer) == []


def test_header_stream_is_geo_scoped_and_moves_on_the_cursor():
    from common.cursors import decode_cursor, encode_cursor

    user = _planner()
    dip, ward, _project = _header(user)
    outsider = UserFactory()
    assign_geo_scope(outsider, state_id=WardFactory().lga.state_id)
    assert DIPService.plans_inbox_payload(outsider) == []

    insider = UserFactory()
    assign_geo_scope(insider, state_id=ward.lga.state_id)
    first = DIPService.plans_inbox_payload(insider)
    assert len(first) == 1

    # Past the header's updated_at nothing replays…
    since_ts, since_id = decode_cursor(encode_cursor(dip.updated_at, str(dip.id)))
    assert DIPService.plans_inbox_payload(insider, since_ts=since_ts, since_id=since_id) == []
    # …until a field day lands on it, which bumps the plan back onto the stream.
    materialize_day_plan(_FakeSubmission(_payload(dip.id), user))
    again = DIPService.plans_inbox_payload(insider, since_ts=since_ts, since_id=since_id)
    assert [i["day_count"] for i in again] == [1]


def test_the_day_save_endpoint_does_not_turn_a_posted_back_field_day_into_a_web_copy():
    """Through the endpoint, not the service: the planner posts back every day it
    was shown, and the input serializer must let the field marker through or the
    guard in `save_days` never sees it (the dev-instance duplicate, 2026-09-17)."""
    from rest_framework.test import APIClient

    user = _planner()
    dip, _ward, _project = _header(user)
    materialize_day_plan(_FakeSubmission(_payload(dip.id), user))
    shown = DIPService.get_dip(user, dip.id)["data"]["days"]
    assert shown[0]["source"] == "field"

    client = APIClient()
    client.force_authenticate(user=user)
    res = client.put(f"/api/v1/dip/{dip.id}/days", {"days": shown + [{"day_date": "2026-10-06", "assigned_to": str(user.id), "settlement_name": "Kofar Mata"}]}, format="json")
    assert res.status_code == 200, res.content

    days = list(DIPDayPlan.objects.filter(dip=dip).order_by("day_date"))
    assert [(str(d.day_date), d.from_field) for d in days] == [("2026-10-05", True), ("2026-10-06", False)]
    # Saving again, unchanged, still leaves exactly those two.
    res = client.put(f"/api/v1/dip/{dip.id}/days", {"days": DIPService.get_dip(user, dip.id)["data"]["days"]}, format="json")
    assert res.status_code == 200
    assert DIPDayPlan.objects.filter(dip=dip).count() == 2


# --- Every day belongs to a field user (W-MOB13-070) ------------------------- #
def test_a_web_day_must_name_a_member_of_the_plan_project():
    """A day nobody owns is a day no handset shows (mobile phase 25 filters My
    Schedule to the owner), so the planner is not allowed to leave it blank — and
    the person named has to be on the plan's project, which is exactly the list
    `assignees` offers."""
    user = _planner()
    dip, _ward, project = _header(user)

    res = DIPService.save_days(user, dip.id, [{"day_date": "2026-10-05", "settlement_name": "Nobody's"}])
    assert res["error_code"] == "VALIDATION_ERROR"
    assert [(e["row"], e["field"]) for e in res["data"]["errors"]] == [(0, "assigned_to")]

    outsider = UserFactory(first_name="Not", last_name="Here")  # exists, but not on this project
    res = DIPService.save_days(user, dip.id, [{"day_date": "2026-10-05", "assigned_to": str(outsider.id), "settlement_name": "x"}])
    assert res["error_code"] == "VALIDATION_ERROR"
    assert "not assigned to this plan's project" in res["data"]["errors"][0]["message"]

    amina = UserFactory(first_name="Amina", last_name="Yusuf")
    assign_to_project(amina, project.id)
    res = DIPService.save_days(user, dip.id, [{"day_date": "2026-10-05", "assigned_to": str(amina.id), "settlement_name": "Amina's"}])
    assert res["success"], res
    day = res["data"]["days"][0]
    assert day["assigned_to"] == {"id": str(amina.id), "name": "Amina Yusuf"}
    # The handset filters on `captured_by` (contract §7.15); it is the same person.
    assert day["captured_by"] == day["assigned_to"]


def test_one_person_cannot_be_given_the_same_date_twice_on_one_plan():
    user = _planner()
    dip, _ward, project = _header(user)
    amina = UserFactory(first_name="Amina", last_name="Yusuf")
    sani = UserFactory(first_name="Sani", last_name="Bello")
    for member in (amina, sani):
        assign_to_project(member, project.id)

    # Two people on one date is the design; one person twice on one date is a slip.
    ok = DIPService.save_days(user, dip.id, [
        {"day_date": "2026-10-05", "assigned_to": str(amina.id), "settlement_name": "A"},
        {"day_date": "2026-10-05", "assigned_to": str(sani.id), "settlement_name": "B"},
    ])
    assert ok["success"], ok
    dup = DIPService.save_days(user, dip.id, [
        {"day_date": "2026-10-05", "assigned_to": str(amina.id), "settlement_name": "A"},
        {"day_date": "2026-10-05", "assigned_to": str(amina.id), "settlement_name": "A again"},
    ])
    assert dup["error_code"] == "VALIDATION_ERROR"
    assert [(e["row"], e["field"]) for e in dup["data"]["errors"]] == [(1, "assigned_to")]


def test_assignees_are_the_active_members_of_the_plan_project():
    user = _planner()
    dip, _ward, project = _header(user)
    amina = UserFactory(first_name="Amina", last_name="Yusuf")
    gone = UserFactory(first_name="Gone", last_name="Away", is_active=False)
    elsewhere = UserFactory(first_name="Other", last_name="Project")
    assign_to_project(amina, project.id)
    assign_to_project(gone, project.id)
    assign_to_project(elsewhere, ProjectFactory().id)

    res = DIPService.assignees(user, dip.id)
    assert res["success"]
    assert sorted(m["name"] for m in res["data"]) == sorted(["Amina Yusuf", user.get_full_name()])
    # Same permission gate as editing the plan.
    assert DIPService.assignees(UserFactory(), dip.id)["error_code"] == "FORBIDDEN"


def test_a_field_day_belongs_to_its_filer_and_a_legacy_unowned_day_blocks_submit():
    user = _planner()
    dip, ward, _project = _header(user)
    amina = UserFactory(first_name="Amina", last_name="Yusuf")
    assign_geo_scope(amina, ward_id=ward.id)
    materialize_day_plan(_FakeSubmission(_payload(dip.id), amina))
    field_day = DIPDayPlan.objects.get(dip=dip)
    assert field_day.assigned_to == amina and field_day.owner == amina

    # A row from before the column (the migration leaves web days null): the plan
    # cannot go forward with it, and the message says what to do.
    DIPDayPlan.objects.create(dip=dip, day_date="2026-10-06", settlement_name="Old", created_by=user)
    res = DIPService.submit(user, dip.id)
    assert res["error_code"] == "VALIDATION_ERROR"
    assert "no field user assigned" in res["message"]
    DIPDayPlan.objects.filter(dip=dip, assigned_to__isnull=True).update(assigned_to=user)
    assert DIPService.submit(user, dip.id)["success"]


# --- Assignment stays editable after sign-off (W-MOB13-070) ------------------ #
def _approved_plan_with_an_unassigned_day(user, project=None):
    """An APPROVED plan carrying a day that belongs to nobody — the state migration
    `0018` leaves behind and the one `save_days` can no longer reach.

    Built by writing the row directly, because that is how it exists in the wild:
    the day predates the column, the plan was signed off long before, and every
    path that would have asked for an owner has already run.
    """
    dip, _ward, project = _header(user, project=project)
    amina = UserFactory(first_name="Amina", last_name="Yusuf")
    assign_to_project(amina, project.id)
    DIPService.save_days(user, dip.id, [{"day_date": "2026-10-05", "assigned_to": str(user.id), "settlement_name": "Assigned"}])
    DIPService.submit(user, dip.id)
    DIPService.approve(user, dip.id, SignOffRole.TEAM_SUPERVISOR)
    dip.refresh_from_db()
    assert dip.status == DIPStatus.APPROVED
    orphan = DIPDayPlan.objects.create(dip=dip, day_date="2026-10-06", settlement_name="Nobody's", created_by=user)
    return dip, orphan, amina, project


def test_an_approved_plans_day_can_be_assigned_though_its_day_list_cannot_be_saved():
    """The gap this closes. `save_days` is DRAFT-only and the inbox carries only
    APPROVED plans, so a day left unassigned by migration `0018` could never be
    given an owner — it sat in every handset's pull belonging to no one. Mobile now
    hides an unassigned day from everybody, which makes this the only way back."""
    user = _planner()
    dip, orphan, amina, _project = _approved_plan_with_an_unassigned_day(user)

    # The bulk editor still refuses, and should: a signed-off day list is not the
    # planner's to rewrite.
    assert DIPService.save_days(user, dip.id, [])["error_code"] == "VALIDATION_ERROR"

    res = DIPService.assign_day(user, dip.id, orphan.id, str(amina.id))
    assert res["success"], res
    assert res["data"]["assigned_to"] == {"id": str(amina.id), "name": "Amina Yusuf"}
    # …and the handset alias moves with it, so a device on either side of §7.17 agrees.
    assert res["data"]["captured_by"] == res["data"]["assigned_to"]
    orphan.refresh_from_db()
    assert orphan.assigned_to == amina


def test_assigning_a_day_moves_the_plan_cursor_so_handsets_are_told():
    """`updated_at` on the *plan* is the delta key of both inbox streams. Without
    the bump the row would be correct on the server and stale on every device that
    had already pulled the plan — the day would stay invisible."""
    user = _planner()
    dip, orphan, amina, _project = _approved_plan_with_an_unassigned_day(user)
    before = DIPlan.objects.get(id=dip.id).updated_at

    assert DIPService.assign_day(user, dip.id, orphan.id, str(amina.id))["success"]
    assert DIPlan.objects.get(id=dip.id).updated_at > before

    items = DIPService.inbox_payload(user)
    day = next(d for d in items[0]["days"] if d["id"] == str(orphan.id))
    assert day["assigned_to"]["id"] == str(amina.id)


def test_assignment_refuses_an_outsider_a_double_booking_and_a_field_day():
    user = _planner()
    dip, orphan, amina, project = _approved_plan_with_an_unassigned_day(user)

    outsider = UserFactory(first_name="Not", last_name="Here")
    res = DIPService.assign_day(user, dip.id, orphan.id, str(outsider.id))
    assert res["error_code"] == "VALIDATION_ERROR" and "not assigned to this plan's project" in res["message"]

    # `user` already holds 2026-10-05; the orphan is 2026-10-06, so give it the same
    # date first and then try to hand it to the person who already has that day.
    DIPDayPlan.objects.filter(id=orphan.id).update(day_date="2026-10-05")
    res = DIPService.assign_day(user, dip.id, orphan.id, str(user.id))
    assert res["error_code"] == "VALIDATION_ERROR" and "already has a day on this date" in res["message"]
    orphan.refresh_from_db()
    assert orphan.assigned_to_id is None, "a refusal changes nothing"

    # A field-captured day belongs to whoever filed it; reassigning it would rewrite
    # the authorship of an approved capture.
    sani = UserFactory(first_name="Sani", last_name="Bello")
    assign_to_project(sani, project.id)
    field_day = DIPDayPlan.objects.create(dip=dip, day_date="2026-10-07", settlement_name="Filed", created_by=sani, assigned_to=sani, source_submission_id=uuid.uuid4())
    res = DIPService.assign_day(user, dip.id, field_day.id, str(amina.id))
    assert res["error_code"] == "VALIDATION_ERROR" and "belongs to the person who filed it" in res["message"]


def test_assignment_is_permission_and_scope_gated_and_audited():
    user = _planner()
    dip, orphan, amina, _project = _approved_plan_with_an_unassigned_day(user)

    assert DIPService.assign_day(UserFactory(), dip.id, orphan.id, str(amina.id))["error_code"] == "FORBIDDEN"
    # In scope, but not this plan's scope: a planner elsewhere cannot reach the day.
    elsewhere = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    assign_geo_scope(elsewhere, ward_id=WardFactory().id)
    assert DIPService.assign_day(elsewhere, dip.id, orphan.id, str(amina.id))["error_code"] == "NOT_FOUND"

    assert DIPService.assign_day(user, dip.id, orphan.id, str(amina.id))["success"]
    assert AuditService.exists(entity_type="mobilization.DIPDayPlan", entity_id=orphan.id, metadata__assigned_to=str(amina.id))


def test_the_api_exposes_the_assignment_patch():
    from rest_framework.test import APIClient

    user = _planner()
    dip, orphan, amina, _project = _approved_plan_with_an_unassigned_day(user)
    client = APIClient()
    client.force_authenticate(user=user)

    res = client.patch(f"/api/v1/dip/{dip.id}/days/{orphan.id}/assignment", {"assigned_to": str(amina.id)}, format="json")
    assert res.status_code == 200, res.data
    orphan.refresh_from_db()
    assert orphan.assigned_to == amina


def test_the_repair_command_reports_orphans_and_assigns_only_when_told_who():
    """The shell path for an instance that already has these rows. It never guesses:
    with no `--to` it reports, because the one thing migration `0018` was right about
    is that nobody here knows whose day it was."""
    import io

    from django.core.management import CommandError, call_command

    user = _planner()
    user.is_superuser = True
    user.save(update_fields=["is_superuser"])
    dip, orphan, amina, _project = _approved_plan_with_an_unassigned_day(user)

    out = io.StringIO()
    call_command("dip_day_assignments", "--approved-only", stdout=out)
    report = out.getvalue()
    assert str(orphan.id) in report and "belong to nobody" in report
    assert amina.email in report, "the report offers the people the day can go to"
    orphan.refresh_from_db()
    assert orphan.assigned_to_id is None, "a report changes nothing"

    # It refuses to fan out across plans even when asked to assign.
    with pytest.raises(CommandError, match="does not assign in bulk"):
        call_command("dip_day_assignments", "--to", amina.email, stdout=io.StringIO())

    call_command("dip_day_assignments", "--day", str(orphan.id), "--to", amina.email, stdout=io.StringIO())
    orphan.refresh_from_db()
    assert orphan.assigned_to == amina
