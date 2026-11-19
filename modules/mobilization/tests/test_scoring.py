"""ScoringService — golden fixtures + 100% branch coverage (W-BE-011, W-NFR-007).

The golden corpus (tests/golden/needs_scoring/) is the cross-repo contract shared
verbatim with the Flutter app (SRD-M M-NFR-007). The unit tests below exercise
every deficit-function branch and every edge in `score()` so coverage of
`mobilization.scoring` is 100% (branch). No Django DB needed — pure functions.
"""

import json
from pathlib import Path

import pytest

from mobilization import scoring

GOLDEN_DIR = Path(__file__).parent / "golden" / "needs_scoring"
FIXTURES = sorted(GOLDEN_DIR.glob("*.json"))


@pytest.mark.parametrize("fixture_path", FIXTURES, ids=lambda p: p.stem)
def test_golden_fixture(fixture_path):
    spec = json.loads(fixture_path.read_text())
    result = scoring.score(spec["sections"], spec.get("weights"))
    expected = spec["expected"]

    for sector, value in expected["sector_scores"].items():
        assert result["sector_scores"][sector] == pytest.approx(value), f"{sector} raw"
    for sector, value in expected["max_possible"].items():
        assert result["max_possible"][sector] == pytest.approx(value), f"{sector} max"
    for sector, value in expected["normalized"].items():
        assert result["normalized"][sector] == pytest.approx(value, abs=1e-9), f"{sector} normalized"
    assert result["suggested_ranking"] == expected["suggested_ranking"]


def test_at_least_three_golden_fixtures_present():
    assert len(FIXTURES) >= 3


# --- deficit-function branch matrix ---------------------------------------- #

def test_availability_branches():
    fn = scoring._availability("x")
    assert fn({"x": "no"}) == 1.0
    assert fn({"x": "yes"}) == 0.0
    assert fn({}) == 0.0  # missing → 0


def test_problem_branches():
    fn = scoring._problem("x")
    assert fn({"x": "yes"}) == 1.0
    assert fn({"x": "no"}) == 0.0


def test_functional_branches():
    fn = scoring._functional("x")
    assert fn({"x": "non_functional"}) == 1.0
    assert fn({"x": "functional"}) == 0.0


def test_reliability_branches():
    fn = scoring._reliability("x")
    assert fn({"x": "unreliable"}) == 1.0
    assert fn({"x": "reliable"}) == 0.0


def test_sanitation_known_and_unknown():
    assert scoring._sanitation({"sanitation_status": "unimproved"}) == 0.75
    assert scoring._sanitation({"sanitation_status": "improved"}) == 0.0
    assert scoring._sanitation({}) == 0.0  # unknown/missing → 0


def test_water_sources_branches():
    assert scoring._water_sources({"water_sources": ["borehole", "surface"]}) == 0.0  # has improved
    assert scoring._water_sources({"water_sources": ["surface", "vendor"]}) == 1.0  # none improved
    assert scoring._water_sources({}) == 1.0  # empty → none improved


def test_school_status_branches():
    assert scoring._school_status({}) == 0.0  # empty
    assert scoring._school_status({"school_status": ["functional", "partially_functional"]}) == 0.0  # all functional-class
    assert scoring._school_status({"school_status": ["functional", "non_functional"]}) == 0.5  # half
    assert scoring._school_status({"school_status": ["closed_permanently"]}) == 1.0  # all non-functional


def test_common_diseases_threshold():
    assert scoring._common_diseases({"common_diseases": ["a", "b", "c"]}) == 1.0
    assert scoring._common_diseases({"common_diseases": ["a", "b"]}) == 0.0
    assert scoring._common_diseases({}) == 0.0


def test_vulnerable_households_branches():
    assert scoring._vulnerable_households({"vulnerable_households": 20, "estimated_population": 100}) == 1.0  # 20% > 10%
    assert scoring._vulnerable_households({"vulnerable_households": 5, "estimated_population": 100}) == 0.0  # 5% ≤ 10%
    assert scoring._vulnerable_households({"vulnerable_households": 3, "estimated_population": 0}) == 1.0  # no pop, positive count
    assert scoring._vulnerable_households({"vulnerable_households": 0, "estimated_population": 0}) == 0.0  # no pop, zero count
    assert scoring._vulnerable_households({}) == 0.0  # both missing


