"""
The CoMM-R Indicator Framework catalogue (phase 58) — eHA's integrated indicator
matrix, as the platform computes it for the DHIS2 middleware.

Each indicator names the approved *facts* it is built from. A fact is a lower
module's own word for something it counted (`projects.CommunityFact`,
`mobilization.IndicatorFact`, `monitoring.IndicatorFact`, or this module's
`ReportingFact`); the framework's codes live only here, so a change to the matrix
never reaches into the modules that own the records.

Codes are `CMR-IND-NN`, numbered as in eHA's sheet: the middleware maps each
`(code, category)` to a DHIS2 data element + category option combo, so renaming one
silently orphans its mapping. A change to what an indicator *means* — or, as in
version 2, to which number means what — bumps `CATALOGUE_VERSION`.

Version history:
  * 1 (phase 58) — 25 indicators; 24 and 25 unused.
  * 2 (phase 61) — eHA's revised sheet: five campaign indicators (21–25, children
    immunized, non-compliant, absent identified / resolved / pending) take 21–25, so
    the Monitoring indicators move 21–23 → 26–28 and Reporting 26–27 → 29–30. Values
    are now published per settlement (`IndicatorService.snapshot`).

`aggregation`:
  * `sum`      — add every fact in the period (stakeholders, meetings, people paid);
  * `distinct` — "number of communities with …": a community counts once per period
                 and category however many records said so (the largest value wins
                 for a per-community figure such as needs identified).

`status`:
  * `available` — computed from captured fields as defined;
  * `partial`   — computed, but the capture is coarser than the definition (see note);
  * `gap`       — the tools do not capture it yet; listed, never emitted.

Full reference and payload examples: `docs/dhis2-indicator-push.md`.
"""

from dataclasses import dataclass, field
from typing import Optional

from .enums import Aggregation, IndicatorStatus

CATALOGUE_VERSION = "2"


@dataclass(frozen=True)
class Source:
    """One fact feeding an indicator. `category`, when set, replaces the fact's own
    category — how indicator 06 sends its numerator and denominator as two values."""

    fact: str  # "<module>.<fact code>"
    category: Optional[str] = None


@dataclass(frozen=True)
class IndicatorDef:
    code: str
    number: int
    component: str
    name: str
    definition: str
    source_tool: str
    disaggregation: str
    categories: str  # "" | "sex" | an option-list code | "fixed: a, b"
    aggregation: str
    status: str
    sources: tuple = field(default_factory=tuple)
    note: str = ""

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "number": self.number,
            "component": self.component,
            "name": self.name,
            "definition": self.definition,
            "source_tool": self.source_tool,
            "disaggregation": self.disaggregation,
            "categories": self.categories,
            "aggregation": self.aggregation,
            "status": self.status,
            "emitted": self.status != IndicatorStatus.GAP,
            "note": self.note,
        }


_GEO = "State / LGA / Ward / Settlement / Project"
_MOB, _MON, _REP = "Mobilization", "Monitoring", "Reporting"
_A, _P, _G = IndicatorStatus.AVAILABLE, IndicatorStatus.PARTIAL, IndicatorStatus.GAP
_SUM, _DISTINCT = Aggregation.SUM, Aggregation.DISTINCT


def _i(
    number: int, component: str, name: str, definition: str, source_tool: str, aggregation: str, status: str, *sources: Source, categories: str = "", disaggregation: str = _GEO, note: str = ""
) -> IndicatorDef:
    return IndicatorDef(
        code=f"CMR-IND-{number:02d}",
        number=number,
        component=component,
        name=name,
        definition=definition,
        source_tool=source_tool,
        disaggregation=disaggregation,
        categories=categories,
        aggregation=aggregation,
        status=status,
        sources=tuple(sources),
        note=note,
    )


