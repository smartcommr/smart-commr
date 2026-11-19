"""
Rendering contract v1 (P-ADR-004, architecture §7.2) — pure module, no models.

A published form document = JSON Schema (the validation truth, consumed by
Draft202012Validator in services.validate) + a sibling top-level ``render``
block (the presentation truth, consumed by the Flutter renderer and the web
preview). This module owns:

  * the contract vocabularies (widgets, appearances, constraints, keyboards,
    reference entities, skip-logic operators) — exported to the golden corpus
    as ``widget_matrix.json`` so mobile consumes them as data;
  * ``validate_render(document)`` — the publication-time consistency check
    between the two halves (machine error codes; enforced by publish and the
    seed command, advisory for drafts);
  * ``is_visible(condition, answers)`` — the executable reference
    implementation of skip-logic semantics, pinned by
    tests/golden/rendering/skip_logic_cases.json and reproduced by mobile.

The full normative spec is docs/rendering-contract-v1.md (frozen; additive
changes only within v1 — breaking changes bump the contract id).
"""

from typing import Any, Optional

CONTRACT_ID = "rendering-v1"

MODES = ("wizard", "sectioned", "form", "system")

# widget → JSON-Schema types it may bind to (None = property may omit "type").
# "*" = any type (computed/system-filled values).
WIDGET_TYPES: dict[str, tuple] = {
    "text": ("string",),
    "longtext": ("string",),
    "integer": ("integer",),
    "decimal": ("number", "integer"),
    "phone": ("string",),
    "email": ("string",),
    "date": ("string",),
    "datetime": ("string",),
    # One property holding `{"start", "end"}` — MOB-18's timeline (W-MOB18-020).
    # Reserved since v1 and first used in phase 33; the object shape is what makes a
    # range one field rather than two, so a renderer can keep the two halves in one
    # control and refuse an end before a start.
    "date_range": ("object",),
    "select_one": ("string",),
    "select_multi": ("array",),
    "yes_no": ("boolean", "string"),
    "geo_point": ("object",),
    "photo": ("string",),
    "voice_note": ("string",),
    "signature": ("string",),
    "reference": ("string",),
    "repeatable_group": ("array",),
    "group": ("object",),
    "computed": ("*",),
}

WIDGET_APPEARANCES: dict[str, tuple] = {
    "select_one": ("segmented", "tiles", "dropdown"),
    "select_multi": ("tiles",),
    # `counter_sequence` (v1 additive, REP-07): auto-numbered one-card-per-item
    # counter flow with a persistent running-totals bar (M-REP-001).
    "repeatable_group": ("card_list", "step_per_item", "preset_items", "counter_sequence"),
    # `stepper` (v1 additive, REP-07): large −/+ target instead of a keypad.
    "integer": ("stepper",),
    # `month` (v1 additive, MOB-18): month granularity, `YYYY-MM`. A transition
    # roadmap's timeline is a month range in the workbook and the web grid renders it
    # as two `month` inputs, so a day picker would invite a precision the plan does
    # not carry. Absent, a `date_range` is full dates.
    #
    # `week` (v1 additive, REP-01): one ISO week, stored as the **full dates** of its
    # Monday and Sunday — `{start: "2026-08-24", end: "2026-08-30"}`. The payload is
    # therefore indistinguishable from an unadorned `date_range`, so the server,
    # the facts builders and the payload display need no week parsing at all; the
    # appearance only changes the control (one tap picks the week). A `text` with
    # a `YYYY-Www` pattern was rejected — typing an ISO week on a keypad is hostile
    # in any language — and so was "any day of the week, snapped server-side",
    # because two workers picking two days of the same week would never see that
    # they had filed the same period.
    "date_range": ("month", "week"),
    # `month` (v1 additive, REP-02): a single month, `YYYY-MM`. A reporting month is
    # one value; a `date_range` at month granularity would show From/To for it.
    "date": ("month",),
}

