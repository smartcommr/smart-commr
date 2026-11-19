"""
Matching a payment sheet's payees against an activity's attendance (W-REP-013) —
pure module, no models, no I/O.

The control this implements, in the programme's own words: *the recipients of the
payment sheet must be in the attendance, if not all of them, and the payment sheet
cannot have more people than the attendance sheet.* So two rules, and they are
different in kind:

  * **a ceiling** — more payees than attendees is arithmetic, and wrong before any
    name is examined;
  * **a subset** — every payee is one of the attendees, matched as a person rather
    than as a string.

Matching is two passes, in order, and the order is the point:

  1. **name + phone digits** (`monitoring.services.dedup_key`), the same identity the
     attendance duplicate assist uses. Two people at one venue really can share a
     name, so where a phone exists it decides.
  2. **name alone**, and only when exactly one unclaimed attendee carries that name.
     Two attendees named "Musa Yusuf" and a payee with no phone is a question only a
     person can answer, so it is refused as ambiguous rather than guessed — paying
     the wrong Musa is not a mistake a retry fixes.

An attendee is claimed at most once. Without that, one attendee could back two payee
rows and the ceiling rule would pass while the same person was paid twice.

Nothing here decides what happens next: it returns matches and refusals, and the
caller (ingest, or the late revalidation) turns those into a held sheet, a draft, or
a rejection.
"""

from typing import Any, Optional

from monitoring.services import dedup_key, name_key

from .enums import PAYEE_AMBIGUOUS_NAME, PAYEE_DUPLICATE_ATTENDEE, PAYEE_NOT_ON_ATTENDANCE, PAYEES_EXCEED_ATTENDEES

# How a match was made, recorded on the sheet so an audit can tell an exact identity
# from a name-only one.
METHOD_NAME_PHONE = "name_phone"
METHOD_NAME = "name"


def _v(code: str, path: str, message: str) -> dict:
    return {"code": code, "path": path, "message": message}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _people(count: int, noun: str = "payee") -> str:
    """"1 attendee", "3 attendees" — a worker reads these messages, and "1 attendees"
    reads as a bug in the thing telling them off."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _label(payee: dict, index: int) -> str:
    named = _text(payee.get("full_name"))
    return f"Row {index + 1}" + (f" ({named})" if named else "")


def match_payees(payees: list, attendees: list) -> dict:
    """Match each payee to an attendee.

    `payees` are dicts with at least `full_name` (and usually `phone`); `attendees`
    are `AttendanceService` rows, i.e. dicts carrying `id`, `full_name`, `phone`.

    Returns::

        {
          "rows":   [{"index", "attendee_id" | None, "method" | None}],
          "errors": [{"code", "path", "message"}],
          "counts": {"payees", "attendees", "matched"},
        }

    `errors` empty means the sheet is payable against this attendance. A non-empty
    `errors` list names the rows, because "some payee is not on the sheet" is not
    something a worker can act on.
    """
    payees = list(payees or [])
    attendees = list(attendees or [])
    errors: list[dict] = []

    if len(payees) > len(attendees):
        # Arithmetic, and checked first: no amount of name-matching makes a sheet
        # that pays more people than attended correct.
        errors.append(
            _v(
                PAYEES_EXCEED_ATTENDEES,
                "payees",
                f"The payment sheet has {_people(len(payees))} but the attendance sheet has {_people(len(attendees), 'attendee')}.",
            )
        )

    by_dedup: dict[str, list] = {}
    by_name: dict[str, list] = {}
    for attendee in attendees:
        key = dedup_key(attendee.get("full_name"), attendee.get("phone"))
        if key:
            by_dedup.setdefault(key, []).append(attendee)
        by_name.setdefault(name_key(attendee.get("full_name")), []).append(attendee)

    claimed: set = set()
    rows: list[dict] = []

    def _free(bucket: list) -> list:
        return [a for a in bucket if str(a.get("id")) not in claimed]

    for index, payee in enumerate(payees):
        full_name, phone = payee.get("full_name"), payee.get("phone")
        path = f"payees/{index}/full_name"
        match: Optional[dict] = None
        method: Optional[str] = None

        # Pass 1 — name + phone, the attendance sheet's own notion of one person.
        if _text(phone):
            candidates = _free(by_dedup.get(dedup_key(full_name, phone), []))
            if candidates:
                match, method = candidates[0], METHOD_NAME_PHONE

        # Pass 2 — the name, and only when it is unambiguous.
        if match is None:
            named = _free(by_name.get(name_key(full_name), []))
            if len(named) == 1:
                match, method = named[0], METHOD_NAME
            elif len(named) > 1:
                errors.append(
                    _v(
                        PAYEE_AMBIGUOUS_NAME,
                        path,
                        f"{_label(payee, index)} matches {len(named)} attendees with that name — add the phone number that tells them apart.",
                    )
                )
            elif by_name.get(name_key(full_name)):
                # The name is on the sheet, but every attendee carrying it has
                # already been claimed by an earlier row: the same person twice.
                errors.append(_v(PAYEE_DUPLICATE_ATTENDEE, path, f"{_label(payee, index)} is already paid by an earlier row on this sheet."))
            else:
                errors.append(_v(PAYEE_NOT_ON_ATTENDANCE, path, f"{_label(payee, index)} is not on the attendance sheet for this activity."))

        if match is not None:
            claimed.add(str(match.get("id")))
        rows.append({"index": index, "attendee_id": str(match.get("id")) if match else None, "method": method})

    return {
        "rows": rows,
        "errors": errors,
        "counts": {"payees": len(payees), "attendees": len(attendees), "matched": len(claimed)},
    }


def unmatched_detail(payees: list, result: dict) -> list:
    """The refusals as finance reads them on the sheet — one entry per unmatched row,
    carrying the payee's own name and position rather than a path.

    The same facts as `errors`, addressed to the other audience: the device gets
    `{code, path, message}` to point at a card, finance gets a list of people to look
    into. Derived from one result so the two can never disagree.
    """
    by_path = {e["path"]: e for e in result.get("errors") or [] if e.get("path", "").startswith("payees/")}
    out = []
    for row in result.get("rows") or []:
        if row.get("attendee_id"):
            continue
        index = row["index"]
        payee = payees[index] if index < len(payees) else {}
        error = by_path.get(f"payees/{index}/full_name", {})
        out.append(
            {
                "position": index + 1,
                "full_name": _text(payee.get("full_name")),
                "code": error.get("code", PAYEE_NOT_ON_ATTENDANCE),
                "message": error.get("message", ""),
            }
        )
    return out
