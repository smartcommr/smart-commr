"""
Deterministic needs deficit scoring (W-BE-011, SRD §"MOB-09 Appendix").

This is a PURE function shared, byte-for-byte, with the Flutter app: given a
Needs-Assessment section payload and a weight-set, it returns per-sector deficit
scores, normalized scores, and the suggested sector ranking. The golden fixture
corpus (modules/mobilization/tests/golden/needs_scoring/) is the cross-repo
contract (SRD-M M-NFR-007); both platforms must produce identical results.

    sector_score(sector) = Σ weight(indicator) × deficit(indicator)   (higher = greater need)
    normalized(sector)   = sector_score / max_possible(sector)        (rank sectors desc)

Deficit functions and indicator→sector membership are STRUCTURAL (fixed on both
platforms). The weight-set only tunes the numeric weights and is versioned +
instance-editable (W-MOB09-040); its defaults and the shared rule constants are
distributed to mobile via the sync reference stream.

Pinned edge cases (see phase-08 notes):
  * hf_functional is CONDITIONAL — it only applies (and only counts toward
    max_possible) when hf_available == "yes".
  * vulnerable_households deficit = 1 when it exceeds 10% of Section-A
    population; when population is missing/≤0, any positive count is a deficit.
  * water_sources deficit = 1 when NO improved source is selected.
  * school_status deficit = share of selected statuses that are non-functional
    (functional classes = Functional + Partially Functional); empty → 0.
  * common_diseases deficit = 1 when ≥3 diseases are selected.
"""

from typing import Callable, Optional

# --------------------------------------------------------------------------- #
# Shared rule constants (exported to mobile via the reference stream)
# --------------------------------------------------------------------------- #
SANITATION_DEFICIT = {
    "improved": 0.0,
    "basic": 0.25,
    "limited": 0.5,
    "unimproved": 0.75,
    "open_defecation": 1.0,
}
# The six sources the SRD names as improved, spelled as the published
# `water_sources` option list actually emits them (SRD-W §"MOB-09 Appendix":
# "piped/borehole/protected well/rainwater/sachet/bottled").
#
# Three of these used to be `piped`, `sachet`, `bottled` — codes the option list
# never produces. They had been transcribed from the SRD's *prose* rather than
# from the refdata, so a community on piped, sachet or bottled water scored a FULL
# water deficit however good its supply was; only borehole, protected_well and
# rainwater could ever count. Fixed 2026-07-30 (mobile
# `docs/BACKEND_SCORING_FIXES.md`, D1).
#
# `spring` is deliberately absent, and that is a question rather than a settled
# answer: the JMP ladder counts a *protected* spring as improved, but the
# published list offers one undifferentiated `spring`, so counting it would credit
# unprotected springs too. Left out to match the SRD's six exactly — if eHA wants
# springs to count, the option list needs to split them first.
IMPROVED_WATER_SOURCES = frozenset({
    "piped_water",
    "borehole",
    "protected_well",
    "rainwater",
    "sachet_water",
    "bottled_water",
})
SCHOOL_FUNCTIONAL_STATUSES = frozenset({"functional", "partially_functional"})
COMMON_DISEASE_THRESHOLD = 3
VULNERABLE_HH_POP_SHARE = 0.10

# Canonical sector order — the deterministic tie-break when normalized scores are equal.
SECTORS = ("health", "wash", "education", "livelihood", "protection")

# Captured sector codes that mean a canonical sector under another spelling.
#
# The `priority_sectors` option list MOB-10's sector field is bound to is a
# user-facing picker, not a mirror of this enum: it publishes `livelihoods` and
# carries an `others` escape (`allows_other_text`). So the translation belongs
# here rather than in the published codes, which submissions store verbatim
# (M-SYS-011) and which cannot be changed without a migration on every device.
#
# Both spellings genuinely occur in one payload set, which is why aliasing beats
# renaming: a device seeds an item's sector from the assessment's own ranking
# (canonical, singular), while a worker choosing from the dropdown by hand gets
# the published code (plural).
SECTOR_ALIASES = {"livelihoods": "livelihood"}


def canonical_sector(value) -> Optional[str]:
    """The canonical sector key for a captured sector code, or None.

    None for anything that is not a sector — `others`, free text, a missing
    value — because those have no deficit to look up and must not silently
    borrow one.
    """
    if not isinstance(value, str):
        return None
    key = SECTOR_ALIASES.get(value, value)
    return key if key in SECTORS else None