def test_economic_unemployed_branches():
    assert scoring._economic_unemployed({"economic_activities": ["unemployed", "trading"]}) == 1.0
    assert scoring._economic_unemployed({"economic_activities": ["trading"]}) == 0.0
    assert scoring._economic_unemployed({}) == 0.0


def test_hf_functional_applicability():
    assert scoring._hf_functional_applies({"hf_available": "yes"}) is True
    assert scoring._hf_functional_applies({"hf_available": "no"}) is False


# --- score() edges --------------------------------------------------------- #

def test_unknown_indicator_in_weightset_is_ignored():
    weights = {"health": {"hf_available": 3, "bogus_indicator": 5}}
    result = scoring.score({"hf_available": "no"}, weights)
    # only hf_available counts; bogus ignored → raw 3, max 3, normalized 1.0
    assert result["sector_scores"]["health"] == 3.0
    assert result["max_possible"]["health"] == 3.0
    assert result["normalized"]["health"] == 1.0


def test_zero_weights_normalize_to_zero_not_divide_by_zero():
    weights = {"health": {"hf_available": 0}}
    result = scoring.score({"hf_available": "no"}, weights)
    assert result["max_possible"]["health"] == 0.0
    assert result["normalized"]["health"] == 0.0  # guarded division


def test_conditional_indicator_excluded_from_max_when_not_applicable():
    result = scoring.score({"hf_available": "no", "hf_functional": "non_functional"})
    # hf_functional excluded → HEALTH max is 8 (3+2+2+1), not 10.
    assert result["max_possible"]["health"] == 8.0


def test_defaults_used_when_weights_none_and_sections_none():
    result = scoring.score(None, None)
    assert set(result["normalized"]) == set(scoring.SECTORS)


def test_default_weights_is_a_copy():
    w = scoring.default_weights()
    w["health"]["hf_available"] = 999
    assert scoring.DEFAULT_WEIGHTS["health"]["hf_available"] == 3  # unmutated


def test_scoring_constants_shape():
    c = scoring.scoring_constants()
    assert c["common_disease_threshold"] == 3
    assert c["sectors"] == list(scoring.SECTORS)
    # `piped_water`, not `piped`: these constants are the ones mobile scores with,
    # so every code here has to be one the published `water_sources` option list
    # can actually emit. This assertion used to read `"piped" in ...` and so
    # pinned the D1 bug in place — a test can hold a defect still just as easily
    # as it can hold a fix.
    assert "piped_water" in c["improved_water_sources"]


def test_every_improved_water_code_is_one_the_option_list_emits():
    """The constant and the published codes must not drift apart again (D1).

    The old constant named `piped`, `sachet` and `bottled` — none of which the
    `water_sources` option list produces — because they had been transcribed from
    the SRD's prose rather than from the refdata. A community on piped, sachet or
    bottled water therefore scored a FULL water deficit however good its supply
    was; only borehole, protected_well and rainwater could ever count.

    This reads the fixture rather than restating a list, so a code renamed on
    either side fails here instead of silently scoring 1.0 in the field.
    """
    fixture = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "modules/refdata/fixtures/commr_option_lists_seed.json"
        ).read_text()
    )
    lists = fixture["lists"] if isinstance(fixture, dict) else fixture
    published = {
        item["code"]
        for entry in lists
        if entry["code"] == "water_sources"
        for item in entry["items"]
    }
    assert published, "the water_sources list must exist to compare against"

    unknown = scoring.IMPROVED_WATER_SOURCES - published
    assert not unknown, (
        f"improved-water codes the option list never emits: {sorted(unknown)} — "
        f"these can never match, so those sources always score a full deficit"
    )


def test_scores_match():
    a = {"health": 0.5, "wash": 0.25}
    assert scoring.scores_match(a, {"health": 0.5, "wash": 0.25}) is True
    assert scoring.scores_match(a, {"health": 0.5 + 1e-12, "wash": 0.25}) is True  # within epsilon
    assert scoring.scores_match(a, {"health": 0.6, "wash": 0.25}) is False  # outside epsilon
    assert scoring.scores_match(a, {"health": 0.5}) is False  # key mismatch
