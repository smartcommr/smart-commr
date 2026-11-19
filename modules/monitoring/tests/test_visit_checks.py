"""MON-02 / MON-04 cross-field rules (visit_checks) — pure, no database.

These are the two rules the published JSON Schema cannot state, so they are the two
that were silently absent. Each test says what the payload would have been accepted
as, because that is the defect: nothing errored, the record just meant something
other than what it looked like.
"""

from monitoring import visit_checks as vc


def _codes(violations):
    return [v["code"] for v in violations]


# --------------------------------------------------------------------------- #
# MON-02 — a visit must have assessed something
# --------------------------------------------------------------------------- #
def test_a_visit_with_no_focus_areas_at_all_is_refused():
    """`_normalize_focus_areas` fills a missing list out to 13 blank rows, so this
    used to materialize as a complete-looking visit whose compliance strip read
    {done: 0, not_done: 0, not_applicable: 0} — indistinguishable from a real visit
    where nothing was in place."""
    assert _codes(vc.check_supervision({"community": "c", "visit_date": "2026-07-01"})) == [vc.CODE_NO_AREA_ASSESSED]
    assert _codes(vc.check_supervision({"focus_areas": []})) == [vc.CODE_NO_AREA_ASSESSED]


def test_thirteen_untouched_areas_are_still_no_visit():
    """Why `minItems` could not have fixed this. The device pre-creates all 13 rows
    (`preset_items`) with `status: ""`, so a count is satisfied before the supervisor
    has answered anything."""
    grid = [{"area": f"area_{i}", "status": ""} for i in range(13)]
    assert _codes(vc.check_supervision({"focus_areas": grid})) == [vc.CODE_NO_AREA_ASSESSED]


def test_one_assessed_area_is_enough():
    for status in ("done", "not_done", "not_applicable"):
        grid = [{"area": "community_mobilization_process", "status": status}] + [{"area": f"area_{i}", "status": ""} for i in range(12)]
        assert vc.check_supervision({"focus_areas": grid}) == [], status


def test_the_violation_points_at_the_field_it_blames():
    # The device renders a blocker against the path, so it has to be the answerable one.
    assert vc.check_supervision({"focus_areas": []})[0]["path"] == "focus_areas"


# --------------------------------------------------------------------------- #
# MON-04 — an attendee is a name, and a phone given is a real one
# --------------------------------------------------------------------------- #
def test_a_nameless_attendee_is_refused():
    payload = {"activity_title": "Venue", "attendees": [{"full_name": "", "phone": "08031112222"}]}
    violations = vc.check_attendance(payload)
    assert _codes(violations) == [vc.CODE_ATTENDEE_NAME_REQUIRED]
    assert violations[0]["path"] == "attendees/0/full_name"
    # With no name to name them by, the message falls back to the card's own number.
    assert "#1" in violations[0]["message"]


def test_a_malformed_phone_is_refused_and_names_the_person():
    """`AttendanceRow.phone` declared `validate_ng_phone_number` and `objects.create`
    never ran it, so a 10-digit number arrived and stayed."""
    payload = {"attendees": [{"full_name": "Zainab Ali", "phone": "0803111222"}]}
    violations = vc.check_attendance(payload)
    assert _codes(violations) == [vc.CODE_ATTENDEE_PHONE_INVALID]
    assert violations[0]["path"] == "attendees/0/phone"
    assert "Zainab Ali" in violations[0]["message"]


def test_a_blank_phone_is_fine_but_a_present_one_must_be_valid():
    assert vc.check_attendance({"attendees": [{"full_name": "Zainab Ali"}]}) == []
    assert vc.check_attendance({"attendees": [{"full_name": "Zainab Ali", "phone": ""}]}) == []
    assert vc.check_attendance({"attendees": [{"full_name": "Zainab Ali", "phone": "08031112222"}]}) == []


def test_violations_are_ordered_by_payload_position():
    # The device surfaces each one on its own card, so order is part of the contract.
    payload = {
        "attendees": [
            {"full_name": "Amina Bello", "phone": "08031112222"},
            {"full_name": "", "phone": "08031113333"},
            {"full_name": "Musa Sani", "phone": "12345"},
        ]
    }
    violations = vc.check_attendance(payload)
    assert [v["path"] for v in violations] == ["attendees/1/full_name", "attendees/2/phone"]


def test_no_attendees_is_not_this_rules_business():
    """A session header with no attendees yet is a draft concern, not a cross-field
    one — and MON-04 has no `minItems` on purpose, because a venue session is opened
    before anyone has signed."""
    assert vc.check_attendance({"activity_title": "Venue"}) == []