# constraint key → widgets it may appear on.
CONSTRAINT_WIDGETS: dict[str, tuple] = {
    "accuracy_m": ("geo_point",),
    "max_seconds": ("voice_note",),
    "min": ("integer", "decimal", "date", "datetime"),
    "max": ("integer", "decimal", "date", "datetime"),
    "max_length": ("text", "longtext"),
    # `max_field` (v1 additive, REP-07 v2): the value of a **sibling** field caps this
    # one — `children_immunized` may not exceed `children_u5` on the same household
    # card. Renderers that know it clamp the stepper at the source; ones that do not
    # ignore it, and the cross-check still refuses the record at submit (M-REP-002).
    "max_field": ("integer", "decimal"),
}

KEYBOARDS = ("numeric", "phone", "email", "text")

# `dip_day` (v1 additive, REP-06/07): the device picks from the cached
# `dip_schedule` inbox payload — which is also what context-gates the tiles (M-REP-004).
# `dip` (v1 additive, MOB-13 day plan): the plan *header*, picked from the cached
# `dip_plans` inbox payload — every plan in scope, whatever its status, because a
# team files its days against a header before the supervisor approves the plan.
REFERENCE_ENTITIES = ("state", "lga", "ward", "settlement", "community", "organization", "health_facility", "stakeholder", "submission", "dip_day", "dip")

SKIP_OPS = ("eq", "ne", "in", "not_in", "gte", "lte", "contains", "is_answered")

OPTION_SOURCES = ("option_list", "reference", "inline")

# Widgets that must carry an options block.
OPTION_WIDGETS = ("select_one", "select_multi", "reference")

# Field keys the contract allows (anything else is an error — additive evolution
# happens through the contract doc's reserved keys, not ad-hoc).
FIELD_KEYS = frozenset(
    {"id", "property", "widget", "appearance", "label", "help", "pictogram", "voice_help", "options", "visible_when", "constraints", "keyboard", "item_label_field", "fields", "rule"}
)
SECTION_KEYS = frozenset({"id", "label", "pictogram", "voice_help", "fields"})
RENDER_KEYS = frozenset({"contract", "tool", "title", "mode", "sections", "hidden"})


def widget_matrix() -> dict:
    """The vocabulary as data — exported verbatim to the golden corpus so the
    mobile renderer consumes the same tables this validator enforces."""
    return {
        "contract": CONTRACT_ID,
        "modes": list(MODES),
        "widgets": {
            w: {"json_schema_types": list(t), "appearances": list(WIDGET_APPEARANCES.get(w, ())), "constraints": [c for c, ws in CONSTRAINT_WIDGETS.items() if w in ws]}
            for w, t in WIDGET_TYPES.items()
        },
        "keyboards": list(KEYBOARDS),
        "reference_entities": list(REFERENCE_ENTITIES),
        "skip_ops": list(SKIP_OPS),
        "option_sources": list(OPTION_SOURCES),
    }


# --------------------------------------------------------------------------- #
# Skip logic — reference evaluator (semantics pinned by skip_logic_cases.json)
# --------------------------------------------------------------------------- #
def is_visible(condition: Optional[dict], answers: dict) -> bool:
    """Evaluate a ``visible_when`` condition against an answers dict.

    No condition → visible. Missing answers evaluate as None (so ``eq`` fails,
    ``ne`` succeeds, ``is_answered`` is False). Combinators nest one level in
    v1 (validated at publish time, tolerated here)."""
    if not condition:
        return True
    if "all" in condition:
        return all(is_visible(c, answers) for c in condition["all"])
    if "any" in condition:
        return any(is_visible(c, answers) for c in condition["any"])

    value = answers.get(condition.get("field"))
    op = condition.get("op")
    target = condition.get("value")
    if op == "eq":
        return value == target
    if op == "ne":
        return value != target
    if op == "in":
        return value in (target or [])
    if op == "not_in":
        return value not in (target or [])
    if op == "gte":
        return value is not None and target is not None and value >= target
    if op == "lte":
        return value is not None and target is not None and value <= target
    if op == "contains":
        return isinstance(value, (list, str)) and target in value
    if op == "is_answered":
        return value not in (None, "", [])
    return False  # unknown op: fail closed (validator rejects it at publish)


# --------------------------------------------------------------------------- #
# validate_render — the publication gate
# --------------------------------------------------------------------------- #
class _Report:
    def __init__(self):
        self.errors: list[dict] = []
        self.warnings: list[dict] = []

    def error(self, path: str, code: str, message: str):
        self.errors.append({"path": path, "code": code, "message": message})

    def warn(self, path: str, code: str, message: str):
        self.warnings.append({"path": path, "code": code, "message": message})

    def result(self) -> dict:
        return {"success": not self.errors, "errors": self.errors, "warnings": self.warnings}


