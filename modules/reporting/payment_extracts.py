"""
Deterministic validators for a photographed payment sheet (W-REP-014) — pure module,
no models.

The counterpart to `monitoring.extracts`, and deliberately **not** shared with it: a
module's non-`services` files are private (W-BE-001), and hoisting the shipped Tier-B
attendance validators into `common/` to serve a second caller is a larger change than
the ~40 lines of grid mechanics it would save. What *is* shared is what should be —
the flag shape, the column contract's structure, and the review-gate discipline.

**Why these rules matter more here than on an attendance sheet.** A misread name on an
attendance sheet is a wrong name; a reviewer catches it or a supervisor does. A misread
digit on this sheet sends money to a stranger's account, and nobody catches it until
the money is gone. Phase 23 measured that the placeholder VLM reports confidence 1.00
on cells it reads wrong, so confidence cannot be the defence. These can:

  * **the two totals.** A payment sheet prints a payee count and a naira total at the
    foot of the page, and both are arithmetic the model cannot fake. The count catches
    a row read twice or skipped. The money total catches the error no format rule can —
    `4,500` read as `45,000` is a perfectly valid amount in a perfectly valid row, and
    the only thing that disagrees with it is the sum;
  * **NUBAN and NG-phone shape**, which reject a digit dropped or added;
  * **the attendance subset**, checked here as a *flag* rather than at commit as a
    refusal, because a reviewer holding the photograph is exactly the person who can
    tell a transcription error from a payee who genuinely should not be on the sheet.

Everything here highlights and explains. Nothing here decides: the commit gate
(`PaymentExtractService`) is what actually holds, and the subset rule is enforced for
real when the sheet is matched against its session.
"""

from typing import Any, Optional

from django.core.exceptions import ValidationError

from common.validators import validate_ng_phone_number, validate_nuban
from monitoring.enums import LOW_CONFIDENCE_THRESHOLD

from .enums import PAYMENT_EXTRACT_REQUIRED, PAYMENT_TOTAL_TOLERANCE, PaymentExtractFlagCode

# A validator flag is about the data; a highlight is about the reading. The reviewer
# sees both, and the distinction is what lets the screen rank them.
SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"


