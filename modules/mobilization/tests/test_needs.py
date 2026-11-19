"""MOB-09/MOB-10 services: recompute-vs-device, override, ranking, weight-set versioning."""

import json
import logging
import uuid
from pathlib import Path

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from mobilization import scoring
from mobilization.models import NeedPrioritization, NeedsAssessment, ScoringWeightSet
from mobilization.services import (
    NeedPrioritizationService,
    NeedsAssessmentService,
    WeightSetService,
    register_mobilization_materializers,
)
from projects.tests.factories import make_community
from workflow.services import WorkflowService
from workflow.tests.factories import SubmissionFactory

pytestmark = pytest.mark.django_db

GOLDEN = Path(__file__).parent / "golden" / "needs_scoring" / "03_mixed_partial.json"


def _sections():
    return json.loads(GOLDEN.read_text())["sections"]


def _expected_normalized():
    return json.loads(GOLDEN.read_text())["expected"]["normalized"]


def _reviewer():
    return user_with_permissions(Permission.REVIEW_SUBMISSIONS)


def test_server_recompute_matches_device_scores():
    register_mobilization_materializers()
    community = make_community()
    payload = {"sections": _sections(), "weightset_version": 1, "normalized": _expected_normalized()}
    sub = SubmissionFactory(tool_code="mob09_needs", community=community, project=community.project, payload=payload)

    WorkflowService.review(_reviewer(), sub.id, "approve")

    a = NeedsAssessment.objects.get(source_submission_id=sub.id)
    assert a.score_mismatch is False
    assert a.normalized["health"] == pytest.approx(0.4)
    assert a.suggested_ranking[0] == "health"
    assert a.weightset_version == 1


def test_device_mismatch_is_flagged_not_overwritten():
    register_mobilization_materializers()
    community = make_community()
    wrong = {**_expected_normalized(), "health": 0.99}  # device disagrees
    payload = {"sections": _sections(), "weightset_version": 1, "normalized": wrong}
    sub = SubmissionFactory(tool_code="mob09_needs", community=community, project=community.project, payload=payload)

    WorkflowService.review(_reviewer(), sub.id, "approve")

    a = NeedsAssessment.objects.get(source_submission_id=sub.id)
    assert a.score_mismatch is True
    # Server value is authoritative — NOT overwritten by the device's 0.99.
    assert a.normalized["health"] == pytest.approx(0.4)
    assert a.device_normalized["health"] == 0.99


def test_override_requires_justification_and_stores_both_rankings():
    community = make_community()
    a = NeedsAssessment.objects.create(
        community=community, weightset_version=1, sections={}, normalized={}, sector_scores={}, max_possible={},
        suggested_ranking=["health", "wash", "education", "livelihood", "protection"], final_ranking=["health", "wash", "education", "livelihood", "protection"],
    )
    captor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    new_ranking = ["wash", "health", "education", "livelihood", "protection"]

    # No justification on a changed ranking → rejected.
    denied = NeedsAssessmentService.set_override(captor, a.id, new_ranking, "")
    assert denied["error_code"] == "VALIDATION_ERROR"

    ok = NeedsAssessmentService.set_override(captor, a.id, new_ranking, "Community elders prioritise water.")
    assert ok["success"] is True
    a.refresh_from_db()
    assert a.final_ranking == new_ranking
    assert a.suggested_ranking[0] == "health"  # suggested preserved
    assert a.override_justification


def test_override_rejects_mismatched_sector_set():
    community = make_community()
    a = NeedsAssessment.objects.create(
        community=community, weightset_version=1, sections={}, normalized={}, sector_scores={}, max_possible={},
        suggested_ranking=["health", "wash"], final_ranking=["health", "wash"],
    )
    captor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    res = NeedsAssessmentService.set_override(captor, a.id, ["health", "education"], "x")
    assert res["error_code"] == "VALIDATION_ERROR"


