"""Payload display resolution — the reviewer's read of a captured submission (FR-W-040 §2)."""

import json
from pathlib import Path

import pytest

from forms_engine import display
from projects.tests.factories import make_community
from refdata.tests.factories import OptionItemFactory, OptionListFactory, SettlementFactory, WardFactory

from .factories import FormSchemaFactory

pytestmark = pytest.mark.django_db

GOLDEN = Path(__file__).parent / "golden" / "rendering" / "documents"


def _doc(sections, properties, *, hidden=None, mode="sectioned", tool="t"):
    render = {"contract": "rendering-v1", "tool": tool, "title": {"en": "T", "ha": ""}, "mode": mode, "sections": sections}
    if hidden:
        render["hidden"] = hidden
    return {"type": "object", "properties": properties, "render": render}


def _field(fid, widget, **kw):
    return {"id": fid, "widget": widget, "label": {"en": fid.replace("_", " ").title(), "ha": ""}, **kw}


def _publish(document, *, code="tool_x", version=1):
    return FormSchemaFactory(code=code, version=version, document=document)


def _flat(tree):
    """Every field node in the tree, depth-first."""
    out = []

    def walk(nodes):
        for node in nodes:
            out.append(node)
            walk(node.get("fields", []))
            for item in node.get("items", []):
                walk(item["fields"])

    for section in tree["sections"]:
        walk(section["fields"])
    return out


def _by_id(tree, fid):
    return next(n for n in _flat(tree) if n["id"] == fid)


# --------------------------------------------------------------------------- #
# Resolution
# --------------------------------------------------------------------------- #
def test_reference_ids_resolve_to_names():
    ward = WardFactory(name_en="Rurum")
    settlement = SettlementFactory(ward=ward, name_en="Dawakin Tofa")
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [
            _field("ward", "reference", options={"source": "reference", "entity": "ward"}),
            _field("settlement", "reference", options={"source": "reference", "entity": "settlement"}),
        ]}],
        {"ward": {"type": "string"}, "settlement": {"type": "string"}},
    )
    _publish(doc, code="ref_tool")

    tree = display.describe_payload("ref_tool", 1, {"ward": str(ward.id), "settlement": str(settlement.id)})

    assert _by_id(tree, "ward")["text"] == "Rurum"
    assert _by_id(tree, "ward")["resolved"] is True
    assert _by_id(tree, "ward")["raw"] == str(ward.id)
    assert _by_id(tree, "settlement")["text"] == "Dawakin Tofa"


def test_community_reference_resolves():
    community = make_community(settlement_name="Kwanar Dawaki")
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("community", "reference", options={"source": "reference", "entity": "community"})]}],
        {"community": {"type": "string"}},
    )
    _publish(doc, code="com_tool")

    tree = display.describe_payload("com_tool", 1, {"community": str(community.id)})
    assert _by_id(tree, "community")["text"] == "Kwanar Dawaki"


def test_option_codes_resolve_to_labels():
    option_list = OptionListFactory(code="accessibility_status")
    OptionItemFactory(option_list=option_list, code="seasonal", label_en="Seasonal access")
    OptionItemFactory(option_list=option_list, code="all_year", label_en="All-year access")
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [
            _field("access", "select_one", options={"source": "option_list", "code": "accessibility_status"}),
            _field("routes", "select_multi", options={"source": "option_list", "code": "accessibility_status"}),
        ]}],
        {"access": {"type": "string"}, "routes": {"type": "array"}},
    )
    _publish(doc, code="opt_tool")

    tree = display.describe_payload("opt_tool", 1, {"access": "seasonal", "routes": ["seasonal", "all_year"]})

    assert _by_id(tree, "access")["text"] == "Seasonal access"
    assert _by_id(tree, "routes")["text"] == "Seasonal access, All-year access"
    assert _by_id(tree, "routes")["values"] == [
        {"raw": "seasonal", "text": "Seasonal access"},
        {"raw": "all_year", "text": "All-year access"},
    ]


def test_retired_option_still_renders_its_label():
    """An answer captured against an option since deactivated must still read as
    the label the capturer saw, not fall back to a bare code."""
    option_list = OptionListFactory(code="retired_list")
    OptionItemFactory(option_list=option_list, code="old", label_en="Old choice", active=False)
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("pick", "select_one", options={"source": "option_list", "code": "retired_list"})]}],
        {"pick": {"type": "string"}},
    )
    _publish(doc, code="retired_tool")

    assert _by_id(display.describe_payload("retired_tool", 1, {"pick": "old"}), "pick")["text"] == "Old choice"


