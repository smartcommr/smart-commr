"""QuadrantService: 4-combo derivation + reason-prompt mapping (W-BE-010, W-MOB05-010)."""

import pytest

from mobilization.enums import Level, Quadrant
from mobilization.services import QuadrantService

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "influence,interest,expected",
    [
        (Level.HIGH, Level.HIGH, Quadrant.Q1_KEY_PLAYERS),
        (Level.HIGH, Level.LOW, Quadrant.Q2_KEEP_SATISFIED),
        (Level.LOW, Level.HIGH, Quadrant.Q3_KEEP_INFORMED),
        (Level.LOW, Level.LOW, Quadrant.Q4_MONITOR),
    ],
)
def test_derive_all_four_combinations(influence, interest, expected):
    assert QuadrantService.derive(influence, interest) == expected


@pytest.mark.parametrize(
    "quadrant,expected",
    [
        (Quadrant.Q1_KEY_PLAYERS, "Why they are key"),
        (Quadrant.Q2_KEEP_SATISFIED, "Why influential"),
        (Quadrant.Q3_KEEP_INFORMED, "Why interested"),
        (Quadrant.Q4_MONITOR, "Observations"),
    ],
)
def test_reason_prompt_adapts_per_quadrant(quadrant, expected):
    assert QuadrantService.reason_prompt(quadrant) == expected


def test_unknown_levels_fall_back_to_monitor():
    assert QuadrantService.derive("bogus", "bogus") == Quadrant.Q4_MONITOR
