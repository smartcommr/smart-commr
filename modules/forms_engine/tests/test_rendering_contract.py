"""Rendering contract v1 (P-ADR-004): seeded documents conform, golden corpus
pins them, skip-logic semantics match, publication gates enforce, and the
render block is provably inert to JSON-Schema payload validation."""

import copy
import json
import pathlib

import pytest
from django.core.management import call_command

from common.validators import NG_PHONE_PATTERN
from forms_engine.management.commands.seed_form_schemas import build_documents
from forms_engine.models import FormSchema
from forms_engine.rendering import is_visible, validate_render, widget_matrix
from forms_engine.services import FormsEngineService
from identity.enums import Permission
from identity.tests.factories import user_with_permissions

GOLDEN = pathlib.Path(__file__).parent / "golden" / "rendering"

pytestmark = pytest.mark.django_db


def _codes(result: dict) -> set:
    return {e["code"] for e in result["errors"]}


# ---------------------------------------------------------------- corpus --- #
def test_every_seeded_document_passes_validate_render():
    for (code, version), (_t, _c, document) in build_documents().items():
        result = validate_render(document)  # no refdata check needed here
        assert result["success"], f"{code} v{version}: {result['errors']}"


def test_seeded_documents_match_golden_fixtures():
    """Snapshot stability: a schema change must consciously update its fixture."""
    for (code, version), (_t, _c, document) in build_documents().items():
        fixture = json.loads((GOLDEN / "documents" / f"{code}.v{version}.json").read_text())
        assert json.dumps(document, sort_keys=True) == json.dumps(fixture, sort_keys=True), f"{code} v{version} drifted from its golden fixture"


def test_a_versioned_presentation_change_travels_with_its_own_schema():
    """A revision that moves both halves must move them together.

    build_documents attached RENDERS[code] to every version, which was safe only
    while revisions were schema-only — MOB-02 v2 tightened a phone pattern and
    kept v1's presentation. mob04 v2 narrows an enum AND rebinds the field's
    option list, so one shared block would leave v1 binding `yes_no` beside its
    own five codes: exactly the disagreement the drift test below catches, on a
    document nobody edited.
    """
    docs = build_documents()
    v1, v2 = docs[("mob04_community", 1)][2], docs[("mob04_community", 2)][2]

    def road(document):
        section = next(s for s in document["render"]["sections"] if s["id"] == "transport")
        return next(f for f in section["fields"] if f["id"] == "road_accessibility")

    # The two halves of a bound field are now the render binding and the option
    # list it names — the property no longer pins an `enum` (W-SYS-013), so the
    # binding is the whole observable, and each version must carry its own.
    assert road(v1)["options"]["code"] == "road_accessibility"
    assert road(v2)["options"]["code"] == "yes_no"
    assert road(v2)["appearance"] == "dropdown"
    assert "enum" not in v1["properties"]["road_accessibility"]
    assert "enum" not in v2["properties"]["road_accessibility"]

    # …and the lists they name really do hold different vocabularies, which is the
    # disagreement a shared render block would have created.
    call_command("seed_option_lists")
    from refdata.services import option_item_codes

    codes = option_item_codes(["road_accessibility", "yes_no"])
    assert codes["yes_no"] == {"yes", "no"}
    assert codes["road_accessibility"] != codes["yes_no"]

    # Only the revised section forks. Every other section stays shared, so a
    # later edit to (say) the influencers card reaches both versions instead of
    # quietly applying to whichever one happened to be retyped.
    assert [s for s in v1["render"]["sections"] if s["id"] != "transport"] == \
           [s for s in v2["render"]["sections"] if s["id"] != "transport"]


def test_widget_matrix_fixture_matches_code():
    fixture = json.loads((GOLDEN / "widget_matrix.json").read_text())
    assert json.dumps(widget_matrix(), sort_keys=True) == json.dumps(fixture, sort_keys=True)


