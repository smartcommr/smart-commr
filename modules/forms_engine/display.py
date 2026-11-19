"""
A submission's answers, rendered the way its own tool presents them (FR-W-040 §2).

A payload is stored the way a machine wants it: option **codes**, entity **ids**,
media **ids**, keyed by JSON-Schema property name. A reviewer deciding whether to
approve the record needs the other thing — the tool's sections, the tool's labels,
and every code and id resolved to the name a human recognises (rendering contract
§5). This module is the one place that translation lives, so the web drawer, a PDF
export and anything else that shows a captured answer to a person all agree.

Three passes, so the query count does not grow with the payload:

  1. ``_walk``  — pure traversal of the render block against the payload. Emits the
     node tree and collects every id it will need, across the *whole* tree.
  2. ``_resolve`` — one call per distinct entity, one query for the option lists,
     one for the media. Nothing per-row, nothing per-field.
  3. ``_fill``  — substitutes display text into the nodes, then computes the
     ``item_label_field`` card titles (which may themselves name an entity or an
     option, so they can only be known once resolution has happened).

Entities that live *above* this layer — ``stakeholder`` and ``dip_day``
(mobilization), ``submission`` (workflow) — cannot be imported here, so they
register a resolver from their AppConfig.ready(). Same inversion `projects` uses
to teach `identity` how to name a project.

Nothing in here raises. A document that will not resolve, a resolver that is not
registered, a resolver that throws — all degrade to the raw id, because a reviewer
must always be able to act on a record, including a broken one.
"""

import logging
from typing import Any, Callable, Optional

from . import rendering

logger = logging.getLogger(__name__)

#: Distinguishes "the property is absent" from "the answer is falsy". `yes_no`
#: binds ("boolean", "string") and integers are routinely 0, so truthiness is the
#: wrong test — it would show a reviewer an empty dash where the capturer
#: recorded a real "No" or a real zero.
_MISSING = object()

#: Widgets whose stored value is a media object id.
_MEDIA_WIDGETS = ("photo", "voice_note", "signature")


# --------------------------------------------------------------------------- #
# Entity resolver registry
# --------------------------------------------------------------------------- #
#: entity -> fn(ids: list[str]) -> {str(id): label}. Batch, because a
#: repeatable_group of 40 households each naming a settlement is 40 lookups
#: otherwise, and the whole point of the three-pass shape is that it is not.
_ENTITY_RESOLVERS: dict[str, Callable[[list], dict]] = {}


def register_entity_resolver(entity: str, fn: Callable[[list], dict]) -> None:
    """Let a module above forms_engine teach it how to name its own entities.

    Registered from the owning module's AppConfig.ready(), never at import time —
    forms_engine's ready() runs first, so the registry is only ever read inside
    `describe_payload`.
    """
    _ENTITY_RESOLVERS[entity] = fn


def _refdata_resolver(entity: str) -> Callable[[list], dict]:
    def resolve(ids):
        from refdata.services import names_by_ids

        return names_by_ids(entity, ids)

    return resolve


def _community_resolver(ids) -> dict:
    from projects.services import CommunityService

    return CommunityService.names_by_ids(ids)


# The entities this layer can reach go through the same registry as the ones it
# cannot, so there is exactly one code path and one degradation story.
for _entity in ("state", "lga", "ward", "settlement", "organization", "health_facility"):
    _ENTITY_RESOLVERS[_entity] = _refdata_resolver(_entity)
_ENTITY_RESOLVERS["community"] = _community_resolver


def _resolve_entity(entity: str, ids: list) -> dict:
    fn = _ENTITY_RESOLVERS.get(entity)
    if fn is None or not ids:
        return {}
    try:
        return dict(fn(list(ids)))
    except Exception:  # a display seam must never break a review
        logger.exception("Entity resolver '%s' failed on %d ids", entity, len(ids))
        return {}


# --------------------------------------------------------------------------- #
# Pass 1 — the walk (pure: no models, no queries)
# --------------------------------------------------------------------------- #
class _Needs:
    """Everything the walk discovered that pass 2 has to look up."""

    def __init__(self):
        self.entities: dict[str, set] = {}
        self.option_lists: set = set()
        self.media: set = set()
        # (node, kind, spec) — filled in pass 3 once the lookups have run.
        self.tasks: list = []
        # (item_node, label_field_id) — resolved after `tasks`, because a card
        # title may name an entity or an option.
        self.item_labels: list = []

    def entity(self, entity: str, value) -> None:
        self.entities.setdefault(entity, set()).add(str(value))


def _payload_key(field: dict) -> str:
    """The property a field binds. Mirrors rendering._check_field: a group or
    repeatable_group may name a different property; everything else keys by id."""
    return field.get("property", field.get("id"))