def test_inline_options_resolve_without_a_query():
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [
            _field("pick", "select_one", options={"source": "inline", "items": [{"code": "a", "label": {"en": "Alpha", "ha": ""}}]})
        ]}],
        {"pick": {"type": "string"}},
    )
    _publish(doc, code="inline_tool")

    assert _by_id(display.describe_payload("inline_tool", 1, {"pick": "a"}), "pick")["text"] == "Alpha"


def test_labels_and_order_come_from_the_render_block():
    doc = _doc(
        [
            {"id": "second", "label": {"en": "Second section", "ha": ""}, "fields": [_field("b", "text")]},
            {"id": "first", "label": {"en": "First section", "ha": ""}, "fields": [_field("a", "text")]},
        ],
        {"a": {"type": "string"}, "b": {"type": "string"}},
    )
    _publish(doc, code="order_tool")

    # Payload insertion order is a/b; the render block says b's section comes first.
    tree = display.describe_payload("order_tool", 1, {"a": "1", "b": "2"})
    assert [s["id"] for s in tree["sections"]] == ["second", "first"]
    assert tree["sections"][0]["fields"][0]["label"] == {"en": "B", "ha": ""}


# --------------------------------------------------------------------------- #
# Structure
# --------------------------------------------------------------------------- #
def test_repeatable_group_renders_one_item_per_row():
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [
            _field("structures", "repeatable_group", item_label_field="description", fields=[_field("description", "text"), _field("functional", "yes_no")])
        ]}],
        {"structures": {"type": "array"}},
    )
    _publish(doc, code="rep_tool")

    tree = display.describe_payload("rep_tool", 1, {"structures": [{"description": "Borehole", "functional": True}, {"description": "Clinic", "functional": False}]})
    node = _by_id(tree, "structures")

    assert node["count"] == 2
    assert [i["label"] for i in node["items"]] == ["Borehole", "Clinic"]
    assert node["items"][0]["fields"][1]["text"] == "Yes"
    assert node["items"][1]["fields"][1]["text"] == "No"


def test_item_label_uses_the_resolved_option_not_the_code():
    """A card titled by a select_one must read "bOPV", never "bopv" — which is
    only possible if titles are computed after resolution."""
    option_list = OptionListFactory(code="vaccine_types")
    OptionItemFactory(option_list=option_list, code="bopv", label_en="bOPV")
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [
            _field("vaccines", "repeatable_group", item_label_field="vaccine", fields=[_field("vaccine", "select_one", options={"source": "option_list", "code": "vaccine_types"})])
        ]}],
        {"vaccines": {"type": "array"}},
    )
    _publish(doc, code="vax_tool")

    tree = display.describe_payload("vax_tool", 1, {"vaccines": [{"vaccine": "bopv"}]})
    assert _by_id(tree, "vaccines")["items"][0]["label"] == "bOPV"


def test_group_binds_its_property_not_its_id():
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [
            {"id": "identifiers_block", "property": "identifiers", "widget": "group", "label": {"en": "IDs", "ha": ""}, "fields": [_field("team_code", "text")]}
        ]}],
        {"identifiers": {"type": "object"}},
    )
    _publish(doc, code="grp_tool")

    tree = display.describe_payload("grp_tool", 1, {"identifiers": {"team_code": "T-14"}})
    assert _by_id(tree, "team_code")["text"] == "T-14"
    assert tree["extra"] == []


def test_several_groups_sharing_one_property_produce_no_spurious_extras():
    """mob09 binds six groups to the single `sections` property, each rendering a
    subset of its keys. A leftover is only a key that *no* binder claimed."""
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [
            {"id": "sections_health", "property": "sections", "widget": "group", "label": {"en": "Health", "ha": ""}, "fields": [_field("clinic", "text")]},
            {"id": "sections_wash", "property": "sections", "widget": "group", "label": {"en": "WASH", "ha": ""}, "fields": [_field("borehole", "text")]},
        ]}],
        {"sections": {"type": "object"}},
    )
    _publish(doc, code="mob09_like")

    tree = display.describe_payload("mob09_like", 1, {"sections": {"clinic": "yes", "borehole": "no", "stray": "?"}})
    assert tree["extra"] == [{"key": "sections.stray", "value": "?"}]


def test_hidden_properties_are_surfaced_not_dropped():
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("a", "text")]}],
        {"a": {"type": "string"}, "weightset_version": {"type": "string"}},
        hidden=["weightset_version"],
    )
    _publish(doc, code="hidden_tool")

    tree = display.describe_payload("hidden_tool", 1, {"a": "x", "weightset_version": "v3"})
    assert tree["system"] == [{"key": "weightset_version", "value": "v3"}]
    assert tree["extra"] == []