def _check_label(obj: dict, path: str, r: _Report, key: str = "label"):
    label = obj.get(key)
    if not isinstance(label, dict) or "en" not in label or "ha" not in label:
        r.error(path, "BAD_LABEL", f"{key} must be an object with 'en' and 'ha' keys.")
        return
    if not (label["en"] or "").strip():
        r.error(path, "BAD_LABEL", f"{key}.en must not be empty.")
    if not (label["ha"] or "").strip():
        r.warn(path, "UNTRANSLATED", f"{key}.ha is empty (falls back to en).")


def _check_condition(cond: Any, path: str, known_ids: set, r: _Report, depth: int = 0):
    if not isinstance(cond, dict):
        r.error(path, "BAD_SKIP_OP", "visible_when must be an object.")
        return
    if "all" in cond or "any" in cond:
        if depth >= 1:
            r.error(path, "BAD_SKIP_OP", "all/any combinators nest at most one level in v1.")
            return
        for i, sub in enumerate(cond.get("all") or cond.get("any") or []):
            _check_condition(sub, f"{path}[{i}]", known_ids, r, depth + 1)
        return
    if cond.get("op") not in SKIP_OPS:
        r.error(path, "BAD_SKIP_OP", f"op must be one of {SKIP_OPS}.")
    if cond.get("field") not in known_ids:
        r.error(path, "BAD_SKIP_REF", f"visible_when.field '{cond.get('field')}' is not a field in this scope.")


def _schema_types(prop_schema: dict) -> tuple:
    t = prop_schema.get("type")
    if t is None:
        return ()
    return tuple(t) if isinstance(t, list) else (t,)