def _enums_by_property(node: dict, found: dict) -> dict:
    """Every `enum` in a JSON Schema, keyed by the property that carries it
    (through arrays and nested objects alike)."""
    for name, sub in (node.get("properties") or {}).items():
        if not isinstance(sub, dict):
            continue
        items = sub.get("items") if isinstance(sub.get("items"), dict) else {}
        enum = sub.get("enum") or items.get("enum")
        if enum:
            found.setdefault(name, {c for c in enum if c})
        _enums_by_property(sub, found)
        if items:
            _enums_by_property(items, found)
    return found


def _render_fields(fields: list, found: list) -> list:
    for field in fields:
        found.append(field)
        _render_fields(field.get("fields") or [], found)
    return found


def test_no_bound_property_pins_an_enum():
    """The option list is the validation truth for a bound field's codes (W-SYS-013).

    This replaces `test_bound_option_lists_name_the_same_codes_as_the_schema_pins`,
    which compared a document's hand-written `enum` against the seeded list and
    demanded they agree. They cannot be made to agree, because one of them is
    editable at runtime and the other is frozen at publication: an option an admin
    added was dropped by the renderer and refused by `validate`, and one they retired
    was re-appended from the enum with a humanised label. The old test could only ever
    see the *seed*, so the drift it was written to catch was the drift it could not
    see.

    Note it would still pass today — it `continue`s when there is no enum, so
    removing the enums made it silently vacuous rather than red. That is the failure
    mode this replacement exists to prevent, so assert the invariant directly.
    """
    offenders = []
    for (code, version), (_t, _c, document) in build_documents().items():
        pinned = _enums_by_property(document, {})
        sections = [f for s in document["render"]["sections"] for f in s["fields"]]
        for field in _render_fields(sections, []):
            options = field.get("options") or {}
            if options.get("source") != "option_list":
                continue
            name = field.get("property", field["id"])
            if name in pinned:
                offenders.append(f"{code} v{version}.{name} ({options['code']})")
    assert not offenders, "these bound properties still pin an enum:\n" + "\n".join(offenders)


def test_a_bound_field_accepts_exactly_the_lists_codes():
    """The positive half: refdata really is what validates now.

    Includes the reported bug as its third case — a code added to the list *after*
    the schema was published has to be accepted, which is the whole point.
    """
    call_command("seed_form_schemas")
    # Through the service, not the models: `forms_engine` may not import
    # `refdata.models` (import-linter — services are a module's public interface).
    from refdata.services import OptionListService

    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA)
    listed = next(row for row in OptionListService.list_lists(admin)["data"] if row["code"] == "engagement_strategy")

    payload = {
        "community": "c1",
        "name": "Amina Bello",
        "influence_level": "high",
        "interest_level": "high",
        "reason": "Chairs the council",
        "engagement_strategy": ["meetings"],
    }
    assert FormsEngineService.validate("mob05_stakeholder", 1, payload)["success"]

    refused = FormsEngineService.validate("mob05_stakeholder", 1, {**payload, "influence_level": "ultra"})
    assert refused["success"] is False
    entry = next(e for e in refused["errors"] if e["path"] == "influence_level")
    assert entry["code"] == "UNKNOWN_OPTION_CODE"

    # The reported bug: an admin adds an option after publication.
    added = OptionListService.add_item(admin, listed["id"], {"code": "town_criers", "label_en": "Town criers"})
    assert added["success"] is True
    assert FormsEngineService.validate("mob05_stakeholder", 1, {**payload, "engagement_strategy": ["town_criers"]})["success"]

    # …and a retired one still validates, so a queued draft does not become
    # needs-attention because somebody tidied a vocabulary.
    OptionListService.set_item_active(admin, added["data"]["id"], False)
    assert FormsEngineService.validate("mob05_stakeholder", 1, {**payload, "engagement_strategy": ["town_criers"]})["success"]