def _kind_for(field: dict) -> str:
    widget = field.get("widget")
    source = (field.get("options") or {}).get("source")
    if widget == "group":
        return "group"
    if widget == "repeatable_group":
        return "repeatable_group"
    if widget == "computed":
        return "computed"
    if widget == "geo_point":
        return "geo"
    if widget in _MEDIA_WIDGETS:
        return "media"
    # Switch on the options *source*, not the widget: the contract lets a
    # select_one draw from the reference stream, and then its stored value is an
    # entity id like any other reference field.
    if source == "reference":
        return "reference"
    if widget == "select_multi":
        return "option_multi"
    if widget in ("select_one", "yes_no") or source in ("option_list", "inline"):
        return "option"
    return "scalar"


def _scalar_text(value) -> str:
    if value is None:
        return ""
    if value is True:
        return "Yes"
    if value is False:
        return "No"
    if isinstance(value, (list, dict)):
        # A structured value under a scalar widget means the document and the
        # payload disagree. Show it rather than hide it — that is the reviewer's
        # business, and it is how an unknown future widget degrades (contract §4).
        return str(value)
    return str(value)


def _date_range_text(value: dict) -> str:
    """`{start, end}` as one readable range — "2026-08-24 – 2026-08-30", or the
    half that was answered. Both `month` (`YYYY-MM`) and `week`/full-date ranges
    arrive in the same shape (contract §4), so one formatter serves all three; a
    reviewer reading a weekly report sees its Monday and Sunday, not a dict."""
    start = str(value.get("start") or "").strip()
    end = str(value.get("end") or "").strip()
    if start and end:
        return start if start == end else f"{start} – {end}"
    return start or end


def _geo_text(value: dict) -> str:
    lat, lng = value.get("lat"), value.get("lng")
    if lat is None or lng is None:
        return ""
    text = f"{lat}, {lng}"
    accuracy = value.get("accuracy_m")
    if accuracy is not None:
        text += f" (±{accuracy} m)"
    return text


def _walk_fields(fields: list, answers: dict, needs: _Needs) -> list:
    """Render one scope's fields against the answers dict for that same scope.

    `answers` is the scope's own object — the payload at top level, the group's
    object inside a group, the item inside a repeatable item. Skip logic is
    scoped the same way (contract §6): a child condition names sibling children.
    """
    nodes = []
    for field in fields or []:
        if not isinstance(field, dict) or not field.get("id"):
            continue
        nodes.append(_walk_field(field, answers, needs))
    return nodes


def _walk_field(field: dict, answers: dict, needs: _Needs) -> dict:
    fid = field["id"]
    widget = field.get("widget")
    kind = _kind_for(field)
    key = _payload_key(field)
    raw = answers.get(key, _MISSING) if isinstance(answers, dict) else _MISSING

    node: dict[str, Any] = {
        "id": fid,
        "widget": widget,
        "kind": kind,
        "label": field.get("label") or {"en": fid, "ha": ""},
        "text": "",
        "state": "answered",
    }
    if field.get("help"):
        node["help"] = field["help"]
    if field.get("rule"):
        node["rule"] = field["rule"]

    visible = rendering.is_visible(field.get("visible_when"), answers if isinstance(answers, dict) else {})
    empty = raw is _MISSING or raw is None or raw == "" or raw == []

    # A hidden field's value is cleared before submit (contract §6), so a hidden
    # field is normally also empty. When a value survived anyway — an older
    # renderer, a device bug — render it and mark it. That discrepancy is exactly
    # what a reviewer is there to catch; dropping it would hide the evidence.
    if not visible:
        node["state"] = "hidden"
    elif empty:
        node["state"] = "empty"

    if kind == "group":
        child_answers = raw if isinstance(raw, dict) else {}
        node["fields"] = _walk_fields(field.get("fields", []), child_answers, needs)
        node.pop("text", None)
        return node

    if kind == "repeatable_group":
        rows = raw if isinstance(raw, list) else []
        node["count"] = len(rows)
        node["items"] = []
        node.pop("text", None)
        label_field = field.get("item_label_field")
        for index, row in enumerate(rows):
            row_answers = row if isinstance(row, dict) else {}
            item = {"index": index, "label": str(index + 1), "fields": _walk_fields(field.get("fields", []), row_answers, needs)}
            if label_field:
                needs.item_labels.append((item, label_field))
            node["items"].append(item)
        return node

    node["raw"] = None if raw is _MISSING else raw

    if node["state"] == "empty":
        return node

    options = field.get("options") or {}

    if kind == "reference":
        entity = options.get("entity") or ""
        node["resolved"] = False
        node["text"] = _scalar_text(raw)
        if isinstance(raw, str) and raw:
            needs.entity(entity, raw)
            needs.tasks.append((node, "entity", entity))
        return node

    if kind == "option":
        node["resolved"] = False
        node["text"] = _scalar_text(raw)
        _register_option(node, options, raw, needs, multi=False)
        return node

    if kind == "option_multi":
        values = raw if isinstance(raw, list) else [raw]
        node["resolved"] = False
        node["values"] = [{"raw": v, "text": _scalar_text(v)} for v in values]
        node["text"] = ", ".join(v["text"] for v in node["values"])
        _register_option(node, options, values, needs, multi=True)
        return node

    if kind == "geo":
        if isinstance(raw, dict):
            node["geo"] = {k: raw.get(k) for k in ("lat", "lng", "accuracy_m", "captured_at")}
            node["text"] = _geo_text(raw)
        else:
            node["text"] = _scalar_text(raw)
        return node

    if kind == "media":
        node["text"] = _scalar_text(raw)
        if isinstance(raw, str) and raw:
            needs.media.add(raw)
            needs.tasks.append((node, "media", None))
        return node

    if field.get("widget") == "date_range" and isinstance(raw, dict):
        node["text"] = _date_range_text(raw)
        return node

    node["text"] = _scalar_text(raw)
    return node