def _check_field(field: dict, path: str, properties: Optional[dict], required: set, scope_ids: set, known_option_lists: Optional[set], open_scope: bool, r: _Report):
    """Validate one field entry against the JSON-Schema properties of its scope.

    ``open_scope`` — the scope's object schema declares no properties (open
    object escape hatch): existence checks downgrade to warnings and type
    checks are skipped."""
    unknown = set(field.keys()) - FIELD_KEYS
    if unknown:
        r.error(path, "BAD_FIELD_KEY", f"Unknown field keys: {sorted(unknown)}.")

    fid = field.get("id")
    widget = field.get("widget")
    target = field.get("property", fid)  # group/repeatable may bind a different property

    if not fid:
        r.error(path, "UNKNOWN_FIELD", "Field is missing 'id'.")
        return
    if "property" in field and widget not in ("group", "repeatable_group"):
        r.error(path, "BAD_FIELD_KEY", "'property' is only allowed on group/repeatable_group fields.")

    prop_schema = None
    if properties is not None and target in properties:
        prop_schema = properties[target]
    elif open_scope:
        r.warn(path, "UNKNOWN_FIELD", f"'{target}' not declared in the (open) object schema — render is authoritative here.")
    else:
        r.error(path, "UNKNOWN_FIELD", f"'{target}' does not exist in the JSON-Schema properties of this scope.")

    # Widget + type pairing.
    if widget not in WIDGET_TYPES:
        r.error(path, "BAD_WIDGET", f"Unknown widget '{widget}'.")
    elif prop_schema is not None and WIDGET_TYPES[widget] != ("*",):
        types = _schema_types(prop_schema)
        if types and not set(types) & set(WIDGET_TYPES[widget]):
            r.error(path, "WIDGET_TYPE_MISMATCH", f"Widget '{widget}' cannot bind JSON-Schema type {list(types)}.")

    # Appearance / keyboard / constraints vocabularies.
    if "appearance" in field and field["appearance"] not in WIDGET_APPEARANCES.get(widget, ()):
        r.error(path, "BAD_CONSTRAINT", f"appearance '{field['appearance']}' is not valid for widget '{widget}'.")
    if "keyboard" in field and field["keyboard"] not in KEYBOARDS:
        r.error(path, "BAD_CONSTRAINT", f"keyboard must be one of {KEYBOARDS}.")
    for key in field.get("constraints", {}):
        if widget not in CONSTRAINT_WIDGETS.get(key, ()):
            r.error(path, "BAD_CONSTRAINT", f"constraint '{key}' is not valid on widget '{widget}'.")

    _check_label(field, path, r)

    # Options.
    options = field.get("options")
    if widget in OPTION_WIDGETS and not options:
        r.error(path, "OPTIONS_REQUIRED", f"Widget '{widget}' requires an options block.")
    if options:
        source = options.get("source")
        if source not in OPTION_SOURCES:
            r.error(path, "BAD_OPTIONS_SOURCE", f"options.source must be one of {OPTION_SOURCES}.")
        elif source == "option_list":
            code = options.get("code")
            if known_option_lists is not None and code not in known_option_lists:
                r.error(path, "UNKNOWN_OPTION_LIST", f"Option list '{code}' is not seeded in reference data.")
            elif prop_schema is not None:
                enum = prop_schema.get("enum") or (prop_schema.get("items") or {}).get("enum")
                if not enum:
                    r.warn(path, "ENUM_OPTION_DRIFT", "Property carries no enum — option codes are unvalidated by JSON Schema.")
        elif source == "reference":
            if options.get("entity") not in REFERENCE_ENTITIES:
                r.error(path, "BAD_REFERENCE_ENTITY", f"entity must be one of {REFERENCE_ENTITIES}.")
            if options.get("parent_field") and options["parent_field"] not in scope_ids:
                r.error(path, "BAD_SKIP_REF", f"parent_field '{options['parent_field']}' is not a field in this scope.")
        elif source == "inline":
            r.warn(path, "INLINE_OPTIONS", "Inline options bypass reference data — prefer an option_list.")
            for i, item in enumerate(options.get("items") or []):
                if "code" not in item:
                    r.error(f"{path}.options.items[{i}]", "BAD_OPTIONS_SOURCE", "Inline option items need a 'code'.")
                else:
                    _check_label(item, f"{path}.options.items[{i}]", r)

    # Skip logic.
    if "visible_when" in field:
        if fid in required:
            r.error(path, "REQUIRED_CONDITIONAL", "A JSON-Schema-required field may not be conditionally visible (v1).")
        _check_condition(field["visible_when"], f"{path}.visible_when", scope_ids, r)

    # Children (repeatable_group over array-of-object, group over object).
    if widget in ("group", "repeatable_group"):
        children = field.get("fields") or []
        if not children:
            r.error(path, "UNKNOWN_FIELD", f"Widget '{widget}' requires child 'fields'.")
            return
        if widget == "repeatable_group":
            item_schema = (prop_schema or {}).get("items") or {}
        else:
            item_schema = prop_schema or {}
        child_props = item_schema.get("properties")
        child_required = set(item_schema.get("required", []))
        child_open = child_props is None
        child_ids = {c.get("id") for c in children}
        if field.get("item_label_field") and field["item_label_field"] not in child_ids:
            r.error(path, "BAD_FIELD_KEY", f"item_label_field '{field['item_label_field']}' is not a child field.")
        seen = set()
        for i, child in enumerate(children):
            cid = child.get("id")
            if cid in seen:
                r.error(f"{path}.fields[{i}]", "DUP_FIELD_ID", f"Duplicate child field id '{cid}'.")
            seen.add(cid)
            _check_field(child, f"{path}.fields[{i}]", child_props, child_required, child_ids, known_option_lists, child_open, r)
        if child_props is not None:
            uncovered = set(child_props.keys()) - seen
            if uncovered:
                r.warn(path, "UNCOVERED_PROPERTY", f"Declared item properties not rendered: {sorted(uncovered)}.")
    elif "fields" in field:
        r.error(path, "BAD_FIELD_KEY", "Only group/repeatable_group fields may carry child 'fields'.")
    if widget == "computed" and not field.get("rule"):
        r.error(path, "BAD_CONSTRAINT", "computed fields must name their shared 'rule'.")


