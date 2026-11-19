"""
Numeric post-check (W-REP-003) — a pure function, no ORM, no service.

The rule: **every numeral in prose must occur in the facts document.** A numeral
that does not is flagged inline on its section, and approval is blocked while any
flag is unresolved — resolved either by editing the prose or by justifying the
override (audited). This is the guardrail that makes AI drafting safe (SAD §7.3),
which is why it lands here in phase 19, before any model exists: it runs
informationally on human prose today and mechanically on `ai_drafted` sections in
phase 22 without a line changing.

Matching is done on **canonical numerals**, so the check compares what a reader
would consider the same number rather than the same characters:

    "1,234"  "1234"  "1234.0"     → "1234"
    "12.50%" "12.5"               → "12.5"
    facts 0.125 (a rate)          → also allows "12.5" (its percent form)
    facts "2026-08-03" (a date)   → allows "2026", "8", "3"

Leniency on the facts side is deliberate but **bounded**: a wider allowed set means
fewer flags, and a missed flag is the expensive error (a wrong number in a donor
report), where a false flag only costs a click. So the facts side grounds numerals
a reader would recognize as figures — numbers, dates, percentages — and explicitly
**not** digits that merely occur inside an identifier. A facts document is full of
UUIDs; left unfiltered, two of them ground seventeen arbitrary numerals and the
whole post-check becomes a coin toss.
"""

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Optional

from .enums import FlagStatus

# 1,234,567.89 · 1234.89 · 42 — with an optional trailing percent sign.
_NUMERAL_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?%?|\d+(?:\.\d+)?%?")
_SENTENCE_RE = re.compile(r"[^.!?\n]*[.!?\n]|[^.!?\n]+")
_TAG_RE = re.compile(r"<[^>]+>")
_SNIPPET_MAX = 180
# A UUID is an identity, not a figure. Every id in the facts document is one.
_UUID_RE = re.compile(r"\A[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z")
_ALPHA_RE = re.compile(r"[A-Za-z]")


def canonical(token: str) -> Optional[str]:
    """A numeral token as its canonical string, or None if it isn't a number.

    Thousands separators are dropped, a percent sign is ignored (the *number* is
    what must be grounded), and trailing zeros are normalized so 12.50 and 12.5
    are one numeral.
    """
    raw = (token or "").strip().rstrip("%").replace(",", "")
    if not raw:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    return _canonical_decimal(value)


def _canonical_decimal(value: Decimal) -> str:
    normalized = value.normalize()
    if normalized == normalized.to_integral_value():
        return str(normalized.quantize(Decimal(1)))
    return format(normalized, "f")


def strip_markup(text: str) -> str:
    """Rich-text prose reaches the checker as light HTML; tags must not contribute
    numerals (a `<h2>` would otherwise ground the number 2)."""
    return _TAG_RE.sub(" ", text or "")


def numerals_in_text(text: str) -> list[tuple[str, str]]:
    """[(matched token, canonical)] for every numeral in a prose string, in order."""
    out = []
    for match in _NUMERAL_RE.finditer(strip_markup(text)):
        canon = canonical(match.group(0))
        if canon is not None:
            out.append((match.group(0), canon))
    return out


def facts_numerals_in_text(text: str) -> list[str]:
    """Canonical numerals a facts *string* grounds.

    Narrower than `numerals_in_text`, which is the prose-side reader. Two things are
    excluded because they are identity, not quantity:

      * a string that is entirely a UUID — every `id`, `row_id` and scope reference
        in a facts document is one, and its digit runs are meaningless as figures;
      * a digit run touching a letter (`019f`, `T11`, `COVID19`) — part of a code,
        not a number a reader would quote.

    A date, a percentage and a plain number all still ground, which is the leniency
    the module intends.
    """
    raw = (text or "").strip()
    if not raw or _UUID_RE.match(raw):
        return []
    out = []
    for match in _NUMERAL_RE.finditer(raw):
        before = raw[match.start() - 1] if match.start() else ""
        after = raw[match.end()] if match.end() < len(raw) else ""
        if _ALPHA_RE.match(before) or _ALPHA_RE.match(after):
            continue
        canon = canonical(match.group(0))
        if canon is not None:
            out.append(canon)
    return out