def _register_option(node: dict, options: dict, raw, needs: _Needs, *, multi: bool) -> None:
    """Point an option node at whatever will resolve it in pass 2/3."""
    if not multi and isinstance(raw, bool):
        # `yes_no` binds ("boolean", "string"). `_scalar_text` has already turned
        # True into "Yes"; looking "True" up in an option list would miss and flag a
        # perfectly good answer as unresolved.
        node["resolved"] = True
        return

    source = options.get("source")
    if source == "option_list" and options.get("code"):
        needs.option_lists.add(options["code"])
        needs.tasks.append((node, "option_multi" if multi else "option", options["code"]))
    elif source == "inline":
        inline = {i.get("code"): (i.get("label") or {}).get("en") or i.get("code") for i in options.get("items", []) if isinstance(i, dict)}
        needs.tasks.append((node, "inline_multi" if multi else "inline", inline))
    elif source == "reference" and options.get("entity"):
        entity = options["entity"]
        for value in (raw if multi else [raw]):
            if isinstance(value, str) and value:
                needs.entity(entity, value)
        needs.tasks.append((node, "entity_multi" if multi else "entity", entity))
    else:
        # yes_no and friends carry no options block; `_scalar_text` already turned
        # the boolean into Yes/No, so the answer is as resolved as it will get.
        node["resolved"] = True


# --------------------------------------------------------------------------- #
# Pass 3 — fill
# --------------------------------------------------------------------------- #
def _apply(node: dict, mapping: dict) -> None:
    """Resolve a single-valued node against a {code_or_id: label} map."""
    raw = node.get("raw")
    label = mapping.get(str(raw)) if raw is not None else None
    if label:
        node["text"] = label
        node["resolved"] = True


def _apply_multi(node: dict, mapping: dict) -> None:
    resolved_all = True
    for entry in node.get("values", []):
        label = mapping.get(str(entry.get("raw")))
        if label:
            entry["text"] = label
        else:
            resolved_all = False
    node["text"] = ", ".join(e["text"] for e in node.get("values", []))
    node["resolved"] = resolved_all and bool(node.get("values"))


def _fill(needs: _Needs, entities: dict, options: dict, media: dict) -> None:
    for node, kind, spec in needs.tasks:
        if kind == "entity":
            _apply(node, entities.get(spec, {}))
        elif kind == "entity_multi":
            _apply_multi(node, entities.get(spec, {}))
        elif kind == "option":
            _apply(node, options.get(spec, {}))
        elif kind == "option_multi":
            _apply_multi(node, options.get(spec, {}))
        elif kind == "inline":
            _apply(node, spec or {})
        elif kind == "inline_multi":
            _apply_multi(node, spec or {})
        elif kind == "media":
            meta = media.get(str(node.get("raw")))
            if meta:
                node["media"] = {"id": meta.get("id"), "filename": meta.get("original_filename"), "mime": meta.get("mime"), "size": meta.get("size"), "kind": meta.get("kind")}
                node["text"] = meta.get("original_filename") or node["text"]

    # Card titles last: `item_label_field` may name a select_one or a reference,
    # and a column of headings reading "bopv, bopv, mopv2" is the bug this ordering
    # exists to avoid.
    for item, label_field in needs.item_labels:
        for child in item["fields"]:
            if child["id"] == label_field:
                text = (child.get("text") or "").strip()
                if text:
                    item["label"] = text
                break