def test_a_bound_option_list_cannot_be_deleted_from_under_a_published_document():
    """What makes `_bound_option_errors` safe to fail open on a missing list.

    The check skips a list that is absent from the instance entirely, on the reasoning
    that no deployment is in that state. This is what keeps that reasoning true: a
    list a published document binds cannot be removed, so "absent" can only ever mean
    "never seeded", not "deleted underneath a live form".
    """
    call_command("seed_form_schemas")
    from refdata.services import OptionListService

    admin = user_with_permissions(Permission.MANAGE_REFERENCE_DATA)
    lists = OptionListService.list_lists(admin)["data"]
    bound = next(row for row in lists if row["code"] == "engagement_strategy")

    refused = OptionListService.delete_list(admin, bound["id"])
    assert refused["success"] is False
    assert refused["error_code"] == "VALIDATION_ERROR"
    assert "published form" in refused["message"]

    # A list no document binds is still removable.
    unbound = OptionListService.create_list(admin, {"code": "nothing_binds_this", "name": "Spare"})["data"]
    assert OptionListService.delete_list(admin, unbound["id"])["success"] is True


def test_a_multi_select_failure_is_addressed_to_the_field_not_the_index():
    """`engagement_strategy`, not `engagement_strategy/2`.

    The handset matches server errors by whole-field path (`form_session.dart`), so an
    index-addressed error — which is what jsonschema's native `items.enum` failure
    produced — rendered nothing on screen and did not block Submit. The worker then
    resubmitted the record unchanged.
    """
    call_command("seed_form_schemas")
    payload = {
        "community": "c1",
        "name": "Amina Bello",
        "influence_level": "high",
        "interest_level": "high",
        "reason": "Chairs the council",
        "engagement_strategy": ["meetings", "nope", "also_nope"],
    }
    result = FormsEngineService.validate("mob05_stakeholder", 1, payload)
    paths = [e["path"] for e in result["errors"]]
    assert paths == ["engagement_strategy"], paths
    assert '"nope"' in result["errors"][0]["message"] and '"also_nope"' in result["errors"][0]["message"]


def test_option_list_references_resolve_against_seeded_refdata():
    call_command("seed_option_lists")
    from refdata.services import option_list_codes

    known = option_list_codes()
    for (code, version), (_t, _c, document) in build_documents().items():
        result = validate_render(document, known_option_lists=known)
        assert result["success"], f"{code} v{version}: {result['errors']}"


def test_is_visible_reproduces_every_golden_case():
    cases = json.loads((GOLDEN / "skip_logic_cases.json").read_text())["cases"]
    for case in cases:
        assert is_visible(case["condition"], case["answers"]) is case["expected_visible"], case["name"]


# --------------------------------------------------- render is inert -------- #
def test_render_block_never_affects_payload_validation():
    """The exact payloads accepted before enrichment must stay accepted, and a
    schema violation must still reject — Draft 2020-12 ignores `render`."""
    call_command("seed_form_schemas")
    good = {
        "community": "b6b7a1a0-0000-7000-8000-000000000001",
        "name": "Hadiza Bello",
        "influence_level": "high",
        "interest_level": "low",
        "reason": "Ward head",
        "engagement_strategy": ["meetings"],
    }
    assert FormsEngineService.validate("mob05_stakeholder", 1, good)["success"]
    bad = dict(good, influence_level="ultra")  # not in the enum
    result = FormsEngineService.validate("mob05_stakeholder", 1, bad)
    assert not result["success"]
    assert any(e["path"] == "influence_level" for e in result["errors"])


def test_mob04_schema_now_validates_payloads():
    """mob04 graduated from the permissive skeleton to real validation."""
    call_command("seed_form_schemas")
    assert not FormsEngineService.validate("mob04_community", 1, {})["success"]  # required fields
    ok = {
        "state": "s", "lga": "l", "ward": "w", "settlement_name": "Unguwar Rimi",
        "accessibility_status": "accessible", "security_situation": "stable",
        "structures": [{"structure_type": "schools", "description": "Primary school", "functional": True}],
        "influencers": [{"name": "Mai Unguwa", "influence_level": "high_influence"}],
        "volunteer_count": 3,
    }
    assert FormsEngineService.validate("mob04_community", 1, ok)["success"]
    assert not FormsEngineService.validate("mob04_community", 1, dict(ok, accessibility_status="flying"))["success"]
    # Security situation is a code now, not prose. The free text v1 used to accept
    # ("Stable", "fairly calm") is exactly what could not be counted or filtered,
    # and it is what a handset that has not yet pulled the revised document will
    # send — so the refusal is the thing worth pinning, not the acceptance.
    assert not FormsEngineService.validate("mob04_community", 1, dict(ok, security_situation="Stable"))["success"]