INDICATORS: tuple[IndicatorDef, ...] = (
    _i(
        1,
        _MOB,
        "Total population (estimated)",
        "Number of persons residing in the community at the assessment date.",
        "MOB-04 Community Assessment",
        _SUM,
        _A,
        Source("projects.population"),
        note="Summed over the communities mapped in the period.",
    ),
    _i(2, _MOB, "Number of communities mapped", "Establishes physical boundaries and baseline field scope.", "MOB-04 Community Mapping", _DISTINCT, _A, Source("projects.mapped")),
    _i(
        3,
        _MOB,
        "Number of community needs identified",
        "Ensures field programs target real, context-specific gaps.",
        "MOB-10 Needs Prioritization",
        _DISTINCT,
        _A,
        Source("mobilization.needs_identified"),
        note="Needs on the community's prioritization; a re-prioritized community counts its largest list once per period.",
    ),
    _i(
        4,
        _MOB,
        "Number of community action plans developed",
        "Measures structured planning output and community alignment.",
        "MOB-08 Action Planning",
        _DISTINCT,
        _A,
        Source("mobilization.action_plan"),
        note="FINAL plans, dated by their last save.",
    ),
    _i(5, _MOB, "Number of communities with functional health facilities", "Number of operational health facilities.", "MOB-09 Needs Assessment", _DISTINCT, _A, Source("mobilization.hf_functional")),
    _i(
        6,
        _MOB,
        "Health facility functionality rate (%)",
        "Functional HFs ÷ Existing HFs × 100.",
        "MOB-04 Community Assessment",
        _SUM,
        _A,
        Source("projects.hf_functional", category="functional"),
        Source("projects.hf_existing", category="existing"),
        categories="fixed: functional, existing",
        note="Sent as numerator (functional) and denominator (existing); compute the % as a DHIS2 indicator so it rolls up correctly.",
    ),
    _i(
        7,
        _MOB,
        "Number of communities with available health workers",
        "Number of health workers present during assessment.",
        "MOB-09 Needs Assessment",
        _DISTINCT,
        _A,
        Source("mobilization.health_workers"),
    ),
    _i(
        8,
        _MOB,
        "Number of communities with functional water points",
        "Number of operational water sources.",
        "MOB-09 Needs Assessment",
        _DISTINCT,
        _P,
        Source("mobilization.water_source"),
        categories="water_sources",
        disaggregation=f"{_GEO} / Water source",
        note="Communities with safe water, by the sources present. MOB-09 has no per-source functional flag.",
    ),
    _i(9, _MOB, "Number of communities with functional schools", "Number of operational schools.", "MOB-09 Needs Assessment", _DISTINCT, _A, Source("mobilization.schools_functional")),
    _i(
        10,
        _MOB,
        "Number of communities with schools status",
        "Number of schools assessed.",
        "MOB-09 Needs Assessment",
        _DISTINCT,
        _A,
        Source("mobilization.school_status"),
        categories="school_status",
        disaggregation=f"{_GEO} / School status",
    ),
    _i(11, _MOB, "Number of communities with teachers available", "Number of teachers actively teaching.", "MOB-09 Needs Assessment", _DISTINCT, _A, Source("mobilization.teachers")),
    _i(
        12,
        _MOB,
        "Prevailing source of food in the community",
        "Main sources for food in the assessed communities.",
        "Community Assessment",
        _DISTINCT,
        _G,
        categories="food_sources",
        disaggregation=f"{_GEO} / Main food list",
        note="The `food_sources` list exists but no form captures it yet.",
    ),
    _i(
        13,
        _MOB,
        "Number of communities with vulnerable households",
        "Number of vulnerable households recorded.",
        "MOB-09 Needs Assessment",
        _DISTINCT,
        _A,
        Source("mobilization.vulnerable_households"),
    ),
    _i(
        14,
        _MOB,
        "Number of communities with protection issues",
        "Communities reporting child-protection concerns, GBV, or inadequate safety & security.",
        "MOB-09 Needs Assessment",
        _DISTINCT,
        _A,
        Source("mobilization.protection_issues"),
        note="eHA's sheet defines this as a committee ratio, which does not match its name; the name is what is computed.",
    ),
    _i(
        15,
        _MOB,
        "Number of stakeholders identified",
        "Pinpoints community influencers, leaders, and gatekeepers.",
        "MOB-05 Stakeholder Mapping",
        _SUM,
        _A,
        Source("mobilization.stakeholder"),
        categories="sex",
        disaggregation=f"{_GEO} / Male, Female",
    ),
    _i(
        16,
        _MOB,
        "Number of stakeholders engaged",
        "Total number of unique stakeholders engaged during reporting period.",
        "MOB-15 Advocacy & Resource Mobilization",
        _SUM,
        _P,
        Source("mobilization.stakeholder_engaged"),
        note="Engagements ongoing or completed, by engagement date. The sheet asks for Male/Female; advocacy rows carry no sex, so no split yet.",
    ),
    _i(
        17,
        _MOB,
        "Number of meetings, visits, memos or events",
        "Volume of high-level advocacy interfaces and touchpoints conducted.",
        "MOB-15 Advocacy & Resource Mobilization",
        _SUM,
        _P,
        Source("mobilization.advocacy_touchpoint"),
        note="Total only: `method_used` is free text, so no split by method yet.",
    ),
    _i(18, _MOB, "Number of community meetings conducted", "Tracks physical dialogue frequency across target locations.", "MON-04 Attendance Sheet", _SUM, _A, Source("monitoring.community_meeting")),
    _i(
        19,
        _MOB,
        "Number of awareness campaigns conducted",
        "Tracks execution of targeted behavioral change campaigns.",
        "MOB-17 Communication & Dissemination Plan",
        _SUM,
        _A,
        Source("mobilization.awareness_campaign"),
        note="Objective rows of FINAL plans, dated by the plan's activity start.",
    ),
    _i(
        20,
        _MOB,
        "Number of community volunteers active",
        "Tracks deployment and functional field output of field teams.",
        "MOB-04 Community Assessment",
        _SUM,
        _P,
        Source("projects.volunteers"),
        note="The volunteer count recorded at mapping; no per-person active status exists.",
    ),
    _i(
        21,
        _MOB,
        "Number of children immunized",
        "Track vaccination status.",
        "REP-07 Tally Sheet (DIP)",
        _SUM,
        _A,
        Source("monitoring.children_immunized"),
        categories="fixed: in_house, out_of_house",
        disaggregation=f"{_GEO} / In house, Out of house",
        note="Approved tallies by implementation date: house-to-house and out-of-house sites as two values. Placed by the DIP's ward and the day's settlement.",
    ),
    _i(
        22,
        _MOB,
        "Number of non-compliance children",
        "Track vaccination status.",
        "REP-06 Non-compliance / REP-07 Tally (DIP)",
        _SUM,
        _A,
        Source("monitoring.children_noncompliant"),
        note="Non-compliant children over the day's merged households (a household filed by the tally and again by a revisit counts once).",
    ),
    _i(
        23,
        _MOB,
        "Number of child absent identified and recorded",
        "Track vaccination status.",
        "REP-06 Non-compliance / REP-07 Tally (DIP)",
        _SUM,
        _A,
        Source("monitoring.children_absent"),
        note="Absent children over the day's merged households.",
    ),
    _i(
        24,
        _MOB,
        "Number of revisited and resolved",
        "Track vaccination status.",
        "REP-06 Non-compliance / REP-07 Tally (DIP)",
        _SUM,
        _A,
        Source("monitoring.children_absent_resolved"),
        note="Absent children in households revisited with at least one child immunized on the revisit. Counted among child-absent cases, as the sheet orders it.",
    ),
    _i(
        25,
        _MOB,
        "Number of pending child absent",
        "Track vaccination status.",
        "REP-06 Non-compliance / REP-07 Tally (DIP)",
        _SUM,
        _A,
        Source("monitoring.children_absent_pending"),
        note="Absent children identified minus those resolved (23 − 24).",
    ),
    _i(
        26,
        _MON,
        "Number of activities tracked",
        "Monitors high-level project tasks across the operational timeline.",
        "MON-01 Implementation Plan Tracker",
        _SUM,
        _A,
        Source("monitoring.activity_tracked"),
        note="Tracker rows by planned start date.",
    ),
    _i(
        27,
        _MON,
        "Number of activities completed",
        "Calculates project momentum and actual implementation success rates.",
        "MON-01 Implementation Plan Tracker",
        _SUM,
        _A,
        Source("monitoring.activity_completed"),
        note="Completed rows by end date (start date when none).",
    ),
    _i(
        28,
        _MON,
        "Number of supportive supervision visits",
        "Measures field-level supportive checklist checks and quality audits.",
        "MON-02 Supervision Checklist",
        _SUM,
        _A,
        Source("monitoring.supervision_visit"),
    ),
    _i(
        29,
        _REP,
        "Number of activity reports submitted",
        "Measures administrative reporting compliance and routine database data flows.",
        "REP-05 Activity Report",
        _SUM,
        _A,
        Source("reporting.activity_report"),
        note="Approved activity reports tied to a community, by period start.",
    ),
    _i(
        30,
        _REP,
        "Number of individuals paid during events",
        "Tracks transparent financial outlays and stipends for field workers.",
        "REP-03 Activity Payment Sheet",
        _SUM,
        _A,
        Source("reporting.individual_paid"),
        categories="sex",
        disaggregation=f"{_GEO} / Male, Female",
        note="Non-excluded payees on finalized sheets, by activity start.",
    ),
)