def test_unrendered_payload_keys_land_in_extra():
    doc = _doc([{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("a", "text")]}], {"a": {"type": "string"}})
    _publish(doc, code="extra_tool")

    tree = display.describe_payload("extra_tool", 1, {"a": "x", "legacy_note": "kept"})
    assert tree["extra"] == [{"key": "legacy_note", "value": "kept"}]


def test_geo_point_renders_readable_coordinates():
    doc = _doc([{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("gps", "geo_point")]}], {"gps": {"type": "object"}})
    _publish(doc, code="geo_tool")

    node = _by_id(display.describe_payload("geo_tool", 1, {"gps": {"lat": 9.05713, "lng": 7.49508, "accuracy_m": 12}}), "gps")
    assert node["text"] == "9.05713, 7.49508 (±12 m)"
    assert node["geo"]["accuracy_m"] == 12


@pytest.mark.parametrize(
    "value,expected",
    [
        ({"start": "2026-08-24", "end": "2026-08-30"}, "2026-08-24 – 2026-08-30"),
        ({"start": "2026-08", "end": "2026-08"}, "2026-08"),
        ({"start": "2026-08", "end": ""}, "2026-08"),
    ],
)
def test_date_range_renders_as_one_readable_range(value, expected):
    """A weekly report's period and a roadmap's month timeline share one shape
    (contract §4); a reviewer should read a range, not a dict repr."""
    doc = _doc([{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("period", "date_range", appearance="week")]}], {"period": {"type": "object"}})
    _publish(doc, code="range_tool")

    node = _by_id(display.describe_payload("range_tool", 1, {"period": value}), "period")
    assert node["text"] == expected
    assert node["state"] == "answered"


# --------------------------------------------------------------------------- #
# Falsy answers, emptiness, skip logic
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("value,expected", [(0, "0"), (False, "No"), (True, "Yes")])
def test_falsy_answers_are_answered_not_empty(value, expected):
    """0 and False are answers. Treating them as empty would show a reviewer a
    dash where the capturer recorded a real zero or a real "No"."""
    doc = _doc([{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("v", "integer")]}], {"v": {}})
    _publish(doc, code=f"falsy_{str(value)}")

    node = _by_id(display.describe_payload(f"falsy_{str(value)}", 1, {"v": value}), "v")
    assert node["state"] == "answered"
    assert node["text"] == expected


def test_a_boolean_answer_against_an_option_list_is_not_flagged_unresolved():
    """`yes_no` binds ("boolean", "string"). A document that pairs the boolean form
    with an option list must not have its True rendered as an unresolved code."""
    option_list = OptionListFactory(code="yes_no")
    OptionItemFactory(option_list=option_list, code="yes", label_en="Yes")
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("open", "yes_no", options={"source": "option_list", "code": "yes_no"})]}],
        {"open": {"type": "boolean"}},
    )
    _publish(doc, code="bool_opt")

    node = _by_id(display.describe_payload("bool_opt", 1, {"open": True}), "open")
    assert node["text"] == "Yes"
    assert node["resolved"] is True


def test_absent_and_blank_answers_are_empty():
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("a", "text"), _field("b", "text"), _field("c", "select_multi", options={"source": "inline", "items": []})]}],
        {"a": {"type": "string"}, "b": {"type": "string"}, "c": {"type": "array"}},
    )
    _publish(doc, code="empty_tool")

    tree = display.describe_payload("empty_tool", 1, {"b": "", "c": []})
    assert _by_id(tree, "a")["state"] == "empty"
    assert _by_id(tree, "b")["state"] == "empty"
    assert _by_id(tree, "c")["state"] == "empty"


def test_field_hidden_by_skip_logic_is_marked_hidden():
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [
            _field("has_clinic", "yes_no"),
            _field("clinic_name", "text", visible_when={"field": "has_clinic", "op": "eq", "value": True}),
        ]}],
        {"has_clinic": {"type": "boolean"}, "clinic_name": {"type": "string"}},
    )
    _publish(doc, code="skip_tool")

    tree = display.describe_payload("skip_tool", 1, {"has_clinic": False})
    assert _by_id(tree, "clinic_name")["state"] == "hidden"