# ------------------------------------------------------- negative suite ----- #
def _min_doc() -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"name": {"type": "string"}, "sex": {"type": "string", "enum": ["male", "female"]}},
        "required": ["name"],
        "render": {
            "contract": "rendering-v1",
            "tool": "T-01",
            "title": {"en": "Test tool", "ha": ""},
            "mode": "form",
            "sections": [
                {"id": "s1", "label": {"en": "Main", "ha": ""}, "fields": [
                    {"id": "name", "widget": "text", "label": {"en": "Name", "ha": ""}},
                    {"id": "sex", "widget": "select_one", "appearance": "segmented", "label": {"en": "Sex", "ha": ""},
                     "options": {"source": "option_list", "code": "sex"}},
                ]},
            ],
            "hidden": [],
        },
    }


def test_min_doc_is_valid():
    assert validate_render(_min_doc())["success"]


@pytest.mark.parametrize(
    "mutate,expected_code",
    [
        (lambda d: d.pop("render"), "RENDER_MISSING"),
        (lambda d: d["render"].update(contract="rendering-v9"), "BAD_CONTRACT"),
        (lambda d: d["render"].update(mode="carousel"), "BAD_MODE"),
        (lambda d: d["render"]["sections"].append(dict(d["render"]["sections"][0])), "DUP_SECTION_ID"),
        (lambda d: d["render"]["sections"][0]["fields"][0].update(id="ghost"), "UNKNOWN_FIELD"),
        (lambda d: d["render"]["sections"][0]["fields"].pop(0), "UNCOVERED_PROPERTY"),
        (lambda d: d["render"]["sections"][0]["fields"].append(dict(d["render"]["sections"][0]["fields"][0])), "DUP_FIELD_ID"),
        (lambda d: d["render"]["sections"][0]["fields"][0].update(widget="hologram"), "BAD_WIDGET"),
        (lambda d: d["render"]["sections"][0]["fields"][1].update(widget="integer"), "WIDGET_TYPE_MISMATCH"),
        (lambda d: d["render"]["sections"][0]["fields"][1].pop("options"), "OPTIONS_REQUIRED"),
        (lambda d: d["render"]["sections"][0]["fields"][1]["options"].update(source="astrology"), "BAD_OPTIONS_SOURCE"),
        (lambda d: d["render"]["sections"][0]["fields"][0].update(visible_when={"field": "sex", "op": "matches", "value": "x"}), "BAD_SKIP_OP"),
        (lambda d: d["render"]["sections"][0]["fields"][1].update(visible_when={"field": "ghost", "op": "eq", "value": 1}), "BAD_SKIP_REF"),
        (lambda d: d["render"]["sections"][0]["fields"][0].update(visible_when={"field": "sex", "op": "eq", "value": "male"}), "REQUIRED_CONDITIONAL"),
        (lambda d: (d["render"]["sections"][0]["fields"].pop(0), d["render"]["hidden"].append("name")), "REQUIRED_HIDDEN"),
        (lambda d: d["render"]["sections"][0]["fields"][0].update(constraints={"accuracy_m": 50}), "BAD_CONSTRAINT"),
        (lambda d: d["render"]["sections"][0]["fields"][0].update(label={"en": ""}), "BAD_LABEL"),
        (lambda d: d["render"]["sections"][0]["fields"][0].update(banana=True), "BAD_FIELD_KEY"),
    ],
)
def test_validator_rejects(mutate, expected_code):
    doc = copy.deepcopy(_min_doc())
    mutate(doc)
    result = validate_render(doc)
    assert not result["success"]
    assert expected_code in _codes(result), f"expected {expected_code}, got {_codes(result)}"


def test_unknown_option_list_rejected_when_refdata_known():
    doc = copy.deepcopy(_min_doc())
    doc["render"]["sections"][0]["fields"][1]["options"]["code"] = "no_such_list"
    result = validate_render(doc, known_option_lists={"sex"})
    assert "UNKNOWN_OPTION_LIST" in _codes(result)


