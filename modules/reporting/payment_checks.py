"""
Payload-shape checks for REP-03 (W-REP-013, M-REP-008) — pure module, no models.

The counterpart to `monitoring.visit_checks` and held to the same discipline: **the
device blocks submit on these rules and the server mirrors them exactly**, so a sheet
that passed on the handset is never refused on arrival for a rule the handset could
have caught, and a tampered or stale-client payload is still refused.

Why these are not left to the published JSON Schema:

* **The account number and the phone.** `PaymentRow` declares
  `validators=[validate_nuban]` and `[validate_ng_phone_number]`, and neither ever
  runs: the ingest handler writes rows with `objects.create`, which does not run
  field validators — the same trap `visit_checks` was written for. The schema's
  `pattern` catches a malformed NUBAN on a conformant client; this catches it
  whatever the client did, and says which row.
* **The amount.** JSON Schema's `minimum` is enforced only if the value is a number;
  a string amount slips through as a string and lands in a `PositiveIntegerField`.

What is deliberately **not** here: whether the payees are on the attendance sheet.
That is not a property of the payload — it needs the session — so it lives in
`payment_matching` and runs in the ingest handler, where a refusal can name the rows.
"""

from typing import Any

from django.core.exceptions import ValidationError

from common.validators import validate_ng_phone_number, validate_nuban

from .enums import NO_PAYEES, PAYEE_ACCOUNT_INVALID, PAYEE_AMOUNT_INVALID, PAYEE_NAME_REQUIRED, PAYEE_PHONE_INVALID


def _v(code: str, path: str, message: str) -> dict:
    return {"code": code, "path": path, "message": message}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _label(row: dict, index: int) -> str:
    """How a refusal names the row: by the payee if they are named, by position if
    not — a worker scrolling a card list needs to find the card."""
    return _text(row.get("full_name")) or f"row {index + 1}"


def check_payment(payload: dict) -> list[dict]:
    """REP-03: every payee is named, and any bank detail given is a real one.

    Ordered by payload position, the convention MON-02/04 and REP-06/07 share, so the
    device can put each violation on the card it belongs to.
    """
    violations: list[dict] = []
    payload = payload or {}
    payees = payload.get("payees") or []

    if not payees:
        # A payment sheet with nobody on it is not a record of anything. Refused with
        # a message rather than accepted as an empty sheet somebody has to notice.
        return [_v(NO_PAYEES, "payees", "Add at least one payee before sending the payment sheet.")]

    for i, row in enumerate(payees):
        row = row or {}
        if not _text(row.get("full_name")):
            violations.append(_v(PAYEE_NAME_REQUIRED, f"payees/{i}/full_name", f"Enter the payee's full name ({_label(row, i)})."))

        phone = _text(row.get("phone"))
        if phone:
            try:
                validate_ng_phone_number(phone)
            except ValidationError:
                violations.append(
                    _v(PAYEE_PHONE_INVALID, f"payees/{i}/phone", f"Enter a valid 11-digit Nigerian phone number for {_label(row, i)} (e.g. 08012345678).")
                )

        account = _text(row.get("account_number"))
        if account:
            try:
                validate_nuban(account)
            except ValidationError:
                violations.append(_v(PAYEE_ACCOUNT_INVALID, f"payees/{i}/account_number", f"A NUBAN account number is exactly 10 digits ({_label(row, i)})."))

        amount = row.get("amount")
        if amount is not None and (isinstance(amount, bool) or not isinstance(amount, int) or amount < 0):
            violations.append(_v(PAYEE_AMOUNT_INVALID, f"payees/{i}/amount", f"Enter the amount for {_label(row, i)} as a whole number of naira."))

    return violations