def test_hidden_field_that_kept_a_value_still_shows_it():
    """The contract clears a hidden field before submit. When one survived anyway,
    that discrepancy is the reviewer's business — never silently dropped."""
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [
            _field("has_clinic", "yes_no"),
            _field("clinic_name", "text", visible_when={"field": "has_clinic", "op": "eq", "value": True}),
        ]}],
        {"has_clinic": {"type": "boolean"}, "clinic_name": {"type": "string"}},
    )
    _publish(doc, code="skip_leak")

    node = _by_id(display.describe_payload("skip_leak", 1, {"has_clinic": False, "clinic_name": "Ghost clinic"}), "clinic_name")
    assert node["state"] == "hidden"
    assert node["text"] == "Ghost clinic"


def test_child_skip_logic_reads_sibling_children_not_top_level():
    """Contract §6: a repeatable child's condition names sibling child fields.
    Evaluating it against the top-level answers would silently change the outcome."""
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [
            _field("flag", "yes_no"),
            _field("rows", "repeatable_group", fields=[_field("flag", "yes_no"), _field("detail", "text", visible_when={"field": "flag", "op": "eq", "value": True})]),
        ]}],
        {"flag": {"type": "boolean"}, "rows": {"type": "array"}},
    )
    _publish(doc, code="scope_tool")

    # Top level says False; the row says True. The row's own answer must win.
    tree = display.describe_payload("scope_tool", 1, {"flag": False, "rows": [{"flag": True, "detail": "shown"}]})
    row_detail = _by_id(tree, "rows")["items"][0]["fields"][1]
    assert row_detail["state"] == "answered"
    assert row_detail["text"] == "shown"


# --------------------------------------------------------------------------- #
# Version binding
# --------------------------------------------------------------------------- #
def test_display_binds_to_the_capture_version_not_the_latest():
    """P-QA-5: a v1 answer must never be read through v2's labels."""
    v1 = _doc([{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("q", "text")]}], {"q": {"type": "string"}})
    v1["render"]["sections"][0]["fields"][0]["label"] = {"en": "Original wording", "ha": ""}
    v2 = json.loads(json.dumps(v1))
    v2["render"]["sections"][0]["fields"][0]["label"] = {"en": "Reworded in v2", "ha": ""}
    _publish(v1, code="versioned", version=1)
    _publish(v2, code="versioned", version=2)

    assert _by_id(display.describe_payload("versioned", 1, {"q": "a"}), "q")["label"]["en"] == "Original wording"
    assert _by_id(display.describe_payload("versioned", 2, {"q": "a"}), "q")["label"]["en"] == "Reworded in v2"


# --------------------------------------------------------------------------- #
# Degradation — every one of these must render, never raise
# --------------------------------------------------------------------------- #
def test_unregistered_entity_degrades_to_the_raw_id():
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("thing", "reference", options={"source": "reference", "entity": "not_a_real_entity"})]}],
        {"thing": {"type": "string"}},
    )
    _publish(doc, code="unreg_tool")

    node = _by_id(display.describe_payload("unreg_tool", 1, {"thing": "abc-123"}), "thing")
    assert node["text"] == "abc-123"
    assert node["resolved"] is False


def test_a_resolver_that_raises_degrades_to_the_raw_id(monkeypatch):
    def boom(ids):
        raise RuntimeError("resolver exploded")

    monkeypatch.setitem(display._ENTITY_RESOLVERS, "ward", boom)
    ward = WardFactory(name_en="Rurum")
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("ward", "reference", options={"source": "reference", "entity": "ward"})]}],
        {"ward": {"type": "string"}},
    )
    _publish(doc, code="boom_tool")

    node = _by_id(display.describe_payload("boom_tool", 1, {"ward": str(ward.id)}), "ward")
    assert node["text"] == str(ward.id)
    assert node["resolved"] is False


def test_a_reference_pointing_at_a_deleted_row_degrades():
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("ward", "reference", options={"source": "reference", "entity": "ward"})]}],
        {"ward": {"type": "string"}},
    )
    _publish(doc, code="dangling_tool")

    node = _by_id(display.describe_payload("dangling_tool", 1, {"ward": "0190f3a1-77c4-7a3d-9f10-b2e5cc001111"}), "ward")
    assert node["resolved"] is False
    assert node["text"] == "0190f3a1-77c4-7a3d-9f10-b2e5cc001111"


def test_unknown_widget_renders_as_a_scalar():
    """Contract §4: an unknown widget from a future v1.x degrades, never crashes."""
    doc = _doc([{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [_field("v", "some_future_widget")]}], {"v": {}})
    _publish(doc, code="future_tool")

    node = _by_id(display.describe_payload("future_tool", 1, {"v": "value"}), "v")
    assert node["kind"] == "scalar"
    assert node["text"] == "value"