def test_system_mode_must_hide_everything():
    doc = copy.deepcopy(_min_doc())
    doc["required"] = []
    doc["render"]["mode"] = "system"
    doc["render"]["sections"] = []
    doc["render"]["hidden"] = ["name"]  # sex not hidden
    result = validate_render(doc)
    assert "SYSTEM_MODE_SHAPE" in _codes(result)


# ------------------------------------------------------ publication gate ---- #
def test_publish_rejects_render_less_draft():
    user = user_with_permissions(Permission.MANAGE_FORMS)
    draft = FormsEngineService.create_draft(user, "t01_test", {"type": "object", "properties": {"x": {"type": "string"}}})
    assert draft["success"]
    published = FormsEngineService.publish(user, draft["data"]["id"])
    assert not published["success"]
    assert published["error_code"] == "VALIDATION_ERROR"
    assert any(e["code"] == "RENDER_MISSING" for e in published["data"]["errors"])


def test_create_draft_rejects_invalid_render_but_accepts_render_less():
    user = user_with_permissions(Permission.MANAGE_FORMS)
    assert FormsEngineService.create_draft(user, "t02_test", {"type": "object"})["success"]  # render-less draft OK
    bad = copy.deepcopy(_min_doc())
    bad["render"]["mode"] = "carousel"
    result = FormsEngineService.create_draft(user, "t03_test", bad)
    assert not result["success"] and result["error_code"] == "VALIDATION_ERROR"


def test_publish_accepts_contract_valid_draft():
    user = user_with_permissions(Permission.MANAGE_FORMS)
    draft = FormsEngineService.create_draft(user, "t04_test", _min_doc())
    assert draft["success"]
    published = FormsEngineService.publish(user, draft["data"]["id"])
    assert published["success"], published


# (The /sync/schemas ships-render assertion lives in syncapi/tests/
# test_schemas_ship_render.py — syncapi is the higher layer.)


# ------------------------------------------------------- published versions --- #
# A published schema is immutable, so a rule change is a new row. The point of the
# version pin is that tightening a rule can never retroactively invalidate records
# already captured under the looser one (P-QA-5).
def _mob02_payload(**over):
    payload = {
        "name": "Amina Bello",
        "phone": "08031234567",
        "qualifications": ["hnd_bsc"],
        "languages": ["hausa"],
        "experience_band": "5-10",
    }
    payload.update(over)
    return payload


def test_mob02_v2_adds_the_ng_phone_rule_and_leaves_v1_alone():
    docs = build_documents()
    v1 = docs[("mob02_screening", 1)][2]
    v2 = docs[("mob02_screening", 2)][2]

    assert "pattern" not in v1["properties"]["phone"]
    assert v2["properties"]["phone"]["pattern"] == NG_PHONE_PATTERN
    # Nothing else moved: same presentation, same required set, same contract id.
    assert v1["render"] == v2["render"]
    assert v1["required"] == v2["required"]
    assert v2["render"]["contract"] == "rendering-v1"
    assert {k: v for k, v in v1["properties"].items() if k != "phone"} == {k: v for k, v in v2["properties"].items() if k != "phone"}


def test_mob02_v3_adds_discipline_bound_to_the_disciplines_list_and_leaves_v2_alone():
    docs = build_documents()
    v2 = docs[("mob02_screening", 2)][2]
    v3 = docs[("mob02_screening", 3)][2]

    assert "discipline" not in v2["properties"]
    # Bound to the admin-editable list, so no enum is pinned in the document (W-SYS-013).
    assert v3["properties"]["discipline"] == {"type": "string", "description": v3["properties"]["discipline"]["description"]}
    section = next(s for s in v3["render"]["sections"] if s["id"] == "qualification")
    field = next(f for f in section["fields"] if f["id"] == "discipline")
    assert field["widget"] == "select_one"
    assert field["options"] == {"source": "option_list", "code": "disciplines"}
    # Optional, and only the qualification section forks.
    assert v3["required"] == v2["required"]
    assert [s for s in v2["render"]["sections"] if s["id"] != "qualification"] == [s for s in v3["render"]["sections"] if s["id"] != "qualification"]
    assert {k: v for k, v in v3["properties"].items() if k != "discipline"} == v2["properties"]