BY_CODE: dict[str, IndicatorDef] = {i.code: i for i in INDICATORS}


def catalogue() -> list[dict]:
    return [i.as_dict() for i in INDICATORS]


#: The category a sex-split value carries when the record left sex blank.
UNKNOWN_SEX = "unknown"
_FIXED_LABELS = {"functional": "Functional", "existing": "Existing", "in_house": "In house", "out_of_house": "Out of house"}


def category_set(indicator: IndicatorDef) -> dict:
    """What a value's `category` can hold for this indicator (phase 60 metadata).

    `{"name", "option_list", "fixed", "extra"}`:
      * no categories   → `total`: the one category `""`;
      * `sex`           → the `sex` option list, plus `unknown` for a blank sex;
      * `fixed: a, b`   → exactly those codes (indicator 06's numerator/denominator);
      * anything else   → that option list's codes.
    Pure — the option lists themselves are read by the caller.
    """
    categories = indicator.categories
    if not categories:
        return {"name": "total", "option_list": None, "fixed": [{"code": "", "label": "Total"}], "extra": []}
    if categories.startswith("fixed:"):
        codes = [c.strip() for c in categories[len("fixed:") :].split(",") if c.strip()]
        return {"name": "_".join(codes), "option_list": None, "fixed": [{"code": c, "label": _FIXED_LABELS.get(c, c.title())} for c in codes], "extra": []}
    extra = [{"code": UNKNOWN_SEX, "label": "Not recorded"}] if categories == "sex" else []
    return {"name": categories, "option_list": categories, "fixed": [], "extra": extra}


def routes() -> dict[str, list[tuple[IndicatorDef, Optional[str]]]]:
    """`{"<module>.<fact>": [(indicator, category override), …]}` for emitted indicators."""
    out: dict[str, list] = {}
    for indicator in INDICATORS:
        if indicator.status == IndicatorStatus.GAP:
            continue
        for source in indicator.sources:
            out.setdefault(source.fact, []).append((indicator, source.category))
    return out
