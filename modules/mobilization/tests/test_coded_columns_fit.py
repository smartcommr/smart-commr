"""
A coded column must be able to hold the code the form is allowed to put in it.

This is the seam nothing watched. `forms_engine`'s rendering contract already
checks a bound option list against the `enum` its schema pins
(`test_bound_option_lists_name_the_same_codes_as_the_schema_pins`), and that is a
real guard — but it says nothing about the *column* the approved answer lands in,
which lives in a different module and is part of no document.

So `Stakeholder.age_category` sat at `varchar(8)` while the list bound to it
emitted `65_plus_years`, and the two only met on a production instance, at
approval, as a DataError inside the materializer: an HTTP 500 that left the
submission neither approved nor rejectable (2026-08-14). Every check the repo had
passed, because each was looking at one half.

The invariant is deliberately about *width*, not vocabulary — width is the half
that fails as a 500 rather than as a validation error a reviewer can read.
"""

import pytest
from django.core.management import call_command

from forms_engine.management.commands.seed_form_schemas import build_documents
from mobilization.models import MobilizerScreening, ResourceItem, Stakeholder
from refdata.services import OPTION_CODE_MAX_LENGTH, option_item_codes

pytestmark = pytest.mark.django_db

#: (model, column, option list the render block binds, tool the field belongs to).
#: Explicit rather than derived from the render blocks: the point is to state the
#: pairing a human intended, so a field that quietly loses its binding shows up as
#: an edit here rather than as a silently-skipped assertion.
BOUND_COLUMNS = [
    (Stakeholder, "age_category", "age_category", "mob05_stakeholder"),
    (Stakeholder, "sex", "sex", "mob05_stakeholder"),
    (Stakeholder, "influence_level", "influence_level", "mob05_stakeholder"),
    (Stakeholder, "interest_level", "interest_level", "mob05_stakeholder"),
    (MobilizerScreening, "experience_band", "experience_band", "mob02_screening"),
    (MobilizerScreening, "discipline", "disciplines", "mob02_screening"),
    # Found by sweeping the bindings against the materializers when the enums came
    # out, rather than by trusting this list — which is the lesson: an explicit list
    # states intent, and a sweep is what catches the ones nobody stated.
    (ResourceItem, "status", "resource_functional_status", "mob07_resource"),
]

IDS = [f"{model.__name__}.{column}" for model, column, _, _ in BOUND_COLUMNS]


def _width(model, column):
    return model._meta.get_field(column).max_length


def _pinned_enums(tool_code, field):
    """Every `enum` the published versions of `tool_code` pin for `field`.

    Per version, because a revision may narrow one: mob04 v2 rebound road access
    to yes/no while v1 kept its five codes, and both are published.
    """
    return {
        version: _find_property(document, field).get("enum")
        for (code, version), (_title, _category, document) in build_documents().items()
        if code == tool_code and _find_property(document, field) is not None
    }


def _find_property(node: dict, field: str):
    """The named property anywhere in a schema — nested scopes included.

    Most bindings are *not* top-level: `resources[].status`, `structures[].structure_type`
    and `attendees[].sex` all live under a repeatable group's `items.properties`, so a
    top-level lookup silently reports the pairing as stale and the assertion never runs.
    """
    if not isinstance(node, dict):
        return None
    properties = node.get("properties")
    if isinstance(properties, dict):
        if field in properties and isinstance(properties[field], dict):
            return properties[field]
        for sub in properties.values():
            found = _find_property(sub, field)
            if found is not None:
                return found
    items = node.get("items")
    if isinstance(items, dict):
        return _find_property(items, field)
    return None


@pytest.mark.parametrize(("model", "column", "list_code", "tool_code"), BOUND_COLUMNS, ids=IDS)
def test_every_code_the_bound_list_can_emit_fits_its_column(model, column, list_code, tool_code):
    call_command("seed_option_lists")

    codes = option_item_codes().get(list_code, set())
    assert codes, f"option list '{list_code}' is not seeded — the pairing above is stale"

    width = _width(model, column)
    too_long = sorted(c for c in codes if len(c) > width)

    assert not too_long, (
        f"{model.__name__}.{column} holds {width} characters, but the '{list_code}' list can emit "
        f"{too_long} — an approval would die as a DataError, not as a validation error."
    )


@pytest.mark.parametrize(("model", "column", "list_code", "tool_code"), BOUND_COLUMNS, ids=IDS)
def test_a_field_whose_schema_pins_nothing_is_sized_for_the_whole_vocabulary(model, column, list_code, tool_code):
    """An unpinned field's only authority is an editable list, so today's codes are not the ceiling.

    Where a schema pins an `enum`, `WorkflowService.create_submission` rejects
    anything outside it and the column never sees a surprise — that is why
    `experience_band` never failed the way `age_category` did, despite the same
    shape. Where it pins nothing, every string validates, an admin may add a
    longer code tomorrow (W-SYS-013), and the column is the only thing standing
    between that and a 500. Those must be sized to `OptionItem.code`.
    """
    enums = _pinned_enums(tool_code, column)
    assert enums, f"{tool_code} publishes no property '{column}' — the pairing above is stale"

    if all(enum for enum in enums.values()):
        pytest.skip(f"{tool_code}.{column} is pinned by a schema enum in every published version")

    unpinned = sorted(version for version, enum in enums.items() if not enum)
    width = _width(model, column)

    assert width >= OPTION_CODE_MAX_LENGTH, (
        f"{model.__name__}.{column} holds {width}, but {tool_code} v{unpinned} pins no enum for it, "
        f"so any option code up to {OPTION_CODE_MAX_LENGTH} can reach it."
    )