def test_prioritization_ranking_and_tiebreaks():
    ranked = NeedPrioritizationService.rank(
        [
            {"need": "Clinic", "sector": "health", "negative_impact": "high", "actionable": "yes", "resources": "available"},  # 3+1+1=5
            {"need": "Borehole", "sector": "wash", "negative_impact": "high", "actionable": "yes", "resources": "need"},  # 3+1+0=4
            {"need": "School", "sector": "education", "negative_impact": "medium", "actionable": "yes", "resources": "available"},  # 2+1+1=4
        ],
        sector_normalized={"health": 0.4, "wash": 0.35, "education": 0.375},
    )
    assert [r["need"] for r in ranked] == ["Clinic", "Borehole", "School"]  # 5, then two 4s: Borehole(impact 3) > School(impact 2)
    assert ranked[0]["rank"] == 1 and ranked[0]["score"] == 5


def test_school_status_scores_the_answer_not_merely_its_presence():
    """`functional` must not score the same education deficit as `non_functional`.

    D2, fixed 2026-07-30. `school_status` is multi-enum in both SRDs and is read
    here as a list, but it was *published* as `select_one` — so a device sent a
    bare string, and iterating a Python string yields its characters. None of them
    are in `SCHOOL_FUNCTIONAL_STATUSES`, so the share came out `len/len == 1.0`
    for EVERY answer: a community whose schools all work scored the same deficit
    as one whose schools have closed.

    Mobile coerced the value the way `_codes` now does, so this also made
    `score_mismatch` fire on perfectly healthy records — the one defect of the
    five that made device and server disagree on a number.

    The single-code cases are not hypothetical leftovers: every assessment already
    stored holds a string, and a handset that has not pulled the new document yet
    still sends one.
    """
    functional = scoring.score({"school_status": "functional"})["normalized"]["education"]
    partial = scoring.score({"school_status": "partially_functional"})["normalized"]["education"]
    broken = scoring.score({"school_status": "non_functional"})["normalized"]["education"]

    assert functional == 0.0
    assert partial == 0.0
    assert broken > 0.0, "a non-functional school IS a gap"
    assert functional != broken, (
        "the whole bug was that these were equal"
    )

    # A list — what the fixed document now sends — agrees with the single code.
    assert scoring.score({"school_status": ["functional"]})["normalized"]["education"] == functional
    assert scoring.score({"school_status": ["non_functional"]})["normalized"]["education"] == broken

    # And the share is a share: half the schools broken is half the deficit.
    half = scoring.score({"school_status": ["functional", "non_functional"]})
    assert half["normalized"]["education"] == broken / 2


def test_the_sector_picker_spelling_still_finds_its_deficit():
    """`livelihoods` from the picker must resolve to the `livelihood` deficit (D3).

    MOB-10's sector field is bound to the `priority_sectors` option list, which
    publishes `livelihoods`; the scoring vocabulary says `livelihood`. So that
    sector's deficit read 0.0 and its tie-break never applied.

    This was invisible in production until D4 was fixed: while every
    prioritization was stored detached from its assessment, `sector_normalized`
    was `{}` and *every* sector scored 0.0, so the spelling could not be seen to
    matter. Fixing the link promoted this from cosmetic to live.

    Both spellings genuinely occur in one payload set, which is why the ranker
    aliases rather than the option list being renamed: a device seeds an item's
    sector from the assessment's own ranking (canonical), while a worker choosing
    from the dropdown by hand gets the published code.
    """
    deficits = {"livelihood": 0.9, "health": 0.1}

    # Same score (3) and same impact (3) for both, so ONLY the sector deficit can
    # order them — which is exactly the tie-break that was dead.
    ranked = NeedPrioritizationService.rank(
        [
            {"need": "Clinic", "sector": "health", "negative_impact": "high", "actionable": "no", "resources": "need"},
            {"need": "Farm inputs", "sector": "livelihoods", "negative_impact": "high", "actionable": "no", "resources": "need"},
        ],
        sector_normalized=deficits,
    )
    assert [r["need"] for r in ranked] == ["Farm inputs", "Clinic"]
    assert ranked[0]["sector_score"] == 0.9

    # The canonical spelling keeps working, and so does the item's own stored code:
    # aliasing is a lookup, not a rewrite of what the worker captured.
    assert ranked[0]["sector"] == "livelihoods"


