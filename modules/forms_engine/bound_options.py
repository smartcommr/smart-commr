"""
Which payload values are option-list codes, and where they live (W-SYS-013).

The option list — not a copy frozen into a published document — is the validation
truth for a bound field's codes. `seed_form_schemas._unpin_bound_options` removes the
`enum`; this is what checks the codes instead, and it has to find them first, which
means walking the document the same way the renderer does.

**The traversal rules live here and in `display.py`, and they must agree.**
`display.py`'s walker builds review-display nodes as it descends, so it is not a
generic traversal to borrow; rather than rewrite the review engine to thread a path
through it, the rules are restated here and
`test_bound_options.py::test_the_two_walkers_agree_on_what_is_bound` compares the two
over every published document. If you change a rule, change it in both.

The rules, each of which has a reason:

* **Key by `property ?? id`** (`display._payload_key`, `rendering._check_field`). A
  group may name a different property, and MOB-09's six section groups all name the
  same one — `sections` — so keying by `id` produces `sections_health/water_sources`,
  a path in neither the payload nor the document.
* **Filter on `options.source`, never the widget.** `community` and `assessment` are
  `reference` fields that look like selects, and most `yes_no` fields carry no
  options block at all.
* **A bound value may be a boolean.** `yes_no` binds `("boolean", "string")`, so a
  field bound to the `yes_no` list can legitimately hold `true` — looking that up as
  a code would flag a perfectly good answer. `display._register_option` guards the
  same case for the same reason.
* **`""`, `None`, `[]` and absent are unanswered**, not invalid. Six bound properties
  pin `""` as "not answered" inside repeatables, and the rendering contract states it
  normatively: *`"" is a permission, not an option`*. Emptiness is `required` and
  `minItems`' business, not this module's.
"""

from typing import Any, Iterator, NamedTuple

_MISSING = object()


class BoundValue(NamedTuple):
    """One answered, option-list-bound value and the path that addresses it.

    `path_parts` carries ints for repeatable indices so it can be joined for the
    error path *and* walked by `_property_description`, which steps through `items`.
    """

    path_parts: list
    list_code: str
    raw: Any
    multi: bool


def iter_bound(document: dict, payload: dict) -> Iterator[BoundValue]:
    """Yield every answered option-list-bound value in `payload`."""
    sections = (document.get("render") or {}).get("sections") or []
    fields = [f for section in sections for f in (section.get("fields") or []) if isinstance(f, dict)]
    yield from _walk(fields, payload if isinstance(payload, dict) else {}, [])


def bound_list_codes(document: dict) -> set:
    """Every option list this document binds, whatever the payload holds.

    Used to narrow the refdata lookup to the lists actually in play rather than
    building sets for all sixty on every record of a two-hundred-record batch.
    """
    codes = set()
    for section in (document.get("render") or {}).get("sections") or []:
        for field in section.get("fields") or []:
            if isinstance(field, dict):
                _collect_codes(field, codes)
    return codes


def _collect_codes(field: dict, codes: set) -> None:
    code = _list_code(field)
    if code:
        codes.add(code)
    for child in field.get("fields") or []:
        if isinstance(child, dict):
            _collect_codes(child, codes)


def _list_code(field: dict):
    options = field.get("options") or {}
    return options.get("code") if options.get("source") == "option_list" else None


def _walk(fields: list, answers: dict, path: list) -> Iterator[BoundValue]:
    for field in fields or []:
        if not isinstance(field, dict) or not field.get("id"):
            continue
        key = field.get("property", field.get("id"))
        raw = answers.get(key, _MISSING) if isinstance(answers, dict) else _MISSING
        widget = field.get("widget")

        if widget == "group":
            yield from _walk(field.get("fields") or [], raw if isinstance(raw, dict) else {}, path + [key])
            continue
        if widget == "repeatable_group":
            for index, row in enumerate(raw if isinstance(raw, list) else []):
                yield from _walk(field.get("fields") or [], row if isinstance(row, dict) else {}, path + [key, index])
            continue

        list_code = _list_code(field)
        if not list_code or raw is _MISSING or raw is None or raw == "" or raw == []:
            continue
        # A boolean is a `yes_no` answer, not a code (see the module docstring).
        if isinstance(raw, bool):
            continue
        yield BoundValue(path_parts=path + [key], list_code=list_code, raw=raw, multi=isinstance(raw, list))


__all__ = ["BoundValue", "iter_bound", "bound_list_codes"]