def test_missing_schema_and_missing_render_block_report_unavailable():
    assert display.describe_payload("nope", 1, {"a": 1})["unavailable"] == "NO_SCHEMA"

    _publish({"type": "object", "properties": {}}, code="norender")
    assert display.describe_payload("norender", 1, {"a": 1})["unavailable"] == "NO_RENDER_BLOCK"


def test_an_unexpected_failure_reports_unavailable_rather_than_raising(monkeypatch):
    monkeypatch.setattr(display, "_describe", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("kaboom")))
    tree = display.describe_payload("anything", 1, {})
    assert tree["unavailable"] == "DISPLAY_ERROR"
    assert tree["sections"] == []


# --------------------------------------------------------------------------- #
# Performance
# --------------------------------------------------------------------------- #
def test_query_count_does_not_grow_with_repeatable_rows(django_assert_num_queries):
    ward = WardFactory(name_en="Rurum")
    option_list = OptionListFactory(code="structure_type")
    OptionItemFactory(option_list=option_list, code="clinic", label_en="Clinic")
    doc = _doc(
        [{"id": "s", "label": {"en": "S", "ha": ""}, "fields": [
            _field("rows", "repeatable_group", fields=[
                _field("ward", "reference", options={"source": "reference", "entity": "ward"}),
                _field("kind", "select_one", options={"source": "option_list", "code": "structure_type"}),
            ])
        ]}],
        {"rows": {"type": "array"}},
    )
    _publish(doc, code="perf_tool")

    def payload(n):
        return {"rows": [{"ward": str(ward.id), "kind": "clinic"} for _ in range(n)]}

    with django_assert_num_queries(3) as captured:
        display.describe_payload("perf_tool", 1, payload(1))
    with django_assert_num_queries(len(captured)):
        display.describe_payload("perf_tool", 1, payload(40))


# --------------------------------------------------------------------------- #
# The golden corpus — the documents mobile renders from
# --------------------------------------------------------------------------- #
def test_mob09s_six_groups_over_one_property_all_render():
    """The shared-property case against the real shipped document, not a stand-in.
    mob09 binds six groups to `sections`, 24 children between them; every one has
    to render, and none of them may show up as a leftover."""
    document = json.loads((GOLDEN / "mob09_needs.v1.json").read_text())
    _publish(document, code="mob09_needs", version=1)

    binders = [f for s in document["render"]["sections"] for f in s["fields"] if f.get("property") == "sections"]
    children = [c["id"] for f in binders for c in f["fields"]]
    assert len(binders) == 6 and len(children) == 24

    # `hf_functional` is gated on `hf_available == "yes"` — answer it so the whole
    # set is visible, which also exercises skip logic inside a shared-property group.
    payload = {"sections": {child: "answered" for child in children}}
    payload["sections"]["hf_available"] = "yes"
    tree = display.describe_payload("mob09_needs", 1, payload)

    assert tree["extra"] == []
    rendered = {n["id"] for n in _flat(tree) if n.get("state") == "answered"}
    assert set(children) <= rendered

    # And with the gate closed, the dependent child is marked hidden rather than lost.
    payload["sections"]["hf_available"] = "no"
    gated = display.describe_payload("mob09_needs", 1, payload)
    assert _by_id(gated, "hf_functional")["state"] == "hidden"

    # And a key no binder claims is still surfaced rather than swallowed.
    payload["sections"]["stray_key"] = "?"
    assert display.describe_payload("mob09_needs", 1, payload)["extra"] == [{"key": "sections.stray_key", "value": "?"}]


@pytest.mark.parametrize("path", sorted(GOLDEN.glob("*.json")), ids=lambda p: p.stem)
def test_every_golden_document_renders(path):
    """Each shipped document must produce a tree, with every JSON-Schema property
    accounted for — rendered, hidden, or (never) silently dropped."""
    document = json.loads(path.read_text())
    code, version = path.stem.rsplit(".v", 1)
    _publish(document, code=code, version=int(version))

    # A payload holding one plausible value per top-level property.
    payload = {}
    for prop, schema in (document.get("properties") or {}).items():
        kind = schema.get("type")
        payload[prop] = {"array": [], "object": {}, "integer": 1, "number": 1.0, "boolean": True}.get(kind, "x")

    tree = display.describe_payload(code, int(version), payload)

    assert tree["unavailable"] is None
    assert tree["extra"] == [], f"{path.stem} left payload keys unaccounted for"

    rendered = {n["id"] for n in _flat(tree)}
    hidden = set(document["render"].get("hidden", []))
    bound = {f.get("property", f["id"]) for s in document["render"]["sections"] for f in s["fields"]}
    assert set(document.get("properties", {})) <= (bound | hidden | rendered)