@pytest.mark.django_db
def test_v3_takes_a_listed_discipline_refuses_an_unlisted_one_and_v2_refuses_the_key():
    call_command("seed_option_lists")
    call_command("seed_form_schemas")

    assert FormsEngineService.validate("mob02_screening", 3, _mob02_payload())["success"]
    assert FormsEngineService.validate("mob02_screening", 3, _mob02_payload(discipline="pharmacy"))["success"]
    unlisted = FormsEngineService.validate("mob02_screening", 3, _mob02_payload(discipline="astrology"))
    assert not unlisted["success"]
    assert any(e["path"] == "discipline" for e in unlisted["errors"]), unlisted["errors"]
    # v2 is unchanged, so a v2 record cannot carry the new key.
    assert not FormsEngineService.validate("mob02_screening", 2, _mob02_payload(discipline="pharmacy"))["success"]


@pytest.mark.django_db
def test_v2_rejects_a_non_nigerian_phone_while_v1_still_accepts_it():
    call_command("seed_option_lists")
    call_command("seed_form_schemas")

    bad = _mob02_payload(phone="12345")
    v1 = FormsEngineService.validate("mob02_screening", 1, bad)
    v2 = FormsEngineService.validate("mob02_screening", 2, bad)

    # The record a device already filed under v1 stays valid — tightening a rule
    # must never invalidate history.
    assert v1["success"], v1
    assert not v2["success"]
    assert any(e["path"] == "phone" for e in v2["errors"]), v2["errors"]
    assert FormsEngineService.validate("mob02_screening", 2, _mob02_payload())["success"]


@pytest.mark.django_db
@pytest.mark.parametrize("phone", ["08031234567", "07011112222", "09098765432"])
def test_v2_accepts_every_valid_ng_prefix(phone):
    call_command("seed_option_lists")
    call_command("seed_form_schemas")
    assert FormsEngineService.validate("mob02_screening", 2, _mob02_payload(phone=phone))["success"]


@pytest.mark.django_db
def test_both_mob02_versions_are_published_so_the_device_can_pick_the_highest():
    call_command("seed_option_lists")
    call_command("seed_form_schemas")
    versions = sorted(FormSchema.objects.filter(code="mob02_screening", published_at__isnull=False).values_list("version", flat=True))
    assert versions == [1, 2, 3]


@pytest.mark.django_db
def test_seeding_twice_publishes_no_extra_versions():
    """The seeder stays idempotent now that it walks more than one version."""
    call_command("seed_option_lists")
    call_command("seed_form_schemas")
    before = FormSchema.objects.count()
    call_command("seed_form_schemas")
    assert FormSchema.objects.count() == before


@pytest.mark.django_db
def test_a_rejection_reaches_the_device_as_the_rule_not_the_regex():
    """A field worker holding a handset cannot act on "does not match '^0[789]...'"."""
    call_command("seed_option_lists")
    call_command("seed_form_schemas")

    result = FormsEngineService.validate("mob02_screening", 2, _mob02_payload(phone="12345"))
    phone_error = next(e for e in result["errors"] if e["path"] == "phone")

    assert phone_error["message"] == "11-digit Nigerian number, e.g. 08012345678."
    # The validator's own text survives for logs and triage.
    assert "does not match" in phone_error["detail"]


@pytest.mark.django_db
def test_a_property_that_says_nothing_about_itself_keeps_the_validator_message():
    call_command("seed_option_lists")
    call_command("seed_form_schemas")

    # `name` rather than a choice field: option codes are checked against refdata
    # now, not by the schema, so their message comes from `_bound_option_errors`
    # (which deliberately does not consult `_property_description` — see there).
    # `name` still fails through jsonschema and still carries no `description`,
    # which is exactly the fallback this test is about.
    result = FormsEngineService.validate("mob02_screening", 2, _mob02_payload(name=""))
    entry = next(e for e in result["errors"] if e["path"] == "name")
    assert "should be non-empty" in entry["message"]
    assert "detail" not in entry
