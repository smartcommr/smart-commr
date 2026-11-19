"""
Spreadsheet import plumbing shared by every "download a template, fill it, upload it"
flow: reference data (W-SYS-010/011), communities and the plan grids (phase 52).

Two halves:

  * `build_workbook` — a styled, empty data sheet plus any number of reference sheets,
    each optionally arming an Excel list dropdown on one data column. The dropdowns are
    what make a template usable: the columns nobody can guess (an LGA's code, a status
    code from an option list) become a pick list.
  * `parse_upload` — an uploaded `.xlsx` or `.csv` → plain row dicts whose every cell
    is a trimmed string, because importers validate against text and Excel types an
    all-digit code as a float (`NG001001` would otherwise arrive as `1001.0`).

openpyxl is imported lazily (repo convention).
"""

import csv
import hashlib
import io

_XLSX_SUFFIXES = (".xlsx", ".xlsm")
_XLSX_CONTENT_TYPES = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel.sheet.macroEnabled.12",
)

DEFAULT_WIDTH = 20
# Rows to leave a dropdown armed for; well past any hand-typed import.
DROPDOWN_ROWS = 5000


def build_workbook(*, sheet_title: str, columns: list[str], references: list[dict] | None = None, widths: dict | None = None, notes: list[str] | None = None) -> bytes:
    """A styled, empty import sheet plus optional reference sheets.

    Each reference is `{"title", "headers", "rows", "dropdown_column"?, "dropdown_index"?}`:
    its rows are written to their own sheet, and when `dropdown_column` names one of
    `columns`, that column's cells become a list validation over the reference sheet's
    `dropdown_index`-th column (first by default). `notes`, when given, go on a final
    "how to fill this in" sheet.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    widths = widths or {}
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1F3B4D")

    def _write_header(ws, headers: list[str], sized: bool = True) -> None:
        ws.append(headers)
        for i, name in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=i)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")
            ws.column_dimensions[get_column_letter(i)].width = widths.get(name, DEFAULT_WIDTH) if sized else 28
        ws.freeze_panes = "A2"

    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]
    _write_header(ws, columns)

    for reference in references or []:
        ref = wb.create_sheet(reference["title"][:31])
        _write_header(ref, reference["headers"], sized=False)
        for row in reference["rows"]:
            ref.append(row)
        column = reference.get("dropdown_column")
        # An empty reference (a fresh install has no wards) has nothing to point at.
        if not column or column not in columns or not reference["rows"]:
            continue
        letter = get_column_letter(columns.index(column) + 1)
        source = get_column_letter((reference.get("dropdown_index") or 0) + 1)
        # NB: openpyxl's showDropDown flag is inverted — setting it True *hides* the
        # arrow in Excel. Leave it unset.
        dv = DataValidation(
            type="list",
            formula1=f"='{ref.title}'!${source}$2:${source}${len(reference['rows']) + 1}",
            allow_blank=True,
            errorTitle="Not on the list",
            error=f"Pick a {column} from the '{ref.title}' sheet.",
        )
        ws.add_data_validation(dv)
        dv.add(f"{letter}2:{letter}{DROPDOWN_ROWS}")

    if notes:
        sheet = wb.create_sheet("How to fill this in")
        sheet.column_dimensions["A"].width = 110
        for line in notes:
            sheet.append([line])

    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def _cell(value) -> str:
    """A worksheet cell as an importer expects it: a trimmed string, ints not floats,
    dates as ISO."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if hasattr(value, "isoformat") and hasattr(value, "year"):
        text = value.isoformat()
        # A datetime typed as a plain date comes back with midnight attached.
        return text[:10] if text.endswith("T00:00:00") or len(text) == 10 else text
    return str(value).strip()


def _rows_from_xlsx(raw: bytes) -> list[dict]:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 — a corrupt upload is user error, not a 500
        raise ValueError(f"That file could not be read as a spreadsheet ({exc}).") from exc

    # The template's data sheet is first; reference sheets follow it.
    ws = wb.worksheets[0]
    rows_iter = ws.iter_rows(values_only=True)
    header = next(rows_iter, None)
    if not header:
        return []
    columns = [_cell(h) for h in header]

    rows: list[dict] = []
    for values in rows_iter:
        cells = [_cell(v) for v in values]
        if not any(cells):  # blank spacer row, or the tail of a template
            continue
        rows.append({col: cells[i] if i < len(cells) else "" for i, col in enumerate(columns) if col})
    return rows


def _rows_from_csv(raw: bytes) -> list[dict]:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("That file is not valid UTF-8 text. Save it as .xlsx or as UTF-8 CSV.") from exc
    return [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(io.StringIO(text))]


def parse_upload(upload) -> tuple[list[dict], dict]:
    """-> (rows, {"filename", "file_sha256"}); raises ValueError with a message the
    uploader can act on.

    The hash goes into the import's audit record (FR-W-011), which is why the bytes
    are read once up front rather than streamed straight into a parser.
    """
    raw = upload.read()
    name = (getattr(upload, "name", "") or "").lower()
    content_type = (getattr(upload, "content_type", "") or "").lower()
    source = {"filename": getattr(upload, "name", "") or "", "file_sha256": hashlib.sha256(raw).hexdigest()}

    if name.endswith(".xls"):
        raise ValueError("Save the file as .xlsx — the legacy .xls format is not supported.")
    if name.endswith(_XLSX_SUFFIXES) or content_type in _XLSX_CONTENT_TYPES:
        return _rows_from_xlsx(raw), source
    return _rows_from_csv(raw), source


def match_choice(value: str, choices: dict) -> tuple[str | None, bool]:
    """Resolve a typed cell against `{code: label}` → `(code, ok)`.

    A template's dropdown offers labels, because a person reads labels; an older file or
    a hand-typed CSV may carry codes. Either is accepted, case-insensitively. Blank is
    `(None, True)` — whether blank is allowed is the importer's call, not this one's.
    """
    text = (value or "").strip()
    if not text:
        return None, True
    folded = text.casefold()
    for code, label in (choices or {}).items():
        if folded == str(code).casefold() or folded == str(label or "").casefold():
            return code, True
    return None, False


def int_cell(value: str, *, minimum: int | None = 0) -> tuple[int | None, bool]:
    """A whole-number cell → `(int, ok)`. Accepts "1,250" (as typed) and "1250.0"."""
    text = (value or "").replace(",", "").strip()
    if not text:
        return None, True
    try:
        number = float(text)
    except ValueError:
        return None, False
    if not number.is_integer() or (minimum is not None and number < minimum):
        return None, False
    return int(number), True
