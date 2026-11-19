"""MOB-05 stakeholders: register CRUD, quadrant-on-save, matrix cache, materialization."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from mobilization.enums import Level, Quadrant
from mobilization.models import Stakeholder, StakeholderMatrix
from mobilization.services import QuadrantService, StakeholderService, register_mobilization_materializers
from projects.tests.factories import make_community
from workflow.services import WorkflowService
from workflow.tests.factories import SubmissionFactory

pytestmark = pytest.mark.django_db


def _captor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)


def _payload(**over):
    data = {
        "name": "Chief Musa",
        "role_in_community": "Traditional leader",
        "influence_level": Level.HIGH,
        "interest_level": Level.LOW,
        "reason": "Controls land access",
        "engagement_strategy": ["meetings"],
    }
    data.update(over)
    return data


def test_create_derives_quadrant_and_recomputes_matrix():
    captor = _captor()
    community = make_community()
    result = StakeholderService.create_stakeholder(captor, community.id, _payload())
    assert result["success"] is True
    assert result["data"]["quadrant"] == Quadrant.Q2_KEEP_SATISFIED
    assert result["data"]["reason_prompt"] == "Why influential"

    matrix = StakeholderMatrix.objects.get(community_id=community.id)
    assert matrix.stakeholder_count == 1
    assert len(matrix.data[Quadrant.Q2_KEEP_SATISFIED]) == 1


def test_update_reclassifies_quadrant():
    captor = _captor()
    community = make_community()
    created = StakeholderService.create_stakeholder(captor, community.id, _payload())
    sid = created["data"]["id"]

    updated = StakeholderService.update_stakeholder(captor, community.id, sid, {"interest_level": Level.HIGH})
    assert updated["data"]["quadrant"] == Quadrant.Q1_KEY_PLAYERS
    assert Stakeholder.objects.get(id=sid).quadrant == Quadrant.Q1_KEY_PLAYERS


def test_delete_updates_matrix_cache():
    captor = _captor()
    community = make_community()
    created = StakeholderService.create_stakeholder(captor, community.id, _payload())
    StakeholderService.delete_stakeholder(captor, community.id, created["data"]["id"])
    assert StakeholderMatrix.objects.get(community_id=community.id).stakeholder_count == 0


def test_write_requires_permission():
    community = make_community()
    assert StakeholderService.create_stakeholder(UserFactory(), community.id, _payload())["error_code"] == "FORBIDDEN"


def test_materializes_from_approved_submission():
    register_mobilization_materializers()
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    community = make_community()
    payload = _payload(influence_level=Level.LOW, interest_level=Level.HIGH)
    sub = SubmissionFactory(tool_code="mob05_stakeholder", community=community, project=community.project, payload=payload)

    WorkflowService.review(reviewer, sub.id, "approve")

    stakeholder = Stakeholder.objects.get(source_submission_id=sub.id)
    assert stakeholder.quadrant == Quadrant.Q3_KEEP_INFORMED
    assert stakeholder.community_id == community.id
    assert StakeholderMatrix.objects.get(community_id=community.id).stakeholder_count == 1


def test_approval_survives_every_age_band_the_seeded_list_can_emit():
    """The column has to hold what the form is allowed to send.

    `age_category` was a private scale here ("18-24" … "65+") in a `varchar(8)`,
    while the MOB-05 render block bound the seeded `age_category` option list,
    whose codes are `18_24_years` … `65_plus_years`. Nothing compared the two: the
    schema pins no enum for this field, so the rendering contract's
    option-list-vs-enum check had nothing to fire on. A handset answering the
    field sent 13 characters at a column holding 8, and the reviewer's approval
    died as a DataError mid-materialization — an HTTP 500 that left the
    submission neither approved nor rejectable (2026-08-14, production).

    Driven through `WorkflowService.review` rather than `Stakeholder.objects
    .create`, because the 500 happened inside the materializer the approval calls
    — a direct model write would have proved only that Django can save a string.
    """
    from django.core.management import call_command

    from refdata.services import option_item_codes

    register_mobilization_materializers()
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    call_command("seed_option_lists")

    bands = sorted(option_item_codes().get("age_category", set()))
    assert bands, "the age_category list must be seeded for this test to mean anything"

    for band in bands:
        community = make_community()
        sub = SubmissionFactory(
            tool_code="mob05_stakeholder",
            community=community,
            project=community.project,
            payload=_payload(age_category=band),
        )

        result = WorkflowService.review(reviewer, sub.id, "approve")

        assert result["success"], f"approving a stakeholder aged {band} failed: {result}"
        assert Stakeholder.objects.get(source_submission_id=sub.id).age_category == band


def test_an_age_band_an_admin_adds_is_a_valid_answer():
    """The list is admin-editable (`is_system: false`), so the set is not closed.

    A `choices`-gated column and a `ChoiceField` both declared it was, which would
    have turned the next "0–5 years" an admin adds — the phase-02 log records one
    being added — back into a failed capture.
    """
    captor = _captor()
    community = make_community()

    created = StakeholderService.create_stakeholder(captor, community.id, _payload(age_category="0_5_years"))

    assert created["success"], created
    assert Stakeholder.objects.get(id=created["data"]["id"]).age_category == "0_5_years"


def test_a_corrected_capture_yields_one_stakeholder_not_two():
    """The property the whole `supersedes` mechanism exists for (contract §7.6).

    `materialize_stakeholder` keys on `source_submission_id`, so before corrections had a
    channel a field worker fixing a name after sync produced a *second* stakeholder in the
    supervisor's matrix. It cannot now: only approved records materialize, and a superseded
    record has no edge to approved. Pinned here rather than trusted, because the guarantee
    lives in two modules that cannot import each other.
    """
    import uuid

    from forms_engine.tests.factories import FormSchemaFactory

    register_mobilization_materializers()
    FormSchemaFactory(code="mob05_stakeholder", version=1, document={"type": "object"})
    captor, reviewer = UserFactory(), user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    community = make_community()
    device, original_uuid = "handset-field-1", uuid.uuid4()

    def push(client_uuid, name, supersedes=None):
        return WorkflowService.create_submission(
            captor,
            {
                "device_id": device,
                "client_uuid": str(client_uuid),
                "tool_code": "mob05_stakeholder",
                "form_version": 1,
                "community": community.id,
                "project": community.project_id,
                "payload": _payload(name=name),
                **({"supersedes": str(supersedes)} if supersedes else {}),
            },
        )

    push(original_uuid, "Chief Msua")  # misspelt, and already delivered
    correction = push(uuid.uuid4(), "Chief Musa", supersedes=original_uuid)
    WorkflowService.review(reviewer, correction["data"]["id"], "approve")

    assert Stakeholder.objects.filter(community_id=community.id).count() == 1
    assert Stakeholder.objects.get(community_id=community.id).name == "Chief Musa"
    assert StakeholderMatrix.objects.get(community_id=community.id).stakeholder_count == 1


def test_export_rows_map_labels():
    captor = _captor()
    community = make_community()
    StakeholderService.create_stakeholder(captor, community.id, _payload(name="Chief", influence_level=Level.HIGH, interest_level=Level.HIGH, engagement_strategy=["meetings", "media"]))
    headers, rows = StakeholderService.export_rows(captor, {"community": str(community.id)})
    assert "Quadrant" in headers
    assert rows[0]["Quadrant"] == "Key Players"
    assert rows[0]["Engagement strategy"] == "Meetings, Media engagement"
    assert rows[0]["Influence"] == "High"


def test_export_rows_empty_out_of_scope_or_missing():
    captor = _captor()
    assert StakeholderService.export_rows(captor, {})[1] == []


def test_matrix_payload_groups_by_quadrant():
    captor = _captor()
    community = make_community()
    StakeholderService.create_stakeholder(captor, community.id, _payload(name="A", influence_level=Level.HIGH, interest_level=Level.HIGH))
    StakeholderService.create_stakeholder(captor, community.id, _payload(name="B", influence_level=Level.LOW, interest_level=Level.LOW))

    payload = QuadrantService.matrix_payload(community.id)
    assert payload["stakeholder_count"] == 2
    by_key = {q["key"]: q for q in payload["quadrants"]}
    assert len(by_key[Quadrant.Q1_KEY_PLAYERS]["stakeholders"]) == 1
    assert len(by_key[Quadrant.Q4_MONITOR]["stakeholders"]) == 1
