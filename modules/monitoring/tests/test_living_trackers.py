"""Living-tracker core: prefill, row-scoped updates, optimistic concurrency,
audit trail, editable-column bounds, MON-05 inline updates (W-MON-001/002, FR-W-060)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from mobilization.services import PlanService
from monitoring.services import DisseminationChecklistService, ImplementationTrackerService
from projects.tests.factories import make_community

pytestmark = pytest.mark.django_db


def _final_action_plan(editor, community, rows):
    return PlanService.save_plan(editor, community.id, "action", {"rows": rows}, finalize=True)


def test_create_seeds_rows_from_approved_action_plan():
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    # expected_outcome is present on the MOB-08 row: it must NOT leak into the
    # tracker's activity_description (that column has no MOB-08 counterpart).
    _final_action_plan(
        editor,
        community,
        [{"activity": "Vaccinate under-5s", "objective": "Full coverage", "status": "planned", "mov": "Register", "responsible_person_team": "Team A", "expected_outcome": "95% coverage achieved"}],
    )

    # Finalizing already created the tracker (`plan.approved`), so Create is
    # the idempotent read of it — the seeding below is the approval's, not the button's.
    res = ImplementationTrackerService.create(editor, community.id)
    assert res["success"] and res["message"] == "Implementation tracker already exists."
    rows = res["data"]["rows"]
    assert len(rows) == 1
    row = rows[0]
    # Genuine MOB-08 counterparts seed:
    assert row["activity"] == "Vaccinate under-5s"
    assert row["objective"] == "Full coverage"
    assert row["responsible"] == "Team A"
    assert row["mov"] == "Register"
    assert row["status"] == "planned"
    assert row["row_version"] == 1
    assert row["source_link"]["tool"] == "mob08_action"
    # Columns MOB-08 lacks seed blank-but-editable — no expected_outcome leak:
    assert row["activity_description"] == ""
    assert row["start_date"] == "" and row["end_date"] == ""
    assert row["frequency_of_reporting"] == ""


def test_create_is_idempotent_and_prefill_is_approved_only():
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    # A DRAFT plan must NOT feed prefill (review-gate rule §7.5).
    PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Draft only"}]}, finalize=False)

    first = ImplementationTrackerService.create(editor, community.id)
    assert first["data"]["rows"] == []  # draft plan did not seed
    again = ImplementationTrackerService.create(editor, community.id)
    assert again["data"]["id"] == first["data"]["id"]  # idempotent, no duplicate tracker


def test_row_patch_bumps_version_and_writes_audit_diff():
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    _final_action_plan(editor, community, [{"activity": "Vaccinate", "status": "planned"}])
    tracker = ImplementationTrackerService.create(editor, community.id)["data"]
    row = tracker["rows"][0]

    res = ImplementationTrackerService.patch_row(editor, community.id, row["row_id"], 1, {"status": "ongoing", "comments": "started"})
    assert res["success"]
    assert res["data"]["row"]["row_version"] == 2
    assert res["data"]["row"]["status"] == "ongoing"
    assert res["data"]["diff"]["status"] == {"from": "planned", "to": "ongoing"}

    # Newest first, and two entries now: the patch, and the row's arrival from the
    # Action Plan. Seeded rows used to have no history at all, so a row that came
    # from a plan looked like it appeared from nowhere in the provenance drawer.
    history = ImplementationTrackerService.row_history(editor, community.id, row["row_id"])["data"]
    assert len(history) == 2
    assert history[0]["row_version"] == 2
    assert sorted(history[0]["diff"].keys()) == ["comments", "status"]
    assert history[0]["source"] == "web"
    assert history[1]["source"] == "plan_seed"
    assert history[1]["diff"]["activity"] == {"from": None, "to": "Vaccinate"}


def test_stale_row_version_returns_current_row_and_does_not_mutate():
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    _final_action_plan(editor, community, [{"activity": "Vaccinate", "status": "planned"}])
    tracker = ImplementationTrackerService.create(editor, community.id)["data"]
    row = tracker["rows"][0]
    ImplementationTrackerService.patch_row(editor, community.id, row["row_id"], 1, {"status": "ongoing"})  # → v2

    stale = ImplementationTrackerService.patch_row(editor, community.id, row["row_id"], 1, {"status": "completed"})
    assert not stale["success"]
    assert stale["error_code"] == "STALE_ROW_VERSION"
    assert stale["data"]["current_row"]["row_version"] == 2
    assert stale["data"]["current_row"]["status"] == "ongoing"  # unchanged by the stale attempt


def test_patch_ignores_structural_and_unknown_columns():
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    _final_action_plan(editor, community, [{"activity": "Vaccinate", "status": "planned"}])
    tracker = ImplementationTrackerService.create(editor, community.id)["data"]
    row = tracker["rows"][0]

    res = ImplementationTrackerService.patch_row(editor, community.id, row["row_id"], 1, {"row_version": 99, "row_id": "hacked", "bogus": "x", "status": "completed"})
    updated = res["data"]["row"]
    assert updated["row_version"] == 2  # not the injected 99
    assert updated["row_id"] == row["row_id"]  # unchanged
    assert "bogus" not in updated
    assert updated["status"] == "completed"


def test_patch_requires_manage_monitoring():
    plain = UserFactory()
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    _final_action_plan(editor, community, [{"activity": "Vaccinate", "status": "planned"}])
    tracker = ImplementationTrackerService.create(editor, community.id)["data"]
    row = tracker["rows"][0]

    res = ImplementationTrackerService.patch_row(plain, community.id, row["row_id"], 1, {"status": "ongoing"})
    assert not res["success"]
    assert res["error_code"] == "FORBIDDEN"


def test_add_row_to_implementation_tracker():
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    _final_action_plan(editor, community, [{"activity": "Seeded", "status": "planned"}])
    ImplementationTrackerService.create(editor, community.id)

    res = ImplementationTrackerService.add_row(editor, community.id, {"activity": "Manually added activity", "start_date": "2026-08-01", "frequency_of_reporting": "Weekly", "bogus": "x"})
    assert res["success"]
    row = res["data"]["row"]
    assert row["activity"] == "Manually added activity"
    assert row["start_date"] == "2026-08-01"
    assert row["frequency_of_reporting"] == "Weekly"
    assert row["row_version"] == 1
    assert row["source_link"] is None  # manually added, not seeded
    assert "bogus" not in row  # non-editable keys filtered

    tracker = ImplementationTrackerService.get(editor, community.id)["data"]
    assert len(tracker["rows"]) == 2
    # the new row is patchable like any other
    patched = ImplementationTrackerService.patch_row(editor, community.id, row["row_id"], 1, {"status": "ongoing"})
    assert patched["success"] and patched["data"]["row"]["status"] == "ongoing"


def test_add_row_to_dissemination_checklist_makes_it_usable():
    editor = user_with_permissions(Permission.MANAGE_MONITORING)
    created = DisseminationChecklistService.create(editor, {"rows": []})
    checklist_id = created["data"]["id"]
    assert created["data"]["rows"] == []  # starts empty

    res = DisseminationChecklistService.add_row(
        editor,
        checklist_id,
        {"dissemination_activity": "Radio jingle", "priority": "high", "responsible": "Comms lead", "communication_method": "Radio", "status": "planned"},
    )
    assert res["success"]
    row = res["data"]["row"]
    assert row["dissemination_activity"] == "Radio jingle"
    assert row["priority"] == "high"
    assert row["communication_method"] == "Radio"
    checklists = DisseminationChecklistService.list(editor)["data"]
    assert len(checklists[0]["rows"]) == 1


def test_add_row_requires_manage_monitoring():
    plain = UserFactory()
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    _final_action_plan(editor, community, [{"activity": "Seeded", "status": "planned"}])
    ImplementationTrackerService.create(editor, community.id)
    res = ImplementationTrackerService.add_row(plain, community.id, {"activity": "X"})
    assert not res["success"] and res["error_code"] == "FORBIDDEN"


def test_dissemination_checklist_inline_update():
    editor = user_with_permissions(Permission.MANAGE_MONITORING)
    created = DisseminationChecklistService.create(editor, {"rows": []})
    checklist_id = created["data"]["id"]
    # Seed one row via ORM-shaped payload through create for realism.
    from monitoring.models import DisseminationChecklist
    from monitoring.rows import new_row

    obj = DisseminationChecklist.objects.get(id=checklist_id)
    obj.rows = [new_row(row_id=__import__("uuid").uuid4(), dissemination_activity="Radio jingle", status="planned")]
    obj.save(update_fields=["rows"])
    row_id = obj.rows[0]["row_id"]

    res = DisseminationChecklistService.patch_row(editor, checklist_id, row_id, 1, {"status": "completed", "comment": "aired"})
    assert res["success"]
    assert res["data"]["row"]["status"] == "completed"
    assert res["data"]["row"]["row_version"] == 2


def test_a_dissemination_checklist_can_be_deleted():
    """MON-05 is the one living record with no other way out.

    A checklist is created empty and org-scoped, so the ordinary mistakes are
    creating one against the wrong project or creating a second by accident —
    neither of which the row editor can undo.
    """
    from monitoring.models import DisseminationChecklist

    editor = user_with_permissions(Permission.MANAGE_MONITORING)
    keep = DisseminationChecklistService.create(editor, {"rows": []})["data"]["id"]
    drop = DisseminationChecklistService.create(editor, {"rows": []})["data"]["id"]

    result = DisseminationChecklistService.delete(editor, drop)

    assert result["success"], result
    assert not DisseminationChecklist.objects.filter(id=drop).exists()
    assert DisseminationChecklist.objects.filter(id=keep).exists()
    assert DisseminationChecklistService.delete(editor, drop)["error_code"] == "NOT_FOUND"


def test_deleting_a_checklist_keeps_the_trail_of_who_changed_what():
    """The record that work happened outlives the container it happened in.

    `TrackerRowChange` is keyed on the checklist's id as a soft reference, so a
    delete could quietly orphan or destroy it. It is kept on purpose, and the
    DELETE audit event names the checklist so those rows can still be read back
    to it.
    """
    from audit.services import AuditService, AuditVerb
    from monitoring.enums import TrackerKind
    from monitoring.models import TrackerRowChange

    editor = user_with_permissions(Permission.MANAGE_MONITORING)
    checklist_id = DisseminationChecklistService.create(editor, {"rows": []})["data"]["id"]
    added = DisseminationChecklistService.add_row(
        editor,
        checklist_id,
        {"dissemination_activity": "Town announcement", "priority": "high", "responsible": "Comms lead", "communication_method": "Town crier", "status": "planned"},
    )
    assert added["success"], added
    trail_before = TrackerRowChange.objects.filter(tracker_kind=TrackerKind.DISSEMINATION, tracker_id=checklist_id).count()
    assert trail_before > 0

    DisseminationChecklistService.delete(editor, checklist_id)

    assert TrackerRowChange.objects.filter(tracker_kind=TrackerKind.DISSEMINATION, tracker_id=checklist_id).count() == trail_before
    events = AuditService.search(filters={"entity_type": "monitoring.DisseminationChecklist", "entity_id": checklist_id, "verb": AuditVerb.DELETE})
    assert events["data"]["results"], "the delete must be on the audit trail — it is what reads the orphaned rows back to a checklist"
    assert events["data"]["results"][0]["metadata"]["rows"] == 1


def test_deleting_a_checklist_needs_the_monitoring_permission():
    editor = user_with_permissions(Permission.MANAGE_MONITORING)
    checklist_id = DisseminationChecklistService.create(editor, {"rows": []})["data"]["id"]

    assert DisseminationChecklistService.delete(UserFactory(), checklist_id)["error_code"] == "FORBIDDEN"


# --- row history: scoped, permission-free, and not a 500 (phase 31) --------- #


def _row_for_history(editor, community):
    _final_action_plan(editor, community, [{"activity": "Vaccinate under-5s", "status": "planned"}])
    tracker = ImplementationTrackerService.create(editor, community.id)["data"]
    return tracker["rows"][0]


def test_row_history_refuses_a_community_outside_the_callers_scope():
    """It checked `_authenticated` only, where every sibling checks scope — so a
    community uuid was an instance-wide read of who edited what (W-SYS-002). Phase 29
    swept 22 of these; this one survived because nothing on the web called it out of
    scope."""
    from identity.services import assign_geo_scope
    from refdata.tests.factories import WardFactory

    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    _row_for_history(editor, community)

    stranger = UserFactory()
    assign_geo_scope(stranger, state_id=WardFactory().lga.state_id)

    res = ImplementationTrackerService.row_history(stranger, community.id)

    assert res["success"] is False
    assert res["error_code"] == "NOT_FOUND"  # never "forbidden", which would leak existence
    assert res.get("data") is None


def test_transition_row_history_is_scoped_too():
    from identity.services import assign_geo_scope
    from monitoring.services import TransitionTrackerService
    from refdata.tests.factories import WardFactory

    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    PlanService.save_plan(editor, community.id, "transition", {"rows": [{"activity": "Hand over", "status": "planned"}]}, finalize=True)
    TransitionTrackerService.create(editor, community.id)

    stranger = UserFactory()
    assign_geo_scope(stranger, state_id=WardFactory().lga.state_id)

    assert TransitionTrackerService.row_history(stranger, community.id)["error_code"] == "NOT_FOUND"


def test_row_history_needs_no_monitoring_permission_because_a_device_reads_it():
    """Deliberately permission-free: the handset's history sheet reads this, and a
    Field Worker holds no permissions at all. Scope is the honest line — the same one
    `inbox_payload` filters on, so the symmetry holds in the read direction too. Pinned
    so a later hardening pass cannot quietly add `MANAGE_MONITORING`."""
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    row = _row_for_history(editor, community)

    worker = UserFactory()  # no permissions, and no geo assignment = instance-wide scope

    res = ImplementationTrackerService.row_history(worker, community.id, row["row_id"])

    assert res["success"] is True
    assert res["data"], "the seeded row should already have a history entry"


def test_a_malformed_row_id_is_not_a_500():
    """`TrackerRowChange.row_id` is a UUIDField and `?row_id=` is a bare query
    parameter, so a junk value raised out of the queryset with no DRF exception handler
    to catch it. It matters now because the handset is about to start calling this."""
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    _row_for_history(editor, community)

    res = ImplementationTrackerService.row_history(editor, community.id, "not-a-uuid")

    assert res["success"] is False
    assert res["error_code"] == "VALIDATION_ERROR"


# --- by-id reads are scoped too (phase 32, W-SYS-002) ---------------------- #


def test_get_visit_refuses_a_community_outside_the_callers_scope():
    """The list beside it was scoped and this was not — the phase-29 class again. A
    visit carries observations and named follow-ups, so an unscoped read by uuid is not
    a harmless one."""
    from identity.services import assign_geo_scope
    from monitoring.services import SupervisionVisitService
    from refdata.tests.factories import WardFactory

    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    visit = SupervisionVisitService.create(
        editor, community.id, {"visit_date": "2026-07-01", "focus_areas": [{"area": "mitigations", "status": "done"}]}
    )["data"]

    stranger = UserFactory()
    assign_geo_scope(stranger, state_id=WardFactory().lga.state_id)

    assert SupervisionVisitService.get_visit(stranger, visit["id"])["error_code"] == "NOT_FOUND"
    assert SupervisionVisitService.get_visit(editor, visit["id"])["success"] is True


def test_get_session_refuses_a_community_outside_the_callers_scope():
    """An attendance session carries names, sexes and phone numbers — `view_pii` gates
    the fields, not the row, so scope is what keeps the row itself private."""
    from identity.services import assign_geo_scope
    from monitoring.services import AttendanceService
    from refdata.tests.factories import WardFactory

    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    session = AttendanceService.create(
        editor, {"activity_title": "Community dialogue", "community": str(community.id), "attendees": [{"full_name": "A", "phone": "08030000000"}]}
    )["data"]

    stranger = UserFactory()
    assign_geo_scope(stranger, state_id=WardFactory().lga.state_id)

    assert AttendanceService.get_session(stranger, session["id"])["error_code"] == "NOT_FOUND"
    assert AttendanceService.get_session(editor, session["id"])["success"] is True


def test_a_supervision_visit_assessing_nothing_is_refused_on_the_web_door_too():
    """`register_validator` blocked this on the sync door and the web door ran nothing,
    so the two disagreed about what a visit is — and `_compliance_strip` then reports an
    empty visit as 0% compliance rather than as unassessed (M-MON02-010)."""
    from monitoring.services import SupervisionVisitService

    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()

    res = SupervisionVisitService.create(editor, community.id, {"visit_date": "2026-07-01", "focus_areas": []})

    assert res["success"] is False
    assert res["error_code"] == "VALIDATION_ERROR"
    assert res["data"]["errors"][0]["path"] == "focus_areas"
