"""
Deterministic validators for a Tier-B attendance transcription (W-MON04-100, SAD §13).

A pure module — no ORM, no service, no model call — for the same reason
`crosschecks.py` is: these are the rules that bracket the model, so they must be
readable, testable and citable on their own. The service applies them; it does not
own them.

The design principle is one sentence from the prototype (SAD §13.3): **the model and
the validators catch different things, and neither can be trusted with the other's
job.**

  * Row 9 of the sample sheet carried a 10-digit phone number, and the model
    transcribed it *correctly*. The 11-digit regex catches what no model could —
    because the error is on the paper, not in the reading.
  * A misread name ("Ibrahin") carried 0.88 confidence, above any sane threshold. No
    rule here can catch that, and no threshold could. That is why confidence
    **highlights** and the commit lock is a full-sheet human review (P-ADR-007).

So: flags tell the reviewer where to look first. They are not a quality gate, and
clearing them is not the same as reviewing the sheet.
"""

from django.core.exceptions import ValidationError

from common.validators import validate_ng_phone_number

from .enums import (
    ATTENDANCE_EXTRACT_REQUIRED,
    LOW_CONFIDENCE_THRESHOLD,
    ExtractFlagCode,
)

# A validator flag is about the data; a highlight is about the reading. The reviewer
# sees both, and the distinction is what lets the UI rank them.
SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"


def flag_id(code: str, row_id, column: str, page: int = None) -> str:
    """A flag's stable identity — `code:row_id:column`, plus `:pN` for a page-level one.

    Keyed by the row's **id**, never its position. The reviewer's visits are recorded
    against these ids and every save re-runs every rule, so a deleted row (the model
    invented one) or an inserted row (it missed one) must not slide a recorded visit
    onto a different cell. Sheet-level flags belong to no row and say so.

    A flag about a *page* rather than a row (phase 41 — a page that came back empty)
    carries the page number, because a sixteen-page bundle can have two of them and one
    visit must not clear both.
    """
    base = f"{code}:{row_id or 'sheet'}:{column or '-'}"
    return base if row_id or page is None else f"{base}:p{page}"


def value_of(row: dict, column: str):
    return ((row.get("cells") or {}).get(column) or {}).get("value")


