"""
The payee → attendee matcher on its own (W-REP-013) — a pure function, tested purely.

`test_payment_field_leg` proves the routes a filed sheet takes; this proves the rule
those routes turn on, at the edges that are easy to get wrong and expensive to get
wrong: a shared name, a missing phone, one attendee standing behind two rows.
"""

from reporting.enums import PAYEE_AMBIGUOUS_NAME, PAYEE_DUPLICATE_ATTENDEE, PAYEE_NOT_ON_ATTENDANCE, PAYEES_EXCEED_ATTENDEES
from reporting.payment_matching import METHOD_NAME, METHOD_NAME_PHONE, match_payees, unmatched_detail


def _a(id_, name, phone=""):
    return {"id": id_, "full_name": name, "phone": phone}


def _p(name, phone=""):
    return {"full_name": name, "phone": phone}


def test_a_clean_subset_matches_with_no_errors():
    result = match_payees([_p("Aisha Bello", "08031234567")], [_a("a1", "Aisha Bello", "08031234567"), _a("a2", "Musa Yusuf", "08039876543")])

    assert result["errors"] == []
    assert result["rows"] == [{"index": 0, "attendee_id": "a1", "method": METHOD_NAME_PHONE}]
    assert result["counts"] == {"payees": 1, "attendees": 2, "matched": 1}


def test_names_are_compared_after_case_and_whitespace_are_collapsed():
    """Two workers typing "Community  Dialogue" and "community dialogue" mean one
    thing, and so do two spellings of a person's name."""
    result = match_payees([_p("  aisha   BELLO ")], [_a("a1", "Aisha Bello")])

    assert result["errors"] == []
    assert result["rows"][0]["method"] == METHOD_NAME


def test_a_phone_decides_between_two_people_sharing_a_name():
    attendees = [_a("a1", "Musa Yusuf", "08039876543"), _a("a2", "Musa Yusuf", "08037778888")]

    result = match_payees([_p("Musa Yusuf", "08037778888")], attendees)

    assert result["errors"] == []
    assert result["rows"][0] == {"index": 0, "attendee_id": "a2", "method": METHOD_NAME_PHONE}


def test_a_shared_name_with_no_phone_is_ambiguous_not_guessed():
    attendees = [_a("a1", "Musa Yusuf", "08039876543"), _a("a2", "Musa Yusuf", "08037778888")]

    result = match_payees([_p("Musa Yusuf")], attendees)

    assert [e["code"] for e in result["errors"]] == [PAYEE_AMBIGUOUS_NAME]
    assert result["errors"][0]["path"] == "payees/0/full_name"
    assert result["rows"][0]["attendee_id"] is None


def test_a_phone_that_matches_nobody_falls_back_to_a_unique_name():
    """A worker may write the household's number, or none at all; the sheet's phone
    is not the identity of record."""
    result = match_payees([_p("Aisha Bello", "08030000000")], [_a("a1", "Aisha Bello", "08031234567")])

    assert result["errors"] == []
    assert result["rows"][0]["method"] == METHOD_NAME


def test_a_name_nobody_carries_is_not_on_the_attendance():
    result = match_payees([_p("Ghost Payee")], [_a("a1", "Aisha Bello")])

    assert [e["code"] for e in result["errors"]] == [PAYEE_NOT_ON_ATTENDANCE]


def test_one_attendee_backs_at_most_one_payee_row():
    """Without claiming, the same person could be paid twice while the ceiling rule
    still passed."""
    result = match_payees([_p("Aisha Bello"), _p("Aisha Bello")], [_a("a1", "Aisha Bello"), _a("a2", "Musa Yusuf")])

    assert [e["code"] for e in result["errors"]] == [PAYEE_DUPLICATE_ATTENDEE]
    assert [r["attendee_id"] for r in result["rows"]] == ["a1", None]
    assert result["counts"]["matched"] == 1


def test_two_real_namesakes_can_both_be_paid_when_both_carry_phones():
    """The other side of claiming: two different people who share a name are two
    matches, not a duplicate."""
    attendees = [_a("a1", "Musa Yusuf", "08039876543"), _a("a2", "Musa Yusuf", "08037778888")]

    result = match_payees([_p("Musa Yusuf", "08039876543"), _p("Musa Yusuf", "08037778888")], attendees)

    assert result["errors"] == []
    assert [r["attendee_id"] for r in result["rows"]] == ["a1", "a2"]


def test_more_payees_than_attendees_is_refused_on_arithmetic_alone():
    result = match_payees([_p("Aisha Bello"), _p("Musa Yusuf")], [_a("a1", "Aisha Bello")])

    codes = [e["code"] for e in result["errors"]]
    assert PAYEES_EXCEED_ATTENDEES in codes
    assert result["errors"][0]["path"] == "payees"
    # A worker reads this sentence; "1 attendees" reads as a bug in the thing
    # telling them off.
    assert result["errors"][0]["message"] == "The payment sheet has 2 payees but the attendance sheet has 1 attendee."


def test_the_counts_in_that_message_are_pluralised_both_ways():
    one = match_payees([_p("Aisha Bello")], [])
    assert one["errors"][0]["message"] == "The payment sheet has 1 payee but the attendance sheet has 0 attendees."


def test_an_empty_attendance_matches_nobody():
    result = match_payees([_p("Aisha Bello")], [])

    assert PAYEES_EXCEED_ATTENDEES in {e["code"] for e in result["errors"]}


def test_no_payees_is_no_errors_and_no_rows():
    """Emptiness is `payment_checks`' business, not the matcher's — one rule, one
    place."""
    result = match_payees([], [_a("a1", "Aisha Bello")])

    assert result["errors"] == [] and result["rows"] == []


def test_unmatched_detail_names_the_people_finance_has_to_look_into():
    """The same facts as `errors`, addressed to the other audience: a path points at
    a card on a handset, a name and a position point at a person."""
    payees = [_p("Aisha Bello"), _p("Ghost Payee"), _p("")]
    result = match_payees(payees, [_a("a1", "Aisha Bello"), _a("a2", "Musa Yusuf"), _a("a3", "Hauwa Sani")])

    detail = unmatched_detail(payees, result)

    assert [d["position"] for d in detail] == [2, 3]
    assert detail[0] == {"position": 2, "full_name": "Ghost Payee", "code": PAYEE_NOT_ON_ATTENDANCE, "message": detail[0]["message"]}
    assert "Ghost Payee" in detail[0]["message"]
    # A nameless row is still reported, by its position.
    assert detail[1]["full_name"] == ""