# --------------------------------------------------------------------------- #
# Deficit functions — each returns a float in [0, 1] from the section payload
# --------------------------------------------------------------------------- #
def _availability(field: str) -> Callable[[dict], float]:
    """Yes/No availability question: No → 1 (the thing is absent), else 0."""
    return lambda s: 1.0 if s.get(field) == "no" else 0.0


def _problem(field: str) -> Callable[[dict], float]:
    """Yes/No where Yes is the problem (concerns, GBV): Yes → 1, else 0."""
    return lambda s: 1.0 if s.get(field) == "yes" else 0.0


def _functional(field: str) -> Callable[[dict], float]:
    return lambda s: 1.0 if s.get(field) == "non_functional" else 0.0


def _reliability(field: str) -> Callable[[dict], float]:
    return lambda s: 1.0 if s.get(field) == "unreliable" else 0.0


def _sanitation(s: dict) -> float:
    return SANITATION_DEFICIT.get(s.get("sanitation_status"), 0.0)


def _water_sources(s: dict) -> float:
    selected = s.get("water_sources") or []
    return 0.0 if any(src in IMPROVED_WATER_SOURCES for src in selected) else 1.0


def _codes(value) -> list:
    """A multi-select answer as a list of codes, tolerating a single code.

    Load-bearing rather than defensive. `school_status` is multi-enum in both
    SRDs and is read here as a list, but it was *published* as `select_one` for a
    long time — so a device sent a bare string, and iterating a Python string
    yields its characters: none of them are in `SCHOOL_FUNCTIONAL_STATUSES`, so
    the share came out `len/len == 1.0` for **every** answer, `functional`
    included. A community whose schools all work scored the same education
    deficit as one whose schools have closed, and because mobile coerced the
    value the way this now does, `score_mismatch` fired on healthy records
    (mobile `docs/BACKEND_SCORING_FIXES.md`, D2).

    The document is fixed, but this stays and matters for two reasons: every
    assessment already stored holds a string, so any later rescoring must read it
    correctly; and a handset that has not pulled the new document yet still sends
    one.
    """
    if isinstance(value, str):
        return [value] if value else []
    return list(value) if value else []


def _school_status(s: dict) -> float:
    selected = _codes(s.get("school_status"))
    if not selected:
        return 0.0
    non_functional = sum(1 for st in selected if st not in SCHOOL_FUNCTIONAL_STATUSES)
    return non_functional / len(selected)


def _common_diseases(s: dict) -> float:
    return 1.0 if len(s.get("common_diseases") or []) >= COMMON_DISEASE_THRESHOLD else 0.0


def _vulnerable_households(s: dict) -> float:
    vh = s.get("vulnerable_households") or 0
    population = s.get("estimated_population") or 0
    if population > 0:
        return 1.0 if (vh / population) > VULNERABLE_HH_POP_SHARE else 0.0
    return 1.0 if vh > 0 else 0.0


def _economic_unemployed(s: dict) -> float:
    return 1.0 if "unemployed" in (s.get("economic_activities") or []) else 0.0


def _always(_s: dict) -> bool:
    return True


def _hf_functional_applies(s: dict) -> bool:
    # Conditional: only meaningful (and only counted in max_possible) when a
    # facility exists.
    return s.get("hf_available") == "yes"


# indicator key → (deficit_fn, applies_fn). Membership in a sector is defined by
# DEFAULT_WEIGHTS below; this table defines HOW each indicator's deficit is read.
INDICATOR_RULES: dict[str, tuple[Callable[[dict], float], Callable[[dict], bool]]] = {
    # HEALTH
    "hf_available": (_availability("hf_available"), _always),
    "hf_functional": (_functional("hf_functional"), _hf_functional_applies),
    "health_workers_available": (_availability("health_workers_available"), _always),
    "access_to_services": (_availability("access_to_services"), _always),
    "common_diseases": (_common_diseases, _always),
    # WASH
    "safe_water_available": (_availability("safe_water_available"), _always),
    "sanitation_status": (_sanitation, _always),
    "water_reliability": (_reliability("water_reliability"), _always),
    "waste_disposal_ok": (_availability("waste_disposal_ok"), _always),
    "water_sources": (_water_sources, _always),
    # EDUCATION
    "schools_available": (_availability("schools_available"), _always),
    "school_status": (_school_status, _always),
    "teachers_available": (_availability("teachers_available"), _always),
    "learning_resources": (_availability("learning_resources"), _always),
    # LIVELIHOOD
    "food_available": (_availability("food_available"), _always),
    "roads_markets_access": (_availability("roads_markets_access"), _always),
    "vulnerable_households": (_vulnerable_households, _always),
    "economic_activities": (_economic_unemployed, _always),
    # PROTECTION
    "child_protection_concerns": (_problem("child_protection_concerns"), _always),
    "gbv_present": (_problem("gbv_present"), _always),
    "protection_mechanisms": (_availability("protection_mechanisms"), _always),
    "rights_awareness": (_availability("rights_awareness"), _always),
    "safety_security": (_availability("safety_security"), _always),
}

