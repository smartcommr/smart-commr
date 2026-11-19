"""
Cross-field validators for the two mobile-captured monitoring tools (MON-02, MON-04)
— pure module, no models.

The companion to ``crosschecks.py``, which holds the campaign-execution arithmetic
for REP-06/07 and owns the golden corpus shared verbatim with the Flutter repo. Same
discipline, same violation shape: **the device blocks submit on these rules and the
server mirrors them exactly**, so a record that passed on-device is never rejected on
arrival for a rule the device could have caught, and a tampered or stale-client
payload is still refused.

Why these two rules are here rather than in the published JSON Schema:

* **MON-02 — at least one focus area assessed.** The 13 areas are a fixed grid and
  the device pre-creates all 13 rows (`preset_items`), each with `status: ""` until
  the supervisor answers it. So "did this visit happen" cannot be asked with
  `minItems`: thirteen untouched rows satisfy any count. Worse,
  `_normalize_focus_areas` fills a *missing* list out to 13 blank rows too, so a
  visit submitted with no focus areas at all materialized into a complete-looking
  record whose compliance strip read `{done: 0, not_done: 0, not_applicable: 0}` —
  indistinguishable from a real visit where nothing was in place. JSON Schema can say
  "an item exists"; it cannot say "an item has been answered" without `contains`,
  which the device's validator does not implement — and a rule only the server
  enforces is a rule the worker discovers after the fact.

* **MON-04 — an attendee needs a name, and a phone that is given must be a real
  one.** `AttendanceRow.phone` carries `validators=[validate_ng_phone_number]` and
  the declaration never ran: `_replace_rows` uses `objects.create`, which does not
  run field validators. So the model promised a check it never performed.
  `full_name` is likewise unconstrained on the digital path — the
  `ATTENDANCE_EXTRACT_REQUIRED` gate covers only the Tier-B paper flow — and an
  attendance record whose attendee has no name is not evidence of anyone attending.

Both rules are applied at **mobile ingest**, and deliberately not pushed down into
`_replace_rows` or across the web paths:

* `_replace_rows` runs during *materialization*, after the record has been accepted
  and a reviewer has approved it. Refusing there would drop an approved capture with
  a log line — the silent-loss shape D4 and D7 were about. Ingest is the last moment
  a person can still fix the number, and the device is standing in front of the
  attendee.
* The **Tier-B paper path deliberately permits** an odd phone number: `extracts`
  flags it and lets the reviewer accept it, because "the sheet itself may be wrong,
  which is worth knowing before payment prefill" — highlight, never gate. Enforcing
  NG-11 in `AttendanceService.create` would silently overrule that decision for every
  committed sheet, so it stays where the requirement is (M-NFR-007's device/server
  agreement), not everywhere the model is written to.

A violation is ``{"code", "path", "message"}``, exactly as in ``crosschecks``:
`code` is machine-readable and additive-only (the device switches on it), `path` is
the "/"-joined payload path, and `message` is the sentence the field worker reads.
"""

from typing import Any

from common.validators import validate_ng_phone_number
from django.core.exceptions import ValidationError

from .enums import SupervisionStatus

# Machine codes. Additive only.
CODE_NO_AREA_ASSESSED = "NO_AREA_ASSESSED"
CODE_ATTENDEE_NAME_REQUIRED = "ATTENDEE_NAME_REQUIRED"
CODE_ATTENDEE_PHONE_INVALID = "ATTENDEE_PHONE_INVALID"

#: The three answers that count as "assessed". `""` is a legal stored value — it is
#: how an unanswered area of the fixed grid is represented — and deliberately not one
#: of these.
_ASSESSED = {SupervisionStatus.DONE, SupervisionStatus.NOT_DONE, SupervisionStatus.NOT_APPLICABLE}


def _v(code: str, path: str, message: str) -> dict:
    return {"code": code, "path": path, "message": message}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _attendee_label(item: dict, index: int) -> str:
    """What the field worker sees on the card: their name, else the 1-based position.

    An unnamed attendee is the case that brings us here, so the position is the only
    thing left to point at — and it is the card's own number on screen.
    """
    return _text(item.get("full_name")) or f"#{index + 1}"


def check_supervision(payload: dict) -> list[dict]:
    """MON-02 (M-MON02-010): a visit must assess at least one of the 13 focus areas."""
    payload = payload or {}
    areas = payload.get("focus_areas") or []
    for area in areas:
        if _text((area or {}).get("status")) in _ASSESSED:
            return []
    return [
        _v(
            CODE_NO_AREA_ASSESSED,
            "focus_areas",
            "Mark at least one focus area Done, Not done or N/A before submitting this visit.",
        )
    ]


def check_attendance(payload: dict) -> list[dict]:
    """MON-04 (M-MON04-010): every attendee is named, and any phone given is valid.

    Ordered by payload position so the device can surface each violation on the card
    it belongs to, the same convention REP-06/07 use.
    """
    violations: list[dict] = []
    payload = payload or {}

    for i, row in enumerate(payload.get("attendees") or []):
        row = row or {}
        if not _text(row.get("full_name")):
            violations.append(_v(CODE_ATTENDEE_NAME_REQUIRED, f"attendees/{i}/full_name", f"Enter the attendee's full name (attendee {_attendee_label(row, i)})."))
        phone = _text(row.get("phone"))
        if phone:
            try:
                validate_ng_phone_number(phone)
            except ValidationError:
                violations.append(
                    _v(
                        CODE_ATTENDEE_PHONE_INVALID,
                        f"attendees/{i}/phone",
                        f"Enter a valid 11-digit Nigerian phone number for {_attendee_label(row, i)} (e.g. 08012345678).",
                    )
                )
    return violations