def test_a_non_sector_choice_borrows_no_deficit():
    # `priority_sectors` carries an `others` escape and `allows_other_text`, so a
    # captured sector need not be a sector at all. It must score 0.0 rather than
    # silently inheriting some other sector's number.
    ranked = NeedPrioritizationService.rank(
        [{"need": "Something else", "sector": "others", "negative_impact": "high",
          "actionable": "no", "resources": "need"}],
        sector_normalized={"livelihood": 0.9, "others": 0.5},
    )
    assert ranked[0]["sector_score"] == 0.0


def test_prioritization_tiebreak_by_sector_score():
    ranked = NeedPrioritizationService.rank(
        [
            {"need": "A", "sector": "protection", "negative_impact": "high", "actionable": "no", "resources": "need"},  # 3, sector .1
            {"need": "B", "sector": "health", "negative_impact": "high", "actionable": "no", "resources": "need"},  # 3, sector .4
        ],
        sector_normalized={"protection": 0.1, "health": 0.4},
    )
    # Equal score (3) and equal impact (3) → higher sector deficit wins.
    assert [r["need"] for r in ranked] == ["B", "A"]


def test_prioritization_materializes_from_submission():
    register_mobilization_materializers()
    community = make_community()
    payload = {"items": [{"need": "Clinic", "sector": "health", "negative_impact": "high", "actionable": "yes", "resources": "available"}]}
    sub = SubmissionFactory(tool_code="mob10_prioritization", community=community, project=community.project, payload=payload)
    WorkflowService.review(_reviewer(), sub.id, "approve")

    p = NeedPrioritization.objects.get(source_submission_id=sub.id)
    assert p.items[0]["rank"] == 1
    assert p.items[0]["score"] == 5


def test_prioritization_links_by_the_submission_client_uuid_a_device_sends():
    """The identifier a handset actually has must resolve (D4, 2026-07-30).

    `NeedsAssessment` is created by the materializer, so its id does not exist
    when the device captures the prioritization, and no pull stream carries it
    afterwards. A phone can only send its MOB-09 submission's `client_uuid` —
    which is the point of FR-M-011's alternate flow: prioritizing an assessment
    that has never left the device.

    Matching only `NeedsAssessment.id` meant every mobile prioritization was
    stored detached: no sector scores to break ties on, and no join for the web.
    It failed silently, because the reference was present and truthy.
    """
    register_mobilization_materializers()
    community = make_community()

    assessment_sub = SubmissionFactory(
        tool_code="mob09_needs",
        community=community,
        project=community.project,
        payload={
            "sections": {"schools_available": "no"},
            "weightset_version": 1,
            "identified_needs": {"education": "The primary school has no roof"},
        },
    )
    WorkflowService.review(_reviewer(), assessment_sub.id, "approve")
    assessment = NeedsAssessment.objects.get(source_submission_id=assessment_sub.id)
    assert assessment.normalized, "the assessment must have scores to lend"
    assert str(assessment.id) != str(assessment_sub.client_uuid), (
        "if these were equal the bug could not have existed and this test proves nothing"
    )

    prioritization_sub = SubmissionFactory(
        tool_code="mob10_prioritization",
        community=community,
        project=community.project,
        payload={
            # What the device sends: the SUBMISSION's client_uuid.
            "assessment": str(assessment_sub.client_uuid),
            "items": [{"need": "The primary school has no roof", "sector": "education",
                       "negative_impact": "high", "actionable": "yes", "resources": "available"}],
        },
    )
    WorkflowService.review(_reviewer(), prioritization_sub.id, "approve")

    p = NeedPrioritization.objects.get(source_submission_id=prioritization_sub.id)
    assert p.assessment_id == assessment.id, "the link must resolve"
    # And the consequence the link exists for: the tie-break has a number to read.
    assert p.items[0]["sector_score"] == assessment.normalized["education"]
    assert p.items[0]["sector_score"] > 0


