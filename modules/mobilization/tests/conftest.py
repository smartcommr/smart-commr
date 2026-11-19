"""Fixtures for the mobilization suite.

Option lists are seeded here because the plan grids now validate their coded columns
against refdata rather than against an `enum` in the row schema (W-SYS-013,
`plan_schemas.PLAN_OPTION_LISTS`). A test that saves a plan without them is asserting
against an instance that has no vocabularies — which `_option_code_errors` treats as
"nothing to check", so the assertions quietly stop meaning anything.

Seeded per test rather than per session: some suites build their own option lists with
seeded codes, and a session-wide seed collides with them on
`OptionList.code`'s unique constraint.
"""

import pytest


@pytest.fixture(autouse=True)
def _seeded_option_lists(db):
    from django.core.management import call_command

    from mobilization.plan_schemas import PLAN_OPTION_LISTS

    # Only the lists the plan grids bind. Seeding all sixty per test made this suite
    # five times slower for vocabularies no assertion touches.
    wanted = sorted({code for columns in PLAN_OPTION_LISTS.values() for code in columns.values()})
    call_command("seed_option_lists", only=wanted, verbosity=0)
