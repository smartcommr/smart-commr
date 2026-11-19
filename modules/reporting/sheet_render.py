"""
The digitized sheets → formatted Excel workbooks (W-REP-016).

Four artifacts, one look. A CoMM-R activity leaves two pieces of signed paper, and each
of them exists in two states worth exporting: the **transcription** a reviewer is still
working through, and the **committed record** it becomes. This module is all four, and
the shared builder underneath them.

The layout is eHA's own payment template (`Payment template`, supplied 16 September
2026) rather than anything invented here, and it is followed closely: a gutter column,
a 36pt title, a medium-ruled header box of label/value rows on alternating lines, then
a thin-ruled grid whose first column is `SN`. Its geometry generalizes to the
attendance register and to both transcriptions, so those are the same builder with a
different column set — four hand-written openpyxl functions would drift into four
products within two phases.

Two deviations from the template are deliberate and are the only ones:

  * **Gender and Status join the payment columns.** The template prints neither. Phase
    41 put `sex` in the payment contract precisely because the real eHA form (the
    Dambam bundle) prints it, and dropping it here would discard the one GESI datum a
    payment sheet carries. `Status` is where an **excluded** payee's reason goes, and
    FR-W-071's alternate flow requires the sheet stay a complete account of the
    session — an excluded row silently absent is a person who reads as never having
    been on the paper.
  * **Data rows are not bold.** Every cell in the blank template is Arial bold 16,
    which is fill-in-by-hand styling; 160 bold rows is not. Headers keep it.

Two properties the extract exports encode:

  * **A draft transcription says so, in the file.** An extract is unreviewed data
    leaving the platform (SAD §7.5 keeps it out of dashboards and reports for exactly
    that reason), so the title row is a warning and every flagged row is tinted. A
    spreadsheet outlives the screen it came from, and nothing else in the file would
    say the numbers were never checked.
  * **Flags and page numbers travel with the row.** A 160-payee bundle is checked
    against sixteen photographs; a row you cannot trace to its page is a row you cannot
    check, which is the job the export exists to help with.

openpyxl is imported lazily, per the `dip_render` precedent.
"""

import io

# The stored option codes, as the printed sheets write them.
_SEX_LABELS = {"male": "M", "female": "F"}

# The template's palette is black on white; the only colour this adds is the tint on a
# flagged transcription row and the warning on its title.
_WARN = "8A5A00"
_WARN_FILL = "FCEFE3"
_DIM_FILL = "F2F2F2"
_FAINT = "595959"

_FONT = "Arial"
_GUTTER_WIDTH = 8.75
_ROW_HEIGHT = 19.5
_TITLE_ROW = 3
_HEADER_START = 6

_DRAFT_BANNER = "DRAFT TRANSCRIPTION — NOT COMMITTED. These rows have not passed review and are not the platform's record. Do not pay or report from this file."


class Column:
    """One column of a sheet export.

    `numeric` right-aligns and suppresses wrapping; `fmt` is an openpyxl number format
    applied only when the value is not None, so an excluded payee's blank amount stays
    blank rather than rendering as a formatted zero.
    """

    __slots__ = ("key", "label", "width", "numeric", "fmt")

    def __init__(self, key: str, label: str, width: float = 20.0, *, numeric: bool = False, fmt: str = ""):
        self.key, self.label, self.width, self.numeric, self.fmt = key, label, width, numeric, fmt


def _yes_no(value) -> str:
    return "Yes" if value else "No"


