"""A roll-up counts every code its list can emit (W-SYS-013).

The defect these pin is not "a wrong number" but a *silent* one. Each roll-up seeded a
fixed set of counters and did `if status in counts`, so a code an admin added was
accepted by every write door and then dropped here — the chips added up to fewer rows
than the plan held, and nothing anywhere said so.

Phase 30's `closed` audit missed this whole class because it looked at lists read by
**derivation** logic (quadrants, scoring weights, GESI buckets) and not at lists read by
**roll-up** logic. Same mechanism, different reader; phase 31 fixed the tracker's and
phase 32 the three here.
"""

import pytest

from mobilization.services import PlanService
from refdata.services import option_item_codes

pytestmark = pytest.mark.django_db


def _codes(list_code):
    codes = option_item_codes([list_code]).get(list_code) or set()
    assert codes, f"'{list_code}' is not seeded — this pairing is stale"
    return codes


def test_the_action_rollup_counts_every_status_the_list_can_emit():
    codes = sorted(_codes("plan_activity_status"))
    counts = PlanService._action_rollup([{"status": code} for code in codes])

    assert sum(counts.values()) == len(codes), f"dropped {len(codes) - sum(counts.values())} row(s)"
    for code in codes:
        assert counts.get(code) == 1, f"'{code}' is missing from the roll-up"


def test_the_advocacy_progress_counts_every_status_the_list_can_emit():
    codes = sorted(_codes("progress_status"))
    result = PlanService._advocacy_progress([{"progress_status": code} for code in codes])

    assert sum(result["by_status"].values()) == len(codes)
    for code in codes:
        assert result["by_status"].get(code) == 1


def test_the_advocacy_total_still_sums_contributions():
    """The roll-up changed shape; the money beside it did not."""
    result = PlanService._advocacy_progress(
        [{"progress_status": "pending", "actual_contribution": "1500"}, {"progress_status": "ongoing", "actual_contribution": "500.50"}]
    )

    assert result["contributions_total"] == 2000.5


def test_a_status_added_after_the_release_is_counted_rather_than_dropped():
    """The reported shape, written as the bug: an admin adds a code, every door takes
    it, and the chips must not quietly lose it."""
    from identity.enums import Permission
    from identity.tests.factories import user_with_permissions
    from refdata.services import OptionListService

    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA)
    listed = next(row for row in OptionListService.list_lists(admin)["data"] if row["code"] == "plan_activity_status")
    assert OptionListService.add_item(admin, listed["id"], {"code": "blocked", "label_en": "Blocked"})["success"] is True

    counts = PlanService._action_rollup([{"status": "planned"}, {"status": "blocked"}, {"status": "blocked"}])

    assert counts["blocked"] == 2
    assert sum(counts.values()) == 3


def test_a_retired_status_is_still_counted_but_earns_no_zero_bucket():
    counts = PlanService._action_rollup([{"status": "planned"}, {"status": "shelved"}])

    assert counts["shelved"] == 1
    assert sum(counts.values()) == 2
    # …and a code nobody holds does not appear just because it was once retired.
    assert "shelved" not in PlanService._action_rollup([{"status": "planned"}])


def test_a_blank_status_is_not_a_bucket():
    counts = PlanService._action_rollup([{"status": ""}, {}, {"status": "planned"}])

    assert sum(counts.values()) == 1


def test_the_readiness_donut_stays_a_fixed_three_because_its_list_is_closed():
    """The one roll-up deliberately *not* made extensible.

    W-MOB19-010 names Yes/Partly/No, the donut gives each a meaning through colour, and
    a fourth value has neither a colour nor a place on that scale — the same reasoning
    that closed `yes_no` and `actionable` in phase 30. Labels stay editable, so an admin
    can still call it "Partially".
    """
    assert _codes("readiness_status") == {"yes", "partly", "no"}

    counts = PlanService._readiness_donut([{"readiness_status": "yes"}, {"readiness_status": "partly"}])

    assert counts == {"yes": 1, "partly": 1, "no": 0}
