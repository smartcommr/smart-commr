"""A closed option list and the code that reads it must agree (W-SYS-013).

Most vocabularies are genuinely editable: an admin adds a qualification, and it shows
up. A few are not, because server logic compares against their exact codes — and when
those disagree with the list, nothing raises. The answer is silently misfiled, scored
zero, or bucketed as "unspecified":

* `QuadrantService._MATRIX` maps influence×interest to a quadrant, and
  `derive` falls back to Q4 Monitor for anything it does not recognise — so a
  "medium" influence stakeholder is filed as Monitor, with no error anywhere.
* `scoring.SANITATION_DEFICIT` weights each sanitation status; a status with no
  weight contributes nothing to the deficit.
* Reporting and monitoring bucket GESI counts on the literal `male`/`female`;
  a third sex code lands in `unspecified` and undercounts.
* MOB-19's fixed ten-row grid is keyed on the sustainability areas, and
  `save_plan` refuses a row whose area it does not know.

`OptionList.closed` is what stops an admin adding to them. This is what stops the two
halves drifting apart anyway — the failure that has already happened twice in this
repo (D1's improved-water codes transcribed from prose, and the MOB-02 enum drift).

The assertion direction is deliberate: **every code the list can emit must be
understood by the server**. The reverse is not always true and should not be —
`IMPROVED_WATER_SOURCES` names six of the list's sources on purpose, and `spring` is
excluded for a documented reason.
"""

import pytest
from django.core.management import call_command

from mobilization import plan_schemas, scoring
from mobilization.enums import Level, Sex
from mobilization.services import QuadrantService
from refdata.services import option_item_codes

pytestmark = pytest.mark.django_db


def _codes(list_code):
    codes = option_item_codes([list_code]).get(list_code) or set()
    assert codes, f"option list '{list_code}' is not seeded — this pairing is stale"
    return codes


@pytest.fixture(autouse=True)
def _seeded():
    call_command("seed_option_lists")


def test_every_closed_list_is_actually_flagged_closed():
    """The flag is the enforcement; this is the list of what needs it.

    Stated explicitly rather than derived, so adding a vocabulary that server code
    switches on forces an edit here — which is the moment to ask whether it should be
    closed at all.
    """
    from refdata.services import OptionListService
    from identity.enums import Permission
    from identity.tests.factories import user_with_permissions

    expected = {
        "sustainability_areas",
        "influence_level",
        "interest_level",
        "sex",
        "priority_sectors",
        "water_sources",
        "sanitation_status",
        "school_status",
        "actionable",
        "facility_functionality",
        "water_reliability",
        "yes_no",
        # Phase 32: W-MOB19-010 names Yes/Partly/No and the donut gives each a meaning
        # through colour, so a fourth value has nowhere to go. Unlike the other status
        # vocabularies, which were made *total* instead of closed.
        "readiness_status",
    }
    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA)
    closed = {row["code"] for row in OptionListService.list_lists(admin)["data"] if row["closed"]}
    assert expected <= closed, f"these need OptionList.closed set in the fixture: {sorted(expected - closed)}"


def test_the_quadrant_matrix_understands_every_influence_and_interest_code():
    levels = set(Level.values)
    assert _codes("influence_level") <= levels
    assert _codes("interest_level") <= levels

    # …and the matrix has an entry for every pair it can now be handed, so nothing
    # reaches `derive`'s Q4 fallback by accident.
    for influence in _codes("influence_level"):
        for interest in _codes("interest_level"):
            assert (influence, interest) in QuadrantService._MATRIX, (influence, interest)


def test_gesi_counting_understands_every_sex_code():
    """A code outside these two is bucketed `unspecified` and silently undercounts."""
    assert _codes("sex") <= set(Sex.values)


def test_every_sanitation_status_has_a_deficit_weight():
    assert _codes("sanitation_status") <= set(scoring.SANITATION_DEFICIT)


#: The escape option every `allows_other_text` list carries. It is a real answer —
#: "a priority we have not listed" — and it deliberately maps to no canonical sector,
#: so it scores nothing. Excluded here rather than silently passing, so the exception
#: is visible; the spelling is inconsistent across lists (`others` vs `other`), which
#: is its own small wart.
_ESCAPE_CODES = {"others", "other"}


def test_every_priority_sector_maps_to_a_canonical_sector():
    for code in _codes("priority_sectors") - _ESCAPE_CODES:
        assert scoring.canonical_sector(code) in scoring.SECTORS, f"'{code}' scores 0.0 — it maps to no canonical sector"