def validate_render(document: dict, *, known_option_lists: Optional[set] = None) -> dict:
    """Publication-time consistency check between the JSON Schema and its
    ``render`` block. Returns {"success", "errors": [{path, code, message}],
    "warnings": [...]}. ``known_option_lists=None`` skips refdata existence
    checks (pure/offline use)."""
    r = _Report()
    render = document.get("render")
    if not isinstance(render, dict):
        r.error("render", "RENDER_MISSING", "Document has no render block.")
        return r.result()

    unknown = set(render.keys()) - RENDER_KEYS
    if unknown:
        r.error("render", "BAD_FIELD_KEY", f"Unknown render keys: {sorted(unknown)}.")
    if render.get("contract") != CONTRACT_ID:
        r.error("render.contract", "BAD_CONTRACT", f"contract must be '{CONTRACT_ID}'.")
    mode = render.get("mode")
    if mode not in MODES:
        r.error("render.mode", "BAD_MODE", f"mode must be one of {MODES}.")
    if not render.get("tool"):
        r.error("render.tool", "BAD_CONTRACT", "render.tool (display tool code) is required.")
    _check_label(render, "render", r, key="title")

    properties: dict = document.get("properties") or {}
    required = set(document.get("required", []))
    hidden = render.get("hidden", [])
    sections = render.get("sections", [])

    for h in hidden:
        if h not in properties:
            r.error("render.hidden", "UNKNOWN_FIELD", f"Hidden property '{h}' does not exist in the JSON Schema.")
        # System documents are entirely machine-filled — required-but-hidden is
        # their whole point; for human tools a required field must be capturable.
        if h in required and mode != "system":
            r.error("render.hidden", "REQUIRED_HIDDEN", f"Required property '{h}' may not be hidden.")

    if mode == "system":
        if sections:
            r.error("render.sections", "SYSTEM_MODE_SHAPE", "mode 'system' documents carry no sections.")
        uncovered = set(properties.keys()) - set(hidden)
        if uncovered:
            r.error("render.hidden", "SYSTEM_MODE_SHAPE", f"mode 'system' must hide every property; missing: {sorted(uncovered)}.")
        return r.result()

    if not sections:
        r.error("render.sections", "SYSTEM_MODE_SHAPE", "Human-rendered documents need at least one section.")
        return r.result()

    # Top-level scope ids (fields across all sections reference each other).
    top_ids = {f.get("id") for s in sections for f in s.get("fields", [])}
    seen_section_ids: set = set()
    covered: dict[str, int] = {}  # property → coverage count

    for si, section in enumerate(sections):
        spath = f"render.sections[{si}]"
        unknown = set(section.keys()) - SECTION_KEYS
        if unknown:
            r.error(spath, "BAD_FIELD_KEY", f"Unknown section keys: {sorted(unknown)}.")
        sid = section.get("id")
        if not sid or sid in seen_section_ids:
            r.error(spath, "DUP_SECTION_ID", f"Section id '{sid}' is missing or duplicated.")
        seen_section_ids.add(sid)
        _check_label(section, spath, r)

        seen_field_ids: set = set()
        for fi, field in enumerate(section.get("fields", [])):
            fpath = f"{spath}.fields[{fi}]"
            fid = field.get("id")
            if fid in seen_field_ids:
                r.error(fpath, "DUP_FIELD_ID", f"Duplicate field id '{fid}' in section.")
            seen_field_ids.add(fid)
            target = field.get("property", fid)
            covered[target] = covered.get(target, 0) + 1
            _check_field(field, fpath, properties, required, top_ids, known_option_lists, open_scope=False, r=r)

    # Coverage: every property rendered or hidden; multi-coverage only via 'property'.
    for prop in properties:
        count = covered.get(prop, 0)
        if count == 0 and prop not in hidden:
            r.error("render", "UNCOVERED_PROPERTY", f"Property '{prop}' is neither rendered nor hidden.")
        if prop in hidden and count > 0:
            r.error("render", "DUP_FIELD_ID", f"Property '{prop}' is both hidden and rendered.")
    for target, count in covered.items():
        if count > 1:
            # Multiple bindings are legal only for group fields sharing 'property'
            # (validated per-field); duplicate *ids* were already flagged.
            binders = [f for s in sections for f in s.get("fields", []) if f.get("property", f.get("id")) == target]
            if not all(b.get("widget") == "group" and "property" in b for b in binders):
                r.error("render", "DUP_FIELD_ID", f"Property '{target}' is rendered more than once.")

    return r.result()
