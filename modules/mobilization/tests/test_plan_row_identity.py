"""Stable plan-row identity across all seven plan tools (W-MOB08-050).

Plan rows were positional until 2026-08-26, so a tracker seeded from a plan could
only record which *activity text* it came from and a rename orphaned the link.
These pin the identity itself; `test_plan_concurrency.py` pins what it protects.
"""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from mobilization import plan_schemas
from mobilization.plan_schemas import ROW_ID_KEY, ensure_row_ids
from mobilization.services import PlanService
from projects.tests.factories import make_community

pytestmark = pytest.mark.django_db

ALL_KINDS = tuple(plan_schemas.ROW_SCHEMAS.keys())


def _editor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_ORGANIZATION)


# --- ensure_row_ids ---------------------------------------------------------- #


def test_mints_for_missing_blank_and_preserves_existing():
    rows, minted = ensure_row_ids([{"activity": "A"}, {"activity": "B", ROW_ID_KEY: ""}, {"activity": "C", ROW_ID_KEY: "keep"}])
    assert minted == 2
    assert rows[2][ROW_ID_KEY] == "keep"
    assert len({r[ROW_ID_KEY] for r in rows}) == 3


def test_a_duplicated_row_remints_the_later_one_and_leaves_the_original():
    """The grid's "Duplicate row" is `{...rows[r]}`, which copies row_id verbatim.

    First-wins matters: the original keeps whatever tracker row already links to it,
    and the copy is treated as the new row it actually is. Without this, two plan
    rows share one identity and the tracker sync adopts an arbitrary one.
    """
    rows, minted = ensure_row_ids([{"activity": "A", ROW_ID_KEY: "x"}, {"activity": "A", ROW_ID_KEY: "x"}])
    assert minted == 1
    assert rows[0][ROW_ID_KEY] == "x"
    assert rows[1][ROW_ID_KEY] != "x"


def test_non_dict_rows_pass_through_untouched():
    rows, _ = ensure_row_ids([{"activity": "A"}, "junk", None])
    assert rows[1] == "junk" and rows[2] is None


def test_is_idempotent():
    once, _ = ensure_row_ids([{"activity": "A"}, {"activity": "B"}])
    twice, minted = ensure_row_ids(once)
    assert minted == 0
    assert [r[ROW_ID_KEY] for r in twice] == [r[ROW_ID_KEY] for r in once]


# --- structural guards ------------------------------------------------------ #
# These two are the whole defence against someone later "tidying up" the
# registries. Both would break something invisible.


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_row_id_is_never_a_grid_column(kind):
    """In PLAN_COLUMNS it becomes a UUID column in every export and PDF."""
    assert ROW_ID_KEY not in [key for key, _ in plan_schemas.PLAN_COLUMNS[kind]]


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_row_id_is_never_a_declared_row_property(kind):
    """In ROW_SCHEMAS a type failure addresses `column: "row_id"` — a column the
    grid has no cell for, so the error is invisible and still blocks finalize."""
    assert ROW_ID_KEY not in plan_schemas.ROW_SCHEMAS[kind].get("properties", {})
    assert plan_schemas.ROW_SCHEMAS[kind].get("additionalProperties") is True


# --- through the service ---------------------------------------------------- #


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_save_mints_ids_for_every_kind(kind):
    editor, community = _editor(), make_community()
    seeded = plan_schemas.seed_sustainability_rows() if kind == "sustainability" else [{"activity": "Outreach", "objective": "Reach", "area": "x"}]
    res = PlanService.save_plan(editor, community.id, kind, {"rows": seeded})
    assert res["success"] is True, res
    ids = [r[ROW_ID_KEY] for r in res["data"]["rows"]]
    assert all(ids) and len(set(ids)) == len(ids)


def test_ids_survive_a_second_save():
    editor, community = _editor(), make_community()
    first = PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Outreach"}]})["data"]
    row_id = first["rows"][0][ROW_ID_KEY]
    again = PlanService.save_plan(editor, community.id, "action", {"rows": first["rows"], "version": None}, expected_version=first["version"])["data"]
    assert again["rows"][0][ROW_ID_KEY] == row_id


def test_the_id_reaches_no_export_and_no_pdf():
    editor, community = _editor(), make_community()
    PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Outreach", "objective": "Reach"}]}, finalize=True)

    headers, rows = PlanService.export_rows(editor, {"community": str(community.id)}, kind="action")
    assert ROW_ID_KEY not in headers
    assert all(ROW_ID_KEY not in row for row in rows)

    ctx = PlanService.plan_export_context(editor, community.id, "action")["data"]
    assert ROW_ID_KEY not in ctx["headers"]


def test_validation_addresses_no_error_to_a_structural_key():
    rows, _ = ensure_row_ids([{"activity": "Outreach", "provenance": {"source": "mobile"}}])
    errors = plan_schemas.validate_rows(rows, plan_schemas.ROW_SCHEMAS["action"])
    assert errors == []


def test_sustainability_seed_carries_ten_distinct_ids():
    seeded = plan_schemas.seed_sustainability_rows()
    assert len({r[ROW_ID_KEY] for r in seeded}) == 10


def test_get_plan_persists_the_seeded_ids_on_first_create():
    editor, community = _editor(), make_community()
    rows = PlanService.get_plan(editor, community.id, "sustainability")["data"]["rows"]
    assert len({r[ROW_ID_KEY] for r in rows}) == 10