def test_the_sustainability_grid_and_its_list_name_the_same_ten_areas():
    """Both directions here, because the grid is fixed at exactly ten rows.

    The seeded list disagreed with the invariant on five codes (`leadership_and_governance`
    for `leadership_governance`, and the same `_and_` pattern for funding, partnerships,
    monitoring and resource-management). Nothing read the list, so nothing broke — until
    the plan grid was pointed at it, at which point `save_plan` would have refused every
    row and the fixed grid would have shown a permanent "—".
    """
    assert _codes("sustainability_areas") == set(plan_schemas.SUSTAINABILITY_AREA_CODES)


def test_the_yes_no_family_still_answers_yes_and_no():
    """`scoring._availability` / `_problem` and `ProblemAnalysis` compare these literals.

    `resource_availability` deliberately is *not* here: it emits `available`/`need` and
    nothing in the server compares its codes, so it stays an ordinary editable list.
    (A design review listed it as invariant-bearing, pointing at a `== "yes"` in the
    resource materializer — but that line reads mob07's `available` field, which is an
    unbound `yes_no` widget, not this list.)
    """
    for list_code in ("yes_no", "actionable"):
        assert {"yes", "no"} <= _codes(list_code), list_code


def test_the_functionality_and_reliability_codes_are_the_ones_scoring_looks_for():
    """`_functional` and `_reliability` each test one literal, so the *negative* code
    has to be spelled exactly right — a rename would silently score every facility as
    working and every water supply as reliable."""
    assert "non_functional" in _codes("facility_functionality")
    assert "unreliable" in _codes("water_reliability")

    # And `_school_status` divides by the codes it was given, so every school status
    # must be classifiable as functional or not.
    assert scoring.SCHOOL_FUNCTIONAL_STATUSES <= _codes("school_status")


def test_the_improved_water_sources_are_codes_the_list_can_emit():
    """The D1 direction: a constant naming a code the list never produces is dead.

    Three of these were once `piped`, `sachet` and `bottled` — spellings transcribed
    from the SRD's prose. Communities on those supplies scored a full water deficit
    however good their water was.
    """
    assert scoring.IMPROVED_WATER_SOURCES <= _codes("water_sources")


def test_the_functional_school_statuses_are_codes_the_list_can_emit():
    assert scoring.SCHOOL_FUNCTIONAL_STATUSES <= _codes("school_status")


def test_a_closed_list_refuses_an_addition():
    from identity.enums import Permission
    from identity.tests.factories import user_with_permissions
    from refdata.services import OptionListService

    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA)
    listed = next(row for row in OptionListService.list_lists(admin)["data"] if row["code"] == "influence_level")

    result = OptionListService.add_item(admin, listed["id"], {"code": "medium", "label_en": "Medium"})

    assert result["success"] is False
    assert result["error_code"] == "FORBIDDEN"


def test_an_open_list_still_accepts_one():
    from identity.enums import Permission
    from identity.tests.factories import user_with_permissions
    from refdata.services import OptionListService

    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA)
    listed = next(row for row in OptionListService.list_lists(admin)["data"] if row["code"] == "engagement_strategy")

    assert OptionListService.add_item(admin, listed["id"], {"code": "town_criers", "label_en": "Town criers"})["success"] is True


# --- legacy spellings ------------------------------------------------------- #


def test_the_legacy_code_spellings_still_validate_but_are_never_offered():
    """One vocabulary, transcribed three times — the frontend, `enums.py` and
    `plan_schemas.py` each had their own spelling of `communication_channels` and two
    others. refdata owns the codes now, so the legacy spellings live on as **retired**
    items: they validate, and they resolve a label for the rows that already store
    them, but no picker offers them.

    Both halves matter. Drop the rows and every stored `sms` becomes an invalid cell
    in a grid that autosaves; leave them active and the admin UI offers two spellings
    of the same thing.
    """
    from refdata.services import option_labels

    legacy = {
        "communication_channels": ["sms", "phone_call", "community_meeting", "religious_leader", "traditional_leader", "door_to_door"],
        "engagement_strategy": ["awareness", "media"],
        "advocacy_stakeholder_type": ["donor"],
    }
    for list_code, codes in legacy.items():
        known = _codes(list_code)
        labels = option_labels([list_code])[list_code]
        for code in codes:
            assert code in known, f"{list_code}.{code} would fail validation for every row that stores it"
            assert labels.get(code), f"{list_code}.{code} would export as a raw slug"


def test_a_retired_code_is_absent_from_what_a_picker_would_show():
    """`OptionListSerializer` ships every item with its `active` flag; the pickers
    filter on it. So the aliases above must be inactive, or the admin UI and every
    dropdown would offer two spellings of one option."""
    from identity.enums import Permission
    from identity.tests.factories import user_with_permissions
    from refdata.services import OptionListService

    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA)
    listed = next(row for row in OptionListService.list_lists(admin)["data"] if row["code"] == "communication_channels")
    offered = {item["code"] for item in listed["items"] if item["active"]}

    assert "sms" not in offered
    assert "sms_text_messages" in offered