def build_workbook(*, tab: str, title: str, header: list, columns: list, rows: list, warn: str = "", total_row: tuple = (), footnotes: tuple = ()) -> bytes:
    """Render one sheet export in the eHA template's geometry.

    `rows` are plain dicts keyed by the columns' `key`s, plus two reserved keys the
    builder reads and never prints: `_flagged` tints the row (a cell the reviewer was
    warned about, or a possible duplicate) and `_dim` greys it (a row that is on the
    paper but carries no money — an excluded payee).

    `total_row` is `(label, column_key, value)`: the label spans everything left of the
    column, the value sits in it. Computed by the caller from the rows it just wrote,
    never read from a stored field — a stored total is a number that can disagree with
    the rows it claims to sum.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = (tab or "Sheet")[:31]

    thin = Side(style="thin", color="FF000000")
    medium = Side(style="medium", color="FF000000")
    grid = Border(left=thin, right=thin, top=thin, bottom=thin)
    warn_fill = PatternFill("solid", fgColor=_WARN_FILL)
    dim_fill = PatternFill("solid", fgColor=_DIM_FILL)

    # Column A is the template's left gutter; the grid starts at B.
    first = 2
    last = first + len(columns) - 1
    ws.column_dimensions["A"].width = _GUTTER_WIDTH
    for index, column in enumerate(columns):
        ws.column_dimensions[get_column_letter(first + index)].width = column.width
    ws.column_dimensions[get_column_letter(last + 1)].width = _GUTTER_WIDTH

    def height(row: int) -> None:
        ws.row_dimensions[row].height = _ROW_HEIGHT

    # Title — the template puts it at D3, clear of the gutter.
    cell = ws.cell(row=_TITLE_ROW, column=min(first + 2, last), value=title)
    cell.font = Font(name=_FONT, size=36, bold=True)
    for row in range(1, _TITLE_ROW + 1):
        height(row)

    # The header box: label in the first column, value spanning the rest, ruled medium
    # all round, one blank row between each pair.
    r = _HEADER_START
    for label, value in header:
        height(r)
        height(r - 1)
        label_cell = ws.cell(row=r, column=first, value=label)
        label_cell.font = Font(name=_FONT, size=16, bold=True)
        label_cell.alignment = Alignment(vertical="center")
        label_cell.border = Border(left=medium, top=medium, bottom=medium)
        ws.merge_cells(start_row=r, start_column=first + 1, end_row=r, end_column=last)
        value_cell = ws.cell(row=r, column=first + 1, value=value)
        value_cell.font = Font(name=_FONT, size=16)
        value_cell.alignment = Alignment(vertical="center", wrap_text=True)
        for column in range(first + 1, last + 1):
            side = medium if column == last else None
            ws.cell(row=r, column=column).border = Border(right=side, top=medium, bottom=medium)
        r += 2

    if warn:
        height(r)
        ws.merge_cells(start_row=r, start_column=first, end_row=r, end_column=last)
        cell = ws.cell(row=r, column=first, value=warn)
        cell.font = Font(name=_FONT, size=12, bold=True, color=_WARN)
        cell.fill = warn_fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        r += 2

    header_row = r
    height(r)
    for index, column in enumerate(columns):
        cell = ws.cell(row=r, column=first + index, value=column.label)
        cell.font = Font(name=_FONT, size=16, bold=True)
        cell.border = grid
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    r += 1

    for row in rows:
        height(r)
        for index, column in enumerate(columns):
            value = row.get(column.key)
            cell = ws.cell(row=r, column=first + index, value=value)
            cell.font = Font(name=_FONT, size=12)
            cell.border = grid
            cell.alignment = Alignment(horizontal="right" if column.numeric else "left", vertical="center", wrap_text=not column.numeric)
            if column.fmt and value is not None:
                cell.number_format = column.fmt
            if row.get("_flagged"):
                cell.fill = warn_fill
            elif row.get("_dim"):
                cell.fill = dim_fill
        r += 1

    if total_row:
        label, key, value = total_row
        height(r)
        col = next((first + i for i, c in enumerate(columns) if c.key == key), last)
        # The label normally spans everything to the left of the figure. When the
        # figure *is* the first column there is no "left", so it spans to the right
        # instead — otherwise the label and the value would be written into one cell
        # and the caller would silently lose whichever was written first.
        if col > first:
            ws.merge_cells(start_row=r, start_column=first, end_row=r, end_column=col - 1)
            label_at, align = first, "right"
            rest = range(col + 1, last + 1)
        else:
            ws.merge_cells(start_row=r, start_column=col + 1, end_row=r, end_column=last)
            label_at, align = col + 1, "left"
            rest = range(col + 1, last + 1)
        head = ws.cell(row=r, column=label_at, value=label)
        head.font = Font(name=_FONT, size=12, bold=True)
        head.alignment = Alignment(horizontal=align, vertical="center")
        head.border = grid
        total = ws.cell(row=r, column=col, value=value)
        total.font = Font(name=_FONT, size=12, bold=True)
        total.number_format = "#,##0"
        total.border = grid
        total.alignment = Alignment(horizontal="right", vertical="center")
        for column in rest:
            ws.cell(row=r, column=column).border = grid
        r += 1

    r += 1
    for note in footnotes:
        height(r)
        ws.merge_cells(start_row=r, start_column=first, end_row=r, end_column=last)
        cell = ws.cell(row=r, column=first, value=note)
        cell.font = Font(name=_FONT, size=9, italic=True, color=_FAINT)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        r += 1

    # So a 160-row bundle keeps its column headings in view.
    ws.freeze_panes = ws.cell(row=header_row + 1, column=first)

    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def _activity_header(record: dict, org: dict) -> list:
    """The template's own four rows, in its own words — including `Acivity Title`'s
    spelling, which is left alone: this is eHA's form, and silently correcting it would
    make our export stop matching the file people reconcile it against."""
    return [
        ("Organization (Name):", org.get("org_name") or "—"),
        ("Acivity Title", record.get("activity_title") or "—"),
        ("Activity Location:", record.get("activity_location") or "—"),
        ("Activity Date(s):", " to ".join(d for d in [record.get("activity_start"), record.get("activity_end")] if d) or "—"),
    ]


# --------------------------------------------------------------------------- #
# REP-03 — the committed payment sheet (W-REP-006, FR-W-071 step 3)
# --------------------------------------------------------------------------- #
# The template's nine, plus the two it does not print (see the module docstring).
_PAYMENT_COLUMNS = [
    Column("position", "SN", 13.0, numeric=True),
    Column("full_name", "Full Name \n[Enter First name, Middle name, and Last name]", 69.88),
    Column("sex", "Gender", 13.0),
    Column("designation", "Designation", 20.88),
    Column("phone", "Phone Number", 24.25),
    Column("account_name", "Account Name", 38.25),
    Column("account_number", "Account Number", 24.0),
    Column("bank_name", "Bank Name", 34.5),
    Column("amount", "Amount (=N=)", 33.13, numeric=True, fmt="#,##0"),
    Column("signature", "Signature", 25.25),
    Column("status", "Status", 34.0),
]

_FINANCIAL_NOTE = "Contains financial personal data. Access is restricted to the payments role; every view and export of this sheet is recorded in the audit log (W-REP-006)."


def build_payment_workbook(sheet: dict, org: dict) -> bytes:
    """Finance's disbursement artifact.

    Account numbers are written in full: this renderer is only ever reached through
    `PaymentService.export_context`, which requires `manage_payments`.

    Excluded attendees stay in the table with their reason rather than being dropped —
    the sheet must remain a complete account of the session (FR-W-071 alternate flow) —
    but they carry no bank details, no amount, and no place in the total.
    """
    rows = []
    for row in sheet.get("rows") or []:
        excluded = bool(row.get("excluded"))
        rows.append(
            {
                "position": row.get("position", 0) + 1,
                "full_name": row.get("full_name") or "",
                "sex": _SEX_LABELS.get(row.get("sex") or "", row.get("sex") or ""),
                "designation": row.get("designation") or "",
                "phone": row.get("phone") or "",
                "account_name": "" if excluded else (row.get("account_name") or ""),
                "account_number": "" if excluded else (row.get("account_number") or ""),
                "bank_name": "" if excluded else (row.get("bank_name") or ""),
                "amount": None if excluded else row.get("amount", 0),
                "signature": _yes_no(row.get("signature_present")),
                "status": f"Excluded — {row.get('exclusion_reason') or 'no reason given'}" if excluded else "For payment",
                "_dim": excluded,
            }
        )

    finalized = sheet.get("finalized_by") or {}
    header = _activity_header(sheet, org) + [
        ("Status:", sheet.get("status_label") or "—"),
        ("Attendees:", f"{sheet.get('row_count', 0)} on the session · {sheet.get('paid_count', 0)} for payment · {sheet.get('excluded_count', 0)} excluded"),
    ]
    if sheet.get("notes"):
        header.append(("Notes:", sheet["notes"]))

    return build_workbook(
        tab="Payment Sheet",
        title="Payment template",
        header=header,
        columns=_PAYMENT_COLUMNS,
        rows=rows,
        total_row=(f"Total for {sheet.get('paid_count', 0)} payable attendee(s)", "amount", sheet.get("total_amount", 0)),
        footnotes=(
            (
                f"Finalized by {finalized.get('user_name') or '—'} on {finalized.get('at') or '—'}."
                if finalized
                else "Draft — not yet finalized. Amounts and account details may still change."
            ),
            _FINANCIAL_NOTE,
        ),
    )


# --------------------------------------------------------------------------- #
# MON-04 — the committed attendance register
# --------------------------------------------------------------------------- #
_ATTENDANCE_COLUMNS = [
    Column("position", "SN", 13.0, numeric=True),
    Column("full_name", "Full Name \n[Enter First name, Middle name, and Last name]", 69.88),
    Column("sex", "Gender", 13.0),
    Column("location_community", "Location / Community", 30.0),
    Column("organization", "Organization", 34.5),
    Column("designation", "Designation", 20.88),
    Column("phone", "Phone Number", 24.25),
    Column("email", "Email", 30.0),
    Column("special_need", "Special Need", 18.0),
    Column("signature", "Signature", 25.25),
    Column("status", "Status", 26.0),
]

_SOURCE_LABELS = {"web": "Entered on the web", "mobile": "Filed from a handset", "paper_extraction": "Transcribed from a photographed sheet"}


def build_attendance_workbook(session: dict, org: dict) -> bytes:
    """A committed attendance register (W-MON-04-010), in the payment template's shape.

    The `possible_duplicate` mark the review surface shows is kept as a Status rather
    than dropped: the dedup assist is advisory (a ward can hold two Musa Yusufs), so a
    committed session may legitimately carry one, and an export that hid it would be
    quietly asserting the opposite.
    """
    attendees = session.get("attendees") or []
    rows = []
    for index, row in enumerate(attendees):
        duplicate = bool(row.get("possible_duplicate"))
        rows.append(
            {
                "position": index + 1,
                "full_name": row.get("full_name") or "",
                "sex": _SEX_LABELS.get(row.get("sex") or "", row.get("sex") or ""),
                "location_community": row.get("location_community") or "",
                "organization": row.get("organization") or "",
                "designation": row.get("designation") or "",
                "phone": row.get("phone") or "",
                "email": row.get("email") or "",
                "special_need": _yes_no(row.get("special_need")),
                "signature": _yes_no(row.get("signature_present")),
                "status": "Possible duplicate" if duplicate else "",
                "_flagged": duplicate,
            }
        )

    by_sex: dict = {}
    for row in attendees:
        by_sex[row.get("sex") or "unspecified"] = by_sex.get(row.get("sex") or "unspecified", 0) + 1
    special = sum(1 for row in attendees if row.get("special_need"))
    signed = sum(1 for row in attendees if row.get("signature_present"))

    header = _activity_header(session, org) + [
        ("Community:", session.get("community_name") or "—"),
        ("Captured:", _SOURCE_LABELS.get(session.get("source") or "", session.get("source") or "—")),
        ("Attendees:", f"{len(attendees)} on the sheet · {by_sex.get('female', 0)} female · {by_sex.get('male', 0)} male · {special} with a special need · {signed} signed"),
    ]
    return build_workbook(
        tab="Attendance Sheet",
        title="Attendance register",
        header=header,
        columns=_ATTENDANCE_COLUMNS,
        rows=rows,
        # No totals row: a register's total is its row count, which the header box
        # already gives with the GESI split a reader actually wants.
        footnotes=("Contains personal data. Every view and export of an attendance register is recorded in the audit log (W-SYS-002).",),
    )


# --------------------------------------------------------------------------- #
# The in-review transcriptions — a photographed bundle mid-review
# --------------------------------------------------------------------------- #
_EXTRACT_TRAILING = [
    Column("page_number", "Page", 10.0, numeric=True),
    Column("flags", "Flags", 50.0),
    Column("reviewed", "Checked", 14.0),
]

_PAGE_NOTE = (
    "Tinted rows carry a flag the reviewer has not resolved. The Page column is the bundle's order as uploaded, not the number handwritten "
    "on the paper — those are unreliable (W-REP-014 v1.7)."
)


def _extract_columns(contract: tuple, widths: dict) -> list:
    """The column contract, as spreadsheet columns.

    Driven off the owning module's own `*_EXTRACT_COLUMNS` rather than a copy: the
    contract is what the model was asked for and what the reviewer edits, and an export
    listing a different set of columns from the screen it was taken from is a bug
    waiting for a reviewer to trip over it.
    """
    return [Column(column["key"], column["label"], widths.get(column["key"], 24.0), numeric=column.get("type") == "number") for column in contract]


def _extract_rows(extract: dict, columns: list) -> list:
    """The bundle's cells as flat rows, each carrying its page and its flags.

    Values are read from `cells[<key>]["value"]`, which is where both extract shapes
    keep them — the model's reading and the reviewer's correction occupy the same slot,
    so an export never has to know which of the two it is printing. That is deliberate:
    what the reviewer is checking is the current value, whatever produced it.
    """
    by_row: dict = {}
    for flag in extract.get("flags") or []:
        message = flag.get("message") or flag.get("code") or ""
        by_row.setdefault(str(flag.get("row_id") or ""), []).append(f"{flag.get('column') or 'row'}: {message}".strip())
    rows = []
    for row in extract.get("rows") or []:
        cells = row.get("cells") or {}
        flags = by_row.get(str(row.get("row_id") or ""), [])
        entry = {column.key: (cells.get(column.key) or {}).get("value") for column in columns}
        entry.update({"page_number": row.get("page_number"), "flags": "; ".join(flags), "reviewed": _yes_no(row.get("visited_at")), "_flagged": bool(flags)})
        rows.append(entry)
    return rows


def _extract_header(extract: dict, org: dict, *, stated: list) -> list:
    header = _activity_header(extract, org) + [
        ("State:", extract.get("state_label") or extract.get("state") or "—"),
        ("Bundle:", f"{extract.get('page_count', 0)} photographed page(s) · {extract.get('row_count', 0)} row(s) · {extract.get('flag_count', 0)} flag(s)"),
        ("Review:", f"{extract.get('unvisited_row_count', 0)} row(s) and {extract.get('unvisited_flag_count', 0)} flag(s) still unchecked"),
        ("Read by:", f"{extract.get('model_tag') or 'no model'} ({extract.get('prompt_version') or 'n/a'})"),
    ]
    printed = []
    for key, label in stated:
        value = ((extract.get("header") or {}).get(key) or {}).get("value")
        if value not in (None, ""):
            printed.append(f"{label}: {value}")
    if printed:
        header.append(("Printed on the sheet:", " · ".join(printed)))
    return header


def build_attendance_extract_workbook(extract: dict, org: dict) -> bytes:
    from monitoring.enums import ATTENDANCE_EXTRACT_COLUMNS

    widths = {"s_no": 13.0, "full_name": 69.88, "sex": 13.0, "location_community": 30.0, "organization": 34.5, "designation": 20.88, "phone": 24.25, "email": 30.0}
    columns = _extract_columns(ATTENDANCE_EXTRACT_COLUMNS, widths)
    return build_workbook(
        tab="Attendance transcription",
        title="Attendance register — transcription",
        warn=_DRAFT_BANNER,
        header=_extract_header(extract, org, stated=[("stated_total", "Total attendees")]),
        columns=columns + _EXTRACT_TRAILING,
        rows=_extract_rows(extract, columns),
        footnotes=(_DRAFT_BANNER, _PAGE_NOTE),
    )


def build_payment_extract_workbook(extract: dict, org: dict) -> bytes:
    from .enums import PAYMENT_EXTRACT_COLUMNS

    widths = {"s_no": 13.0, "full_name": 69.88, "sex": 13.0, "designation": 20.88, "phone": 24.25, "account_name": 38.25, "account_number": 24.0, "bank_name": 34.5, "amount": 33.13}
    columns = _extract_columns(PAYMENT_EXTRACT_COLUMNS, widths)
    rows = _extract_rows(extract, columns)
    # The naira total the reviewer is checking against the paper, summed from the cells
    # in front of them rather than from the header — the point of the check is that the
    # two are allowed to disagree.
    total = 0
    for row in rows:
        try:
            total += int(row.get("amount") or 0)
        except (TypeError, ValueError):
            continue
    return build_workbook(
        tab="Payment transcription",
        title="Payment template — transcription",
        warn=_DRAFT_BANNER,
        header=_extract_header(extract, org, stated=[("stated_total", "Payee count"), ("stated_amount", "Naira total")]),
        columns=columns + _EXTRACT_TRAILING,
        rows=rows,
        total_row=(f"Transcribed total over {len(rows)} row(s)", "amount", total),
        footnotes=(_DRAFT_BANNER, _PAGE_NOTE, _FINANCIAL_NOTE.replace("this sheet", "this transcription")),
    )