# --------------------------------------------------------------------------- #
# Coverage — what the render block did not account for
# --------------------------------------------------------------------------- #
def _uncovered(sections: list, hidden: list, payload: dict) -> list:
    """Payload keys the render block neither rendered nor hid.

    Several groups may bind the *same* property and each render a subset of its
    keys — mob09 has six groups all bound to `sections`. So the leftover keys of
    such an object are only the ones no binder claimed, which means unioning the
    child ids across every group that binds it before deciding.
    """
    binders: dict[str, list] = {}
    for section in sections:
        for field in section.get("fields", []) or []:
            if isinstance(field, dict) and field.get("id"):
                binders.setdefault(_payload_key(field), []).append(field)

    extra = []
    for key, value in (payload or {}).items():
        if key in hidden:
            continue
        bound = binders.get(key)
        if bound is None:
            extra.append({"key": key, "value": value})
            continue
        if not isinstance(value, dict):
            continue
        if not all(f.get("widget") == "group" for f in bound):
            continue
        claimed = {child.get("id") for f in bound for child in (f.get("fields") or []) if isinstance(child, dict)}
        for child_key, child_value in value.items():
            if child_key not in claimed:
                extra.append({"key": f"{key}.{child_key}", "value": child_value})
    return extra


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def _unavailable(code: str, tool_code: str, form_version: int) -> dict:
    return {
        "contract": None,
        "tool": tool_code,
        "form_version": form_version,
        "mode": "",
        "title": {"en": tool_code, "ha": ""},
        "sections": [],
        "system": [],
        "extra": [],
        "unavailable": code,
    }


def describe_payload(tool_code: str, form_version: int, payload: Optional[dict] = None) -> dict:
    """The submission's answers as its own tool presents them (contract §5).

    Bound to `form_version`, never the latest published version: a submission
    validates against the document it was captured under and must display against
    that same one, or a v1 answer would be read through v2's labels (P-QA-5).

    Resolution is deliberately unscoped and ungated. The caller has already been
    authorized and scope-filtered on the *record*, so naming what that record
    points at reveals nothing the record did not already carry.
    """
    payload = payload or {}
    try:
        return _describe(tool_code, form_version, payload)
    except Exception:  # a reviewer must be able to act on a broken record too
        logger.exception("Payload display failed for %s v%s", tool_code, form_version)
        return _unavailable("DISPLAY_ERROR", tool_code, form_version)


def _describe(tool_code: str, form_version: int, payload: dict) -> dict:
    from .services import FormsEngineService

    schema = FormsEngineService._resolve(tool_code, form_version, published_only=True)
    if schema is None:
        return _unavailable("NO_SCHEMA", tool_code, form_version)

    document = schema.document or {}
    render = document.get("render")
    if not isinstance(render, dict) or render.get("contract") != rendering.CONTRACT_ID:
        return _unavailable("NO_RENDER_BLOCK", tool_code, form_version)

    sections = [s for s in (render.get("sections") or []) if isinstance(s, dict)]
    hidden = [h for h in (render.get("hidden") or []) if isinstance(h, str)]

    needs = _Needs()
    out_sections = [
        {"id": section.get("id") or "", "label": section.get("label") or {"en": "", "ha": ""}, "fields": _walk_fields(section.get("fields", []), payload, needs)}
        for section in sections
    ]

    entities = {entity: _resolve_entity(entity, sorted(ids)) for entity, ids in needs.entities.items()}
    options = _resolve_option_labels(needs.option_lists)
    media = _resolve_media(needs.media)
    _fill(needs, entities, options, media)

    return {
        "contract": rendering.CONTRACT_ID,
        "tool": render.get("tool") or tool_code,
        "form_version": form_version,
        "mode": render.get("mode") or "",
        "title": render.get("title") or {"en": tool_code, "ha": ""},
        "sections": out_sections,
        "system": [{"key": key, "value": payload[key]} for key in hidden if key in payload],
        "extra": _uncovered(sections, hidden, payload),
        "unavailable": None,
    }


def _resolve_option_labels(codes: set) -> dict:
    if not codes:
        return {}
    try:
        from refdata.services import option_labels

        return option_labels(sorted(codes))
    except Exception:
        logger.exception("Option-label resolution failed for %s", sorted(codes))
        return {}


def _resolve_media(ids: set) -> dict:
    if not ids:
        return {}
    try:
        from media_svc.services import MediaService

        return MediaService.describe_many(sorted(ids))
    except Exception:
        logger.exception("Media resolution failed for %d ids", len(ids))
        return {}
