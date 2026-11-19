"""The review detail's resolved answer tree, and what must not change beside it."""

import pytest

from forms_engine.tests.factories import FormSchemaFactory
from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import user_with_permissions
from projects.tests.factories import make_community
from refdata.tests.factories import OptionItemFactory, OptionListFactory, StateFactory, WardFactory
from workflow.enums import SubmissionState
from workflow.services import WorkflowService, submission_labels

from .factories import SubmissionFactory

pytestmark = pytest.mark.django_db

DOCUMENT = {
    "type": "object",
    "properties": {"community": {"type": "string"}, "access": {"type": "string"}},
    "render": {
        "contract": "rendering-v1",
        "tool": "mob04_community",
        "title": {"en": "Community Mapping", "ha": ""},
        "mode": "sectioned",
        "sections": [
            {
                "id": "profile",
                "label": {"en": "Community profile", "ha": ""},
                "fields": [
                    {"id": "community", "widget": "reference", "label": {"en": "Community", "ha": ""}, "options": {"source": "reference", "entity": "community"}},
                    {"id": "access", "widget": "select_one", "label": {"en": "Accessibility", "ha": ""}, "options": {"source": "option_list", "code": "accessibility_status"}},
                ],
            }
        ],
    },
}


def _reviewer():
    return user_with_permissions(Permission.REVIEW_SUBMISSIONS)


def _seeded():
    FormSchemaFactory(code="mob04_community", version=1, document=DOCUMENT)
    option_list = OptionListFactory(code="accessibility_status")
    OptionItemFactory(option_list=option_list, code="seasonal", label_en="Seasonal access")
    community = make_community(settlement_name="Kwanar Dawaki")
    return community


def test_detail_carries_both_the_raw_payload_and_the_resolved_tree():
    community = _seeded()
    sub = SubmissionFactory(tool_code="mob04_community", form_version=1, community=community, project=community.project, payload={"community": str(community.id), "access": "seasonal"})

    data = WorkflowService.get_submission(_reviewer(), sub.id)["data"]

    # Raw stays verbatim — the reviewer keeps an escape hatch and nothing
    # downstream of this shape changes.
    assert data["payload"] == {"community": str(community.id), "access": "seasonal"}

    fields = data["display"]["sections"][0]["fields"]
    assert data["display"]["title"] == {"en": "Community Mapping", "ha": ""}
    assert fields[0]["text"] == "Kwanar Dawaki"
    assert fields[0]["raw"] == str(community.id)
    assert fields[1]["text"] == "Seasonal access"


def test_queue_rows_carry_neither_payload_nor_display():
    """The queue is the busiest screen in the product and paginates against a
    measured p95 budget. Resolving 50 payloads to build a list would blow it."""
    community = _seeded()
    SubmissionFactory(tool_code="mob04_community", community=community, project=community.project, payload={"community": str(community.id)})

    rows = WorkflowService.list_queue(_reviewer())["data"]["items"]
    assert rows
    for row in rows:
        assert "display" not in row
        assert "payload" not in row


def test_display_survives_a_tool_with_no_published_document():
    sub = SubmissionFactory(tool_code="never_published", form_version=1, payload={"a": 1})

    data = WorkflowService.get_submission(_reviewer(), sub.id)["data"]
    assert data["display"]["unavailable"] == "NO_SCHEMA"
    assert data["payload"] == {"a": 1}


def test_detail_is_scoped_to_the_reviewers_geography():
    """Detail used to be reachable by id from outside the record's scope. A wall
    of UUIDs disclosed nothing readable; resolved names do (W-SYS-002)."""
    reviewer = _reviewer()
    state_a = StateFactory()
    mine = make_community(ward=WardFactory(lga__state=state_a))
    theirs = make_community()
    sub_mine = SubmissionFactory(community=mine, project=mine.project)
    sub_theirs = SubmissionFactory(community=theirs, project=theirs.project)
    assign_geo_scope(reviewer, state_id=state_a.id)

    assert WorkflowService.get_submission(reviewer, sub_mine.id)["data"]["id"] == str(sub_mine.id)
    assert WorkflowService.get_submission(reviewer, sub_theirs.id)["error_code"] == "NOT_FOUND"


def test_approved_delta_payload_stays_byte_equal():
    """The DHIS2 middleware reads this shape under a frozen contract — the
    display tree must never leak into it."""
    community = _seeded()
    payload = {"community": str(community.id), "access": "seasonal"}
    sub = SubmissionFactory(tool_code="mob04_community", state=SubmissionState.APPROVED, community=community, project=community.project, payload=payload)

    items = WorkflowService.approved_delta(_reviewer())["data"]
    item = next(i for i in items if i["id"] == str(sub.id))
    assert item["payload"] == payload
    assert "display" not in item


def test_submission_labels_names_a_referenced_capture():
    community = make_community(settlement_name="Rurum")
    sub = SubmissionFactory(tool_code="mob09_needs", community=community, project=community.project)

    labels = submission_labels([sub.id])
    assert labels[str(sub.id)].startswith("Rurum · ")


def test_submission_labels_falls_back_to_the_tool_without_a_community():
    sub = SubmissionFactory(tool_code="mob09_needs", community=None)
    assert submission_labels([sub.id])[str(sub.id)].startswith("mob09_needs · ")


def test_a_referenced_submission_resolves_through_the_registry():
    """The `submission` entity is registered from WorkflowConfig.ready() — this
    proves the wiring, not just the function."""
    community = make_community(settlement_name="Rurum")
    source = SubmissionFactory(tool_code="mob09_needs", community=community, project=community.project)
    FormSchemaFactory(
        code="mob10_prioritization",
        version=1,
        document={
            "type": "object",
            "properties": {"assessment": {"type": "string"}},
            "render": {
                "contract": "rendering-v1",
                "tool": "mob10_prioritization",
                "title": {"en": "Prioritization", "ha": ""},
                "mode": "sectioned",
                "sections": [
                    {
                        "id": "s",
                        "label": {"en": "S", "ha": ""},
                        "fields": [
                            {
                                "id": "assessment",
                                "widget": "reference",
                                "label": {"en": "Assessment", "ha": ""},
                                "options": {"source": "reference", "entity": "submission", "tool": "mob09_needs"},
                            }
                        ],
                    }
                ],
            },
        },
    )
    sub = SubmissionFactory(tool_code="mob10_prioritization", form_version=1, payload={"assessment": str(source.id)})

    node = WorkflowService.get_submission(_reviewer(), sub.id)["data"]["display"]["sections"][0]["fields"][0]
    assert node["resolved"] is True
    assert node["text"].startswith("Rurum · ")
