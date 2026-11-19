"""
The table-extraction contract — a pure module, no ORM, no service, no semantics.

This is the shape a Tier-B extraction speaks in, and it is deliberately generic:
columns with keys and types, an optional header block, one confidence per cell. The
gateway does not know that a column called `full_name` holds a person's name, that
`phone` should be eleven digits, or that a sheet is an attendance sheet at all — the
calling module owns every one of those facts (SAD §5.5, and the same reason the
drafting path takes a facts document rather than a report).

Two functions and one rule:

  * `normalize` turns whatever the model returned into the contract's shape. Small
    vision models answer with plausible-but-wrong *containers* — a bare value where
    `{value, confidence}` was asked for, a row keyed by label instead of key, a
    stringified number — far more often than they answer with unparseable JSON. So
    coercion happens here, once, deterministically, instead of in every caller.
  * **A cell the model did not produce is null with confidence 0.0, never a guess.**
    That is the transcription-only contract's load-bearing half: the prompt asks for
    nulls rather than inventions, and this module makes the absence explicit so the
    caller's validators and the reviewer both see a hole instead of a plausible
    value nobody chose.
"""

from typing import Any, Optional

# Bumped when the normalized shape changes. Stamped on the extraction job beside the
# prompt version, so "what shape was this row when it was written" stays answerable.
CONTRACT_VERSION = "v1"

# Anything above this is a cap, not a target: a photographed sheet holds tens of
# rows, and a model that answers with four hundred has hallucinated a table.
MAX_ROWS = 200


def build_contract(*, columns: list[dict], header_fields: Optional[list[dict]] = None, row_label: str = "row") -> dict:
    """A validated extraction contract.

    `columns` and `header_fields` are `{key, label, type}` dicts — `type` is one of
    `text` / `number` / `boolean` and is a *hint to the model and the coercer*, not a
    validator: rejecting a badly-typed cell here would throw away the transcription
    the reviewer needs to see in order to correct it.
    """
    return {
        "contract_version": CONTRACT_VERSION,
        "row_label": row_label,
        "columns": [_field(c) for c in (columns or [])],
        "header_fields": [_field(f) for f in (header_fields or [])],
    }


def _field(field: dict) -> dict:
    return {
        "key": str(field.get("key") or "").strip(),
        "label": str(field.get("label") or field.get("key") or "").strip(),
        "type": str(field.get("type") or "text").strip() or "text",
        "hint": str(field.get("hint") or "").strip(),
    }


def blank_cell() -> dict:
    return {"value": None, "confidence": 0.0}


def normalize(contract: dict, raw: Any) -> dict:
    """Coerce a model response into `{rows: [{index, cells}], header: {…}}`.

    Never raises: a response this cannot make sense of normalizes to zero rows, and
    "the model returned nothing usable" is a state the reviewer can act on (re-run,
    re-photograph) while an exception in a worker is not.
    """
    columns = contract.get("columns") or []
    keys = [c["key"] for c in columns if c["key"]]
    raw = raw if isinstance(raw, dict) else {}

    rows = []
    for index, row in enumerate(_row_list(raw)[:MAX_ROWS]):
        rows.append({"index": index, "cells": {key: _cell(_lookup(row, key, columns), _type_of(key, columns)) for key in keys}})

    header_keys = contract.get("header_fields") or []
    raw_header = raw.get("header") if isinstance(raw.get("header"), dict) else raw
    header = {f["key"]: _cell(_lookup(raw_header, f["key"], header_keys), f["type"]) for f in header_keys if f["key"]}
    return {"rows": rows, "header": header, "contract_version": contract.get("contract_version", CONTRACT_VERSION)}


def _row_list(raw: dict) -> list:
    """The rows array, under any of the names a model reaches for."""
    for key in ("rows", "attendees", "records", "data", "table"):
        candidate = raw.get(key)
        if isinstance(candidate, list):
            return [row for row in candidate if isinstance(row, (dict, list))]
    return []


def _lookup(row: Any, key: str, fields: list[dict]) -> Any:
    """The raw cell for `key`, tolerating the containers models actually produce:
    a `cells` sub-object, the column's human label instead of its key, or a
    positional array."""
    if isinstance(row, list):
        index = next((i for i, f in enumerate(fields) if f["key"] == key), None)
        return row[index] if index is not None and index < len(row) else None
    if not isinstance(row, dict):
        return None
    cells = row.get("cells")
    if isinstance(cells, dict) and (key in cells or _label_of(key, fields) in cells):
        row = cells
    if key in row:
        return row[key]
    label = _label_of(key, fields)
    for candidate, value in row.items():
        if str(candidate).strip().lower() in (key.lower(), label.lower()):
            return value
    return None


def _label_of(key: str, fields: list[dict]) -> str:
    return next((f["label"] for f in fields if f["key"] == key), key)


def _type_of(key: str, fields: list[dict]) -> str:
    return next((f["type"] for f in fields if f["key"] == key), "text")


def _cell(raw: Any, field_type: str) -> dict:
    """One `{value, confidence}` cell.

    A bare value (the most common deviation) keeps the value and reports confidence
    0.0 — *unknown* confidence, not high confidence. Guessing high here would hand
    the reviewer an unflagged cell the model never actually vouched for.
    """
    if raw is None:
        return blank_cell()
    if isinstance(raw, dict):
        value, confidence = raw.get("value", raw.get("text")), raw.get("confidence", 0.0)
    else:
        value, confidence = raw, 0.0
    return {"value": _coerce(value, field_type), "confidence": _confidence(confidence)}


def _coerce(value: Any, field_type: str) -> Any:
    if value is None:
        return None
    if isinstance(value, str) and value.strip().lower() in ("", "null", "none", "n/a", "-", "—"):
        return None
    if field_type == "number":
        try:
            return int(str(value).strip())
        except (TypeError, ValueError):
            try:
                return float(str(value).strip())
            except (TypeError, ValueError):
                return None
    if field_type == "boolean":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("true", "yes", "y", "1", "present", "signed", "✓", "x")
    # Text is passed through **verbatim** apart from surrounding whitespace. No case
    # fixing, no phone reformatting, no name titling: normalizing a transcription is
    # how a misread becomes invisible, and the reviewer compares against the photo.
    return str(value).strip()


def _confidence(raw: Any) -> float:
    try:
        confidence = float(raw)
    except (TypeError, ValueError):
        return 0.0
    # Models report both 0–1 and 0–100; a value above 1 is the percentage spelling.
    if confidence > 1.0:
        confidence = confidence / 100.0
    return round(min(max(confidence, 0.0), 1.0), 3)
