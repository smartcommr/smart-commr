"""Fixtures for the monitoring suite.

Option lists are seeded here because a tracker row's coded columns now validate against
refdata on every write door (W-SYS-013, `enums.TRACKER_OPTION_LISTS`) and the status
roll-ups take their buckets from the list rather than from a hardcoded triple.

Without this the suite runs against an instance holding no vocabularies, which the
fail-open rule treats as "nothing to check" — so `test_an_unknown_status_is_refused`
would pass while refusing nothing, and the roll-up would be an empty dict. That is the
silently-vacuous failure mode phase 30 hit twice, and it is why this file exists rather
than each test seeding what it happens to need.

Per test rather than per session, and only the bound lists: a session-wide seed collides
with the suites that build their own vocabularies on `OptionList.code`'s unique
constraint, and seeding all sixty per test is work no assertion here touches.
"""

import pytest


@pytest.fixture(autouse=True)
def _seeded_option_lists(db):
    from django.core.management import call_command

    from monitoring.enums import TRACKER_OPTION_LISTS

    wanted = sorted({code for columns in TRACKER_OPTION_LISTS.values() for code in columns.values()})
    call_command("seed_option_lists", only=wanted, verbosity=0)