# v1 default weights (SRD appendix). Editable in Settings → Scoring; every stored
# assessment records the weight-set version it was scored under.
DEFAULT_WEIGHTS: dict[str, dict[str, float]] = {
    "health": {"hf_available": 3, "hf_functional": 2, "health_workers_available": 2, "access_to_services": 2, "common_diseases": 1},
    "wash": {"safe_water_available": 3, "sanitation_status": 2, "water_reliability": 2, "waste_disposal_ok": 1, "water_sources": 2},
    "education": {"schools_available": 3, "school_status": 2, "teachers_available": 2, "learning_resources": 1},
    "livelihood": {"food_available": 3, "roads_markets_access": 2, "vulnerable_households": 2, "economic_activities": 1},
    "protection": {"child_protection_concerns": 2, "gbv_present": 3, "protection_mechanisms": 2, "rights_awareness": 1, "safety_security": 2},
}


def default_weights() -> dict:
    """A deep copy of the v1 defaults, safe for a caller to store/mutate."""
    return {sector: dict(indicators) for sector, indicators in DEFAULT_WEIGHTS.items()}


def scoring_constants() -> dict:
    """The shared rule constants distributed to mobile alongside the weight-set."""
    return {
        "sanitation_deficit": dict(SANITATION_DEFICIT),
        "improved_water_sources": sorted(IMPROVED_WATER_SOURCES),
        "school_functional_statuses": sorted(SCHOOL_FUNCTIONAL_STATUSES),
        "common_disease_threshold": COMMON_DISEASE_THRESHOLD,
        "vulnerable_hh_pop_share": VULNERABLE_HH_POP_SHARE,
        "sectors": list(SECTORS),
    }


def score(sections: dict, weights: Optional[dict] = None) -> dict:
    """Compute deficit scores for one assessment payload under a weight-set.

    Returns {sector_scores, max_possible, normalized, suggested_ranking, breakdown}.
    `weights` defaults to the v1 defaults; unknown indicators in a weight-set are
    ignored, and any structural indicator absent from the weight-set scores 0.
    """
    sections = sections or {}
    weights = weights or DEFAULT_WEIGHTS

    sector_scores: dict[str, float] = {}
    max_possible: dict[str, float] = {}
    normalized: dict[str, float] = {}
    breakdown: dict[str, list] = {}

    for sector in SECTORS:
        indicator_weights = weights.get(sector, {})
        raw = 0.0
        max_raw = 0.0
        rows = []
        for indicator, weight in indicator_weights.items():
            rule = INDICATOR_RULES.get(indicator)
            if rule is None:
                continue  # weight-set references an unknown indicator → ignore
            deficit_fn, applies_fn = rule
            if not applies_fn(sections):
                continue  # conditional indicator that doesn't apply (excluded from max too)
            deficit = deficit_fn(sections)
            contribution = weight * deficit
            raw += contribution
            max_raw += weight
            rows.append({"indicator": indicator, "weight": weight, "deficit": deficit, "contribution": contribution})
        sector_scores[sector] = raw
        max_possible[sector] = max_raw
        normalized[sector] = (raw / max_raw) if max_raw > 0 else 0.0
        breakdown[sector] = rows

    # Rank sectors by normalized deficit desc; canonical order breaks ties.
    suggested_ranking = sorted(SECTORS, key=lambda s: (-normalized[s], SECTORS.index(s)))

    return {
        "sector_scores": sector_scores,
        "max_possible": max_possible,
        "normalized": normalized,
        "suggested_ranking": list(suggested_ranking),
        "breakdown": breakdown,
    }


def scores_match(a: dict, b: dict, *, epsilon: float = 1e-9) -> bool:
    """True when two normalized-score maps agree within epsilon (device vs server)."""
    if set(a or {}) != set(b or {}):
        return False
    return all(abs(float(a[s]) - float(b.get(s, 0.0))) <= epsilon for s in a)