def flag_id(code: str, row_id, column: str, page: int = None) -> str:
    """A flag's stable identity — `code:row_id:column`, plus `:pN` for a page-level one.

    Keyed by the row's **id**, never its position: the reviewer's visits are recorded
    against these ids, every save re-runs every rule, and rows are added and deleted
    during a review. A position-keyed id would slide a recorded visit onto a different
    cell — and on this sheet that cell holds an account number.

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


def account_key(full_name, account_number) -> str:
    """Normalized name + account digits — this sheet's notion of one payment.

    Not `dedup_key`'s name + phone: two people can share a household phone and both be
    paid, but the same name paid twice into the same account is either a row read twice
    or somebody paid twice.
    """
    name = " ".join(str(full_name or "").strip().lower().split())
    digits = "".join(ch for ch in str(account_number or "") if ch.isdigit())
    return f"{name}|{digits}" if (name and digits) else ""


def amount_of(row: dict) -> Optional[int]:
    """The row's amount as whole naira, or None when it is not a number.

    Commas and a currency symbol are tolerated because a page carries them and the
    transcription passes cells through verbatim — the prompt asks the model not to
    tidy anything, and this is where the tidying belongs instead.
    """
    raw = value_of(row, "amount")
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return int(raw) if float(raw).is_integer() else None
    text = str(raw or "").strip().replace(",", "").replace("₦", "").replace("N", "")
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def validate(rows: list, header: dict, *, previous: list = None, attendees: Optional[list] = None, pages: Optional[list] = None) -> list:
    """Every flag for this transcription, sheet-level first then by row.

    `previous` carries the flags as they stood before an edit, so a visit already
    recorded survives re-validation: a reviewer who looked at a cell, corrected the row
    above it and triggered a re-run has still looked at it.

    `attendees` is the activity's attendance when the server holds it, which turns the
    subset rule into per-row flags the reviewer can act on with the page in front of
    them. Absent, those flags are simply not raised — the rule is still enforced at
    commit, where it is a refusal rather than a hint.
    """
    visited = {flag["id"]: flag.get("visited_at") for flag in (previous or []) if flag.get("id")}
    flags = [*_sheet_flags(rows, header), *_sequence_flags(rows, pages), *_row_flags(rows, attendees)]
    for flag in flags:
        flag["visited_at"] = visited.get(flag["id"])
    return flags


def _sequence_flags(rows: list, pages: Optional[list] = None) -> list:
    """The serial numbers, within each page and across the bundle (phase 41).

    `monitoring.extracts._sequence_flags`, mirrored — and on this sheet it is not a
    nicety. The real eHA payment form, the Dambam WDC bundle that prompted phase 41,
    prints **no** payee count and **no** naira total on any of its sixteen pages. Every
    arithmetic defence the module docstring above rests on is therefore absent on the
    commonest real form, and the S/No column — running unbroken 1 → 160 — is the only
    check left that a page was not read short, missed, or photographed twice.

    Silent when the form carries no serial numbers, for the reason `_sheet_flags` is
    silent about a blank total.
    """
    numbered = [row for row in rows if isinstance(value_of(row, "s_no"), int)]
    if not numbered:
        return []

    flags, by_page = [], {}
    for row in rows:
        by_page.setdefault(int(row.get("page_number") or 1), []).append(row)

    for page in pages or []:
        number = int(page.get("page_number") or 0)
        if number and not by_page.get(number):
            flags.append(
                _flag(
                    PaymentExtractFlagCode.PAGE_SEQUENCE_GAP,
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
        serials = [(row, value_of(row, "s_no")) for row in by_page[number]]
        first_numbered = next(((row, serial) for row, serial in serials if isinstance(serial, int)), None)

        if first_numbered and previous_page_last is not None:
            row, serial = first_numbered
            expected = previous_page_last + 1
            if serial != expected:
                flags.append(
                    _flag(
                        PaymentExtractFlagCode.PAGE_SEQUENCE_GAP,
                        row.get("row_id"),
                        row.get("index"),
                        "s_no",
                        f"Page {number} starts at S/No {serial}, but the previous page ended at {previous_page_last} — expected {expected}. "
                        + (
                            "A page of the bundle is missing, and the payees on it will not be paid."
                            if serial > expected
                            else "A page may have been photographed twice, which would pay the same people twice."
                        ),
                        SEVERITY_ERROR,
                    )
                )

        last = None
        for row, serial in serials:
            if not isinstance(serial, int):
                continue
            if last is not None and serial != last + 1:
                flags.append(
                    _flag(
                        PaymentExtractFlagCode.ROW_SEQUENCE_GAP,
                        row.get("row_id"),
                        row.get("index"),
                        "s_no",
                        f"S/No jumps from {last} to {serial} on page {number}. Either a payee was missed, or a serial number was misread.",
                        SEVERITY_ERROR,
                    )
                )
            last = serial
        if last is not None:
            previous_page_last = last
    return flags


def _sheet_flags(rows: list, header: dict) -> list:
    """The two totals printed at the foot of the page.

    Each is only checked when the sheet states it. A blank total is the common case on
    a real page and is evidence of nothing — flagging it would teach the reviewer to
    dismiss flags, which is the one habit this feature cannot afford.
    """
    header = header or {}
    flags = []

    stated_rows = (header.get("stated_total") or {}).get("value")
    if isinstance(stated_rows, int) and stated_rows > 0 and stated_rows != len(rows):
        flags.append(
            _flag(
                PaymentExtractFlagCode.ROW_COUNT_MISMATCH,
                None,
                None,
                "",
                f"The sheet states {stated_rows} payees but {len(rows)} rows were transcribed. "
                "Check for a row the model missed, a blank row it invented, or a miscount on the page.",
                SEVERITY_ERROR,
            )
        )

    stated_amount = (header.get("stated_amount") or {}).get("value")
    if isinstance(stated_amount, int) and stated_amount > 0:
        total = sum(amount_of(row) or 0 for row in rows)
        if abs(total - stated_amount) > PAYMENT_TOTAL_TOLERANCE:
            flags.append(
                _flag(
                    PaymentExtractFlagCode.TOTAL_AMOUNT_MISMATCH,
                    None,
                    None,
                    "",
                    f"The rows add up to ₦{total:,} but the sheet's own total is ₦{stated_amount:,} "
                    f"(a difference of ₦{abs(total - stated_amount):,}). This is the check that catches a digit "
                    "read wrong in a row that otherwise looks perfectly valid — compare every amount with the page.",
                    SEVERITY_ERROR,
                )
            )
    return flags


def _row_flags(rows: list, attendees: Optional[list]) -> list:
    known = _attendance_names(attendees)
    flags: list = []
    seen: dict[str, int] = {}

    for position, row in enumerate(rows):
        row_id, index = row.get("row_id"), row.get("index", position)

        for column in PAYMENT_EXTRACT_REQUIRED:
            if column == "amount":
                if amount_of(row) is None:
                    flags.append(
                        _flag(
                            PaymentExtractFlagCode.MISSING_REQUIRED,
                            row_id,
                            index,
                            column,
                            "A payment needs an amount — type what the page says, or delete the row.",
                            SEVERITY_ERROR,
                        )
                    )
                continue
            if not str(value_of(row, column) or "").strip():
                flags.append(
                    _flag(
                        PaymentExtractFlagCode.MISSING_REQUIRED,
                        row_id,
                        index,
                        column,
                        "This cell is required and is empty — type what the page says, or delete the row.",
                        SEVERITY_ERROR,
                    )
                )

        amount = amount_of(row)
        if amount is not None and amount < 0:
            flags.append(_flag(PaymentExtractFlagCode.INVALID_AMOUNT, row_id, index, "amount", "An amount cannot be negative.", SEVERITY_ERROR))

        account = value_of(row, "account_number")
        if str(account or "").strip() and not _passes(validate_nuban, account):
            flags.append(
                _flag(
                    PaymentExtractFlagCode.INVALID_NUBAN,
                    row_id,
                    index,
                    "account_number",
                    f"“{account}” is not a 10-digit NUBAN. Compare it digit by digit with the page — this is the cell that decides where the money goes.",
                    SEVERITY_ERROR,
                )
            )

        phone = value_of(row, "phone")
        if str(phone or "").strip() and not _passes(validate_ng_phone_number, phone):
            flags.append(
                _flag(
                    PaymentExtractFlagCode.INVALID_NG_PHONE,
                    row_id,
                    index,
                    "phone",
                    f"“{phone}” is not an 11-digit Nigerian number. Compare it with the page — the sheet itself may be wrong.",
                    SEVERITY_WARNING,
                )
            )

        key = account_key(value_of(row, "full_name"), account)
        if key and key in seen:
            flags.append(
                _flag(
                    PaymentExtractFlagCode.DUPLICATE_IN_SHEET,
                    row_id,
                    index,
                    "full_name",
                    f"Same name and account as row {seen[key] + 1}. Either this person is being paid twice, or one row was read twice.",
                    SEVERITY_ERROR,
                )
            )
        elif key:
            seen[key] = index

        name = _name_key(value_of(row, "full_name"))
        if known is not None and name and name not in known:
            flags.append(
                _flag(
                    PaymentExtractFlagCode.NOT_ON_ATTENDANCE,
                    row_id,
                    index,
                    "full_name",
                    "Nobody with this name is on the attendance for this activity. It may be a misread name — or somebody who should not be on the sheet.",
                    SEVERITY_ERROR,
                )
            )

        flags.extend(_confidence_flags(row))
    return flags


def _confidence_flags(row: dict) -> list:
    """Low-confidence highlights, one per cell carrying a value the model doubted.

    Advisory by design and, on this sheet, close to decoration: the placeholder VLM
    reports 1.00 on cells it reads wrong (phase 23), so a highlight that never fires
    is not protection. The totals and the format rules above are what actually catch a
    wrong digit; this is here for a model that reports confidence honestly.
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
                    PaymentExtractFlagCode.LOW_CONFIDENCE,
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
        # Which page of the bundle to put in front of the reviewer (phase 41): somebody
        # checking the account number on row 137 must be looking at page 14.
        "page_number": page,
        "column": column,
        "message": message,
        "visited_at": None,
    }


def _attendance_names(attendees: Optional[list]) -> Optional[set]:
    if attendees is None:
        return None
    return {_name_key(a.get("full_name")) for a in attendees if _name_key(a.get("full_name"))}


def _name_key(value) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _passes(validator, value: Any) -> bool:
    try:
        validator(str(value).strip())
    except ValidationError:
        return False
    return True