def confidence_of(row: dict, column: str) -> float:
    try:
        return float(((row.get("cells") or {}).get(column) or {}).get("confidence") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def name_key(full_name) -> str:
    """The name half of `dedup_key`, on its own.

    Exists because a payment sheet's payee may carry no phone (REP-03's phone column
    is optional), and matching that payee against an attendee has to fall back to the
    name. Extracted rather than re-normalized at the call site so the two halves can
    never disagree about what whitespace or case mean.
    """
    return " ".join(str(full_name or "").strip().lower().split())


def phone_key(phone) -> str:
    """The digits half of `dedup_key`."""
    return "".join(ch for ch in str(phone or "") if ch.isdigit())


def dedup_key(full_name, phone) -> str:
    """Same normalization the digital paths use for the in-session duplicate assist
    (W-MON-04-030), so a paper sheet and a typed grid agree on what a duplicate is."""
    name = name_key(full_name)
    digits = phone_key(phone)
    return f"{name}|{digits}" if (name or digits) else ""


def validate(rows: list, header: dict, *, previous: list = None, pages: list = None) -> list:
    """Every flag for this transcription, ordered sheet-level first then by row.

    `previous` carries the flags as they stood before an edit, so a visit already
    recorded survives re-validation: a reviewer who looked at a cell, corrected the
    row above it, and triggered a re-run has still looked at it.

    `pages` is the bundle's page list (`[{page_number, state}]`, phase 41), needed for
    the one check the rows alone cannot express: a page that produced no rows at all.
    """
    visited = {flag["id"]: flag.get("visited_at") for flag in (previous or []) if flag.get("id")}
    flags = [*_sheet_flags(rows, header), *_sequence_flags(rows, pages), *_row_flags(rows)]
    for flag in flags:
        flag["visited_at"] = visited.get(flag["id"])
    return flags


def _sequence_flags(rows: list, pages: list = None) -> list:
    """The serial numbers, within each page and across the bundle (phase 41).

    On a bundle of continuation sheets this is the strongest deterministic check
    available, and on the real Dambam form it is the **only** one: that form prints no
    payee count and no naira total on any of its sixteen pages, so without the serials
    there is no arithmetic left with which to notice a page read short or shot twice.
    Its S/No column runs unbroken 1 → 160, which means:

      * a jump inside a page is a row missed or invented;
      * a jump *between* pages is a whole page missing from the bundle;
      * a repeat is the same page photographed twice.

    Silent when the form carries no serial numbers at all, for the reason
    `_sheet_flags` is silent about a blank total: flagging the ordinary case teaches the
    reviewer to dismiss flags, which is the one habit this feature cannot afford.
    """
    numbered = [row for row in rows if isinstance(value_of(row, "s_no"), int)]
    if not numbered:
        return []

    flags, by_page = [], {}
    for row in rows:
        by_page.setdefault(int(row.get("page_number") or 1), []).append(row)

    # A page that came back with nothing is not visible in the rows at all, so it is
    # asked about separately — otherwise the commonest failure of a big bundle (one
    # page the model gave up on) is the one thing the sequence cannot see.
    for page in pages or []:
        number = int(page.get("page_number") or 0)
        if number and not by_page.get(number):
            flags.append(
                _flag(
                    ExtractFlagCode.PAGE_SEQUENCE_GAP,
                    None,
                    None,
                    "",
                    f"Page {number} of this bundle produced no rows. Read it again, or remove the page if it was photographed twice.",
                    SEVERITY_ERROR,
                    page=number,
                )
            )

    previous_page_last = None
    for number in sorted(by_page):
        page_rows = by_page[number]
        serials = [(row, value_of(row, "s_no")) for row in page_rows]
        first_numbered = next(((row, serial) for row, serial in serials if isinstance(serial, int)), None)

        # Across the page break: page 2 opens at 11 because page 1 closed at 10.
        if first_numbered and previous_page_last is not None:
            row, serial = first_numbered
            expected = previous_page_last + 1
            if serial != expected:
                flags.append(
                    _flag(
                        ExtractFlagCode.PAGE_SEQUENCE_GAP,
                        row.get("row_id"),
                        row.get("index"),
                        "s_no",
                        f"Page {number} starts at S/No {serial}, but the previous page ended at {previous_page_last} — expected {expected}. "
                        + ("A page of the bundle is missing." if serial > expected else "A page may have been photographed twice."),
                        SEVERITY_ERROR,
                    )
                )

        # Within the page: 1, 2, 3 … and nothing else.
        last = None
        for row, serial in serials:
            if not isinstance(serial, int):
                continue
            if last is not None and serial != last + 1:
                flags.append(
                    _flag(
                        ExtractFlagCode.ROW_SEQUENCE_GAP,
                        row.get("row_id"),
                        row.get("index"),
                        "s_no",
                        f"S/No jumps from {last} to {serial} on page {number}. Either a row was missed, or a serial number was misread.",
                        SEVERITY_ERROR,
                    )
                )
            last = serial
        if last is not None:
            previous_page_last = last
    return flags


def _sheet_flags(rows: list, header: dict) -> list:
    """Row count vs the total written on the sheet.

    Only checked when the sheet states one. A blank total is the common case on real
    pages and is not evidence of anything — flagging it would train the reviewer to
    dismiss flags, which is the one habit this feature cannot afford.
    """
    stated = (header or {}).get("stated_total") or {}
    total = stated.get("value")
    if not isinstance(total, int) or total <= 0:
        return []
    if total == len(rows):
        return []
    return [
        _flag(
            ExtractFlagCode.ROW_COUNT_MISMATCH,
            None,
            None,
            "",
            f"The sheet states {total} attendees but {len(rows)} rows were transcribed. "
            "Check for a row the model missed, a blank row it invented, or a miscount on the page.",
            SEVERITY_ERROR,
        )
    ]


def _row_flags(rows: list) -> list:
    flags = []
    seen: dict[str, int] = {}
    for position, row in enumerate(rows):
        row_id, index = row.get("row_id"), row.get("index", position)
        for column in ATTENDANCE_EXTRACT_REQUIRED:
            if not str(value_of(row, column) or "").strip():
                flags.append(
                    _flag(
                        ExtractFlagCode.MISSING_REQUIRED,
                        row_id,
                        index,
                        column,
                        "This cell is required and is empty — type what the page says, or delete the row.",
                        SEVERITY_ERROR,
                    )
                )

        phone = value_of(row, "phone")
        if str(phone or "").strip() and not _is_ng_phone(phone):
            flags.append(
                _flag(
                    ExtractFlagCode.INVALID_NG_PHONE,
                    row_id,
                    index,
                    "phone",
                    f"“{phone}” is not an 11-digit Nigerian number. Compare it with the page — the sheet itself may be wrong, which is worth knowing before payment prefill.",
                    SEVERITY_ERROR,
                )
            )

        key = dedup_key(value_of(row, "full_name"), phone)
        if key and key in seen:
            flags.append(
                _flag(
                    ExtractFlagCode.DUPLICATE_IN_SESSION,
                    row_id,
                    index,
                    "full_name",
                    f"Same name and phone as row {seen[key] + 1}. Either one person signed twice, or two rows were read as one name.",
                    SEVERITY_WARNING,
                )
            )
        elif key:
            seen[key] = index

        flags.extend(_confidence_flags(row))
    return flags


def _confidence_flags(row: dict) -> list:
    """Low-confidence highlights, one per cell that has a value the model doubted.

    An empty cell is not highlighted here — it is either required (already flagged
    above) or legitimately blank, and "the model was unsure about nothing" is noise.
    """
    row_id, index = row.get("row_id"), row.get("index")
    flags = []
    for column, cell in (row.get("cells") or {}).items():
        value = (cell or {}).get("value")
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        if (cell or {}).get("edited"):
            continue  # a human typed this; the model's confidence no longer describes it
        confidence = confidence_of(row, column)
        if confidence < LOW_CONFIDENCE_THRESHOLD:
            flags.append(
                _flag(
                    ExtractFlagCode.LOW_CONFIDENCE,
                    row_id,
                    index,
                    column,
                    f"The model reported {confidence:.0%} confidence in these characters.",
                    SEVERITY_INFO,
                )
            )
    return flags


def _flag(code: str, row_id, row_index, column: str, message: str, severity: str, page: int = None) -> dict:
    return {
        "id": flag_id(code, row_id, column, page),
        "code": code,
        "severity": severity,
        "row_id": row_id,
        "row_index": row_index,  # display position, recomputed on every save
        # Which page of the bundle to put in front of the reviewer (phase 41). A
        # reviewer checking row 137 has to be looking at page 14, not page 1.
        "page_number": page,
        "column": column,
        "message": message,
        "visited_at": None,
    }


def _is_ng_phone(value) -> bool:
    try:
        validate_ng_phone_number(str(value).strip())
    except ValidationError:
        return False
    return True