def test_prioritization_still_links_by_the_assessment_id_the_web_sends():
    register_mobilization_materializers()
    community = make_community()
    assessment = NeedsAssessment.objects.create(
        community=community, weightset_version=1, sections={},
        normalized={"health": 0.4}, sector_scores={}, max_possible={},
        suggested_ranking=["health"], final_ranking=["health"],
    )
    sub = SubmissionFactory(
        tool_code="mob10_prioritization", community=community, project=community.project,
        payload={"assessment": str(assessment.id),
                 "items": [{"need": "Clinic", "sector": "health", "negative_impact": "high",
                            "actionable": "no", "resources": "need"}]},
    )
    WorkflowService.review(_reviewer(), sub.id, "approve")

    p = NeedPrioritization.objects.get(source_submission_id=sub.id)
    assert p.assessment_id == assessment.id
    assert p.items[0]["sector_score"] == 0.4


def test_an_unresolvable_assessment_reference_is_logged_not_swallowed(caplog):
    # The original bug failed quietly: the reference was present and truthy, so
    # nothing looked wrong. A reference that resolves to nothing must say so.
    register_mobilization_materializers()
    community = make_community()
    sub = SubmissionFactory(
        tool_code="mob10_prioritization", community=community, project=community.project,
        payload={"assessment": str(uuid.uuid4()),
                 "items": [{"need": "Clinic", "negative_impact": "low",
                            "actionable": "no", "resources": "need"}]},
    )
    with caplog.at_level(logging.WARNING):
        WorkflowService.review(_reviewer(), sub.id, "approve")

    p = NeedPrioritization.objects.get(source_submission_id=sub.id)
    assert p.assessment_id is None
    assert "resolves to nothing" in caplog.text, (
        "an unresolvable reference must be logged"
    )


def test_a_malformed_assessment_reference_does_not_break_the_approval():
    # A reference that is not a UUID at all must cost the link, never the
    # reviewer's approval transaction.
    register_mobilization_materializers()
    community = make_community()
    sub = SubmissionFactory(
        tool_code="mob10_prioritization", community=community, project=community.project,
        payload={"assessment": "not-a-uuid",
                 "items": [{"need": "Clinic", "negative_impact": "low",
                            "actionable": "no", "resources": "need"}]},
    )
    WorkflowService.review(_reviewer(), sub.id, "approve")

    p = NeedPrioritization.objects.get(source_submission_id=sub.id)
    assert p.assessment_id is None
    assert p.items[0]["rank"] == 1


def test_weight_change_creates_new_version_old_assessments_unchanged():
    community = make_community()
    old = NeedsAssessment.objects.create(
        community=community, weightset_version=1, sections={}, normalized={"health": 1.0}, sector_scores={}, max_possible={}, suggested_ranking=["health"], final_ranking=["health"],
    )
    manager = user_with_permissions(Permission.MANAGE_FORMS)
    new_weights = {"health": {"hf_available": 5}}
    res = WeightSetService.create_version(manager, new_weights, label="tweaked")
    assert res["success"] is True
    assert res["data"]["version"] == 2
    assert ScoringWeightSet.objects.count() == 2

    old.refresh_from_db()
    assert old.weightset_version == 1  # untouched
    assert old.normalized == {"health": 1.0}


def test_weightset_edit_requires_permission():
    assert WeightSetService.create_version(UserFactory(), {"health": {"hf_available": 1}})["error_code"] == "FORBIDDEN"


def test_preview_scores_sample():
    manager = user_with_permissions(Permission.MANAGE_FORMS)
    res = WeightSetService.preview(manager, _sections(), None)
    assert res["success"] is True
    assert res["data"]["normalized"]["health"] == pytest.approx(0.4)
