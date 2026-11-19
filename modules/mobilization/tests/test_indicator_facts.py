"""Phase 58: mobilization's approved facts for the CoMM-R indicator push — and the
review gate: a DRAFT plan never counts."""

import datetime as dt

import pytest
from django.utils import timezone

from mobilization.enums import IndicatorFact, PlanStatus, Sex
from mobilization.models import ActionPlan, AdvocacyPlan, CommsPlan, NeedPrioritization, NeedsAssessment, Stakeholder
from mobilization.services import MobilizationIndicatorService
from mobilization.tests.factories import StakeholderFactory
from projects.tests.factories import make_community

pytestmark = pytest.mark.django_db

OCT = (dt.date(2026, 10, 1), dt.date(2026, 10, 31))
IN_OCT = timezone.make_aware(dt.datetime(2026, 10, 10, 12))


def _facts(**kwargs):
    return sorted((f["fact"], f["category"], f["value"]) for f in MobilizationIndicatorService.approved_facts(*OCT, **kwargs))


def test_a_needs_assessment_answers_the_community_profile_questions():
    community = make_community()
    NeedsAssessment.objects.create(
        community=community,
        weightset_version=1,
        completed_date=dt.date(2026, 10, 2),
        sections={
            "hf_available": "yes",
            "hf_functional": "functional",
            "health_workers_available": True,
            "safe_water_available": "yes",
            "water_sources": ["borehole", "borehole", "spring"],
            "schools_available": "yes",
            "school_status": ["functional", "damaged"],
            "teachers_available": "no",
            "vulnerable_households": 7,
            "safety_security": "no",
        },
    )
    assert _facts() == sorted(
        [
            (IndicatorFact.HF_FUNCTIONAL, "", 1),
            (IndicatorFact.HEALTH_WORKERS, "", 1),
            (IndicatorFact.WATER_SOURCE, "borehole", 1),
            (IndicatorFact.WATER_SOURCE, "spring", 1),
            (IndicatorFact.SCHOOLS_FUNCTIONAL, "", 1),
            (IndicatorFact.SCHOOL_STATUS, "functional", 1),
            (IndicatorFact.SCHOOL_STATUS, "damaged", 1),
            (IndicatorFact.VULNERABLE_HOUSEHOLDS, "", 1),
            (IndicatorFact.PROTECTION_ISSUES, "", 1),
        ]
    )


def test_an_assessment_dated_outside_the_window_is_not_counted():
    community = make_community()
    NeedsAssessment.objects.create(community=community, weightset_version=1, completed_date=dt.date(2026, 9, 30), sections={"teachers_available": "yes"})
    assert _facts() == []


def test_stakeholders_are_counted_by_sex_and_needs_by_prioritized_item():
    community = make_community()
    StakeholderFactory(community=community, sex=Sex.FEMALE)
    StakeholderFactory(community=community, sex="")
    NeedPrioritization.objects.create(community=community, items=[{"need": "Water"}, {"need": "School"}])
    # Dated by capture: pin it inside the window rather than trusting the clock.
    Stakeholder.objects.update(created_at=IN_OCT)
    NeedPrioritization.objects.update(created_at=IN_OCT)
    assert _facts() == sorted([(IndicatorFact.STAKEHOLDER, "female", 1), (IndicatorFact.STAKEHOLDER, "unknown", 1), (IndicatorFact.NEEDS_IDENTIFIED, "", 2)])
    assert Stakeholder.objects.count() == 2


def test_only_final_plans_count():
    final, draft = make_community(settlement_name="Final"), make_community(settlement_name="Draft")
    for community, status in ((final, PlanStatus.FINAL), (draft, PlanStatus.DRAFT)):
        ActionPlan.objects.create(community=community, status=status, rows=[{"activity": "Dialogue"}])
        AdvocacyPlan.objects.create(
            community=community,
            status=status,
            rows=[
                {"objective": "Buy-in", "date_of_engagement": "2026-10-04", "progress_status": "completed"},
                {"objective": "Funds", "date_of_engagement": "2026-10-09", "progress_status": "pending"},
                {"objective": "Later", "date_of_engagement": "2026-11-02", "progress_status": "completed"},
            ],
        )
        CommsPlan.objects.create(community=community, status=status, activity_start=dt.date(2026, 10, 6), rows=[{"objectives": "Radio"}, {"objectives": "Town crier"}])
    ActionPlan.objects.update(updated_at=IN_OCT)
    facts = MobilizationIndicatorService.approved_facts(*OCT)
    assert {f["community_id"] for f in facts} == {str(final.id)}
    assert sorted((f["fact"], f["value"]) for f in facts) == sorted(
        [
            (IndicatorFact.ACTION_PLAN, 1),
            (IndicatorFact.ADVOCACY_TOUCHPOINT, 1),
            (IndicatorFact.ADVOCACY_TOUCHPOINT, 1),
            (IndicatorFact.STAKEHOLDER_ENGAGED, 1),
            (IndicatorFact.AWARENESS_CAMPAIGN, 2),
        ]
    )


def test_community_ids_cut_every_source_to_the_scope():
    community = make_community()
    StakeholderFactory(community=community, sex=Sex.MALE)
    Stakeholder.objects.update(created_at=IN_OCT)
    assert _facts(community_ids=set()) == []
    assert _facts(community_ids={str(community.id)}) == [(IndicatorFact.STAKEHOLDER, "male", 1)]