def _add_value(allowed: set, value: Any) -> None:
    """Register one facts value (and, for a rate, its percent form)."""
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float, Decimal)):
        try:
            dec = Decimal(str(value))
        except InvalidOperation:
            return
        allowed.add(_canonical_decimal(dec))
        # A coverage/completion rate is written as a percentage in prose far more
        # often than as a fraction, so 0.875 also grounds "87.5" and "87.5%".
        if 0 < abs(dec) <= 1 and dec != dec.to_integral_value():
            allowed.add(_canonical_decimal(dec * 100))
        return
    if isinstance(value, str):
        allowed.update(facts_numerals_in_text(value))


def value_numerals(value: Any) -> set[str]:
    """Canonical numerals a single value grounds — used for justified prefill
    overrides, which the post-check must accept as authoritative figures."""
    allowed: set[str] = set()
    _add_value(allowed, value)
    return allowed


def facts_numerals(document: Any) -> set[str]:
    """Every canonical numeral the facts document grounds (W-REP-003)."""
    allowed: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            # Values only — a key like `months_0_11` is schema, not a fact, and must
            # not silently ground the numbers 0 and 11 in someone's prose.
            for value in node.values():
                walk(value)
        elif isinstance(node, (list, tuple)):
            for item in node:
                walk(item)
        else:
            _add_value(allowed, node)

    walk(document)
    return allowed


def _snippet(plain: str, position: int) -> str:
    """The sentence a flagged numeral sits in — what the editor highlights."""
    for match in _SENTENCE_RE.finditer(plain):
        if match.start() <= position < match.end():
            return match.group(0).strip()[:_SNIPPET_MAX]
    return plain.strip()[:_SNIPPET_MAX]


def check_text(text: str, allowed: Iterable[str]) -> list[dict]:
    """Flags for one prose block: one entry per distinct ungrounded numeral.

    Returned flags carry `status: open`; `merge_flags` promotes the ones that
    already have a justification.
    """
    allowed_set = set(allowed)
    flags: dict[str, dict] = {}
    plain = strip_markup(text)
    for match in _NUMERAL_RE.finditer(plain):
        canon = canonical(match.group(0))
        if canon is None or canon in allowed_set or canon in flags:
            continue
        flags[canon] = {
            "numeral": match.group(0),
            "canonical": canon,
            "snippet": _snippet(plain, match.start()),
            "status": FlagStatus.OPEN,
        }
    return [flags[key] for key in sorted(flags)]


def merge_flags(flags: list[dict], justifications: Optional[list[dict]] = None) -> list[dict]:
    """Apply a section's recorded justifications to freshly computed flags.

    A justification is keyed on the canonical numeral, so re-running the check
    after an unrelated edit does not reopen an override the manager already
    justified — but deleting and retyping a *different* number does produce a new
    open flag, which is the point.
    """
    by_numeral = {j.get("canonical") or canonical(j.get("numeral", "")): j for j in (justifications or [])}
    out = []
    for flag in flags:
        justification = by_numeral.get(flag["canonical"])
        if justification:
            resolved = {"status": FlagStatus.JUSTIFIED, "justification": justification.get("justification", ""), "actor": justification.get("actor_name", ""), "at": justification.get("at", "")}
            out.append({**flag, **resolved})
        else:
            out.append(flag)
    return out


def check_sections(sections: dict, document: Any, *, extra_allowed: Optional[Iterable[str]] = None) -> dict:
    """Re-run the post-check across a whole report body.

    Returns `{section_key: [flag, …]}` for every section, computed against the
    facts document plus `extra_allowed` — the justified prefill overrides, which
    ARE the report's authoritative figures once justified (W-REP-005), so quoting
    one in prose must not read as an ungrounded number.
    """
    allowed = facts_numerals(document) | set(extra_allowed or ())
    return {
        key: merge_flags(check_text((body or {}).get("text", ""), allowed), (body or {}).get("justifications"))
        for key, body in (sections or {}).items()
    }


def open_flag_count(sections: dict) -> int:
    """Unresolved flags across the body — non-zero blocks approval (W-REP-003)."""
    return sum(1 for body in (sections or {}).values() for flag in (body or {}).get("flags", []) if flag.get("status") == FlagStatus.OPEN)
