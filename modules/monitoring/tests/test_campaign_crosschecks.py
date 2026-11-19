"""REP-06/07 cross-check validators — golden corpus + branch coverage (M-REP-002).

The corpus at tests/golden/campaign_crosschecks/ is the cross-repo contract shared
verbatim with the Flutter app: every valid fixture must be accepted and every
violating fixture rejected with its exact code, path and plain-language message.
Pure functions — no Django DB needed.
"""

import json
from pathlib import Path

import pytest

from monitoring import crosschecks

GOLDEN_DIR = Path(__file__).parent / "golden" / "campaign_crosschecks"
FIXTURES = sorted(GOLDEN_DIR.glob("*.json"))
CHECKS = {"rep07_tally": crosschecks.check_tally, "rep06_noncompliance": crosschecks.check_noncompliance}


@pytest.mark.parametrize("fixture_path", FIXTURES, ids=lambda p: p.stem)
def test_golden_fixture(fixture_path):
    spec = json.loads(fixture_path.read_text())
    violations = CHECKS[spec["tool"]](spec["payload"])
    expected = spec["expected"]

    assert (not violations) is expected["valid"], f"validity flipped: {violations}"
    # Order matters: the device and the server must surface the same first rule.
    assert violations == expected["violations"]


def test_corpus_covers_both_tools_and_both_outcomes():
    specs = [json.loads(p.read_text()) for p in FIXTURES]
    tools = {s["tool"] for s in specs}
    assert tools == {"rep07_tally", "rep06_noncompliance"}
    for tool in tools:
        outcomes = {s["expected"]["valid"] for s in specs if s["tool"] == tool}
        assert outcomes == {True, False}, f"{tool} needs both a valid and a violating fixture"


def test_every_rule_code_is_pinned_by_a_fixture():
    """A rule with no fixture is a rule the mobile repo cannot verify against."""
    pinned = {v["code"] for p in FIXTURES for v in json.loads(p.read_text())["expected"]["violations"]}
    declared = {value for name, value in vars(crosschecks).items() if name.startswith("CODE_")}
    assert declared == pinned


# --- rule detail not worth a fixture each -------------------------------------- #
def test_household_label_falls_back_to_position_when_n_missing():
    violations = crosschecks.check_tally({"households": [{"children_u5": 1, "children_immunized": 4}]})
    assert violations[0]["message"].endswith("in household 1.")


def test_unparseable_counters_are_left_to_json_schema():
    """A non-numeric counter is a schema error, not a cross-check violation —
    the cross-checks must not double-report or crash on it."""
    assert crosschecks.check_tally({"households": [{"n": 1, "children_u5": "many", "children_immunized": None}]}) == []


def test_missing_vials_received_does_not_invent_a_violation():
    payload = {"households": [{"n": 1, "children_u5": 2, "children_immunized": 2}], "vaccine_accountability": [{"vaccine": "bopv", "vials_used": 3}]}
    assert crosschecks.check_tally(payload) == []


def test_zero_received_with_use_is_a_violation():
    payload = {"households": [{"n": 1, "children_u5": 2, "children_immunized": 2}], "vaccine_accountability": [{"vaccine": "bopv", "vials_received": 0, "vials_used": 1}]}
    codes = [v["code"] for v in crosschecks.check_tally(payload)]
    assert codes == [crosschecks.CODE_VIALS_EXCEED_RECEIVED]


@pytest.mark.parametrize("value,expected", [("yes", True), ("Yes", True), (True, True), ("no", False), ("", False), (None, False), (False, False)])
def test_is_yes_accepts_the_option_code_and_a_strict_boolean(value, expected):
    assert crosschecks.is_yes(value) is expected


def test_empty_payload_reports_only_the_missing_collection():
    assert [v["code"] for v in crosschecks.check_tally({})] == [crosschecks.CODE_NO_HOUSEHOLDS]
    assert [v["code"] for v in crosschecks.check_noncompliance({})] == [crosschecks.CODE_NO_HOUSEHOLDS]


def test_noncompliance_row_label_uses_household_number_then_position():
    violations = crosschecks.check_noncompliance({"rows": [{"children_absent_count": -1}]})
    assert violations[0]["message"].endswith("in household 1.")
    violations = crosschecks.check_noncompliance({"rows": [{"household_number": "B-9", "children_absent_count": -1}]})
    assert violations[0]["message"].endswith("in household B-9.")
