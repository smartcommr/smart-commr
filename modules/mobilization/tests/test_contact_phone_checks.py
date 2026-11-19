"""
A `contact` is a phone number, on both tools that collect one (W-MOB05-020, W-MOB04-010).

The SRD field table called MOB-05's `contact` "phone + optional email" with the
phone NG-validated. Nothing ever offered the email and nothing ever validated the
phone: `render_blocks` declares the field `type="phone", keyboard="phone"` — so a
handset shows a keypad — the web served a free text box, and every value on the
instance is a bare 11-digit number. The clause described a capability no surface
had. It was dropped on 2026-08-21 and the field is validated as what it is.

Enforced through `register_validator` rather than a schema `pattern`, because a
pattern needs a new mob05/mob04 version and this rule applies to the versions
already published just as much as to the next one.
"""

import pytest

from mobilization.services import (
    CODE_INFLUENCER_CONTACT_INVALID,
    CODE_STAKEHOLDER_CONTACT_INVALID,
    check_community_mapping,
    check_stakeholder,
)

pytestmark = pytest.mark.django_db


# --------------------------------------------------------------------------- #
# MOB-05 stakeholders
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("contact", ["08012345678", "07011111111", "09112345678"])
def test_a_real_number_passes(contact):
    assert check_stakeholder({"contact": contact}) == []


@pytest.mark.parametrize("payload", [{}, {"contact": ""}, {"contact": "   "}, {"contact": None}])
def test_an_absent_contact_passes_because_the_field_is_optional(payload):
    assert check_stakeholder(payload) == []


@pytest.mark.parametrize(
    "contact",
    ["0801234567a", "call the palace", "0801-234-5678", "+2348012345678", "0801234567", "someone@example.org"],
)
def test_anything_that_is_not_a_number_is_refused(contact):
    violations = check_stakeholder({"contact": contact})

    assert [v["code"] for v in violations] == [CODE_STAKEHOLDER_CONTACT_INVALID]
    assert violations[0]["path"] == "contact"


def test_an_email_is_refused_and_that_is_the_deliberate_part():
    """The clause this replaces promised an optional email. Nothing offered one,
    nothing stored one, and the field is a phone — so an email is now a plain
    error rather than a half-supported second meaning."""
    assert check_stakeholder({"contact": "chief@example.org"})[0]["code"] == CODE_STAKEHOLDER_CONTACT_INVALID


# --------------------------------------------------------------------------- #
# MOB-04 influencers — same field, reported per row
# --------------------------------------------------------------------------- #
def test_influencer_contacts_are_checked_per_row_and_named():
    payload = {
        "influencers": [
            {"name": "Alhaji Sani", "contact": "08012345678"},
            {"name": "Hajiya Amina", "contact": "0801234567x"},
            {"name": "Mallam Idris", "contact": ""},
            {"contact": "nope"},
        ]
    }

    violations = check_community_mapping(payload)

    # Only the two bad ones, each pointing at its own row so the device can put
    # the message on the card it belongs to.
    assert [v["path"] for v in violations] == ["influencers/1/contact", "influencers/3/contact"]
    assert all(v["code"] == CODE_INFLUENCER_CONTACT_INVALID for v in violations)
    # Named, because "influencer 2 is wrong" is not something a worker can act on.
    assert "Hajiya Amina" in violations[0]["message"]
    assert "influencer 4" in violations[1]["message"]


@pytest.mark.parametrize("payload", [{}, {"influencers": []}, {"influencers": None}, {"influencers": [{}]}])
def test_a_mapping_with_no_influencer_contacts_passes(payload):
    assert check_community_mapping(payload) == []


# --------------------------------------------------------------------------- #
# Registration — the mechanism every assertion above depends on
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "tool,fn",
    [("mob05_stakeholder", check_stakeholder), ("mob04_community", check_community_mapping)],
)
def test_the_checks_are_registered(tool, fn):
    from workflow.services import _VALIDATORS

    assert _VALIDATORS.get(tool) is fn
