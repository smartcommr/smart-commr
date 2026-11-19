"""
DIP (MOB-13) → formatted Excel workbook.

Reproduces the day-plan section of the source workbook's "DIP (Mobilization tool)"
sheet: a header block, a transposed day grid (each field is a row, Day 1..N are
columns), the approval sign-offs, a catchment-map placeholder, and the
place-listing table. The tally sheet (campaign execution) is a Monitoring-component
concern (W-MOB13-040) and is intentionally omitted — a footnote says so.

openpyxl is imported lazily (repo convention). This is the first styled workbook
in the codebase, so the small style helpers live here rather than in a shared util.
"""

import io

# The transposed day-grid rows: (context key, verbatim sheet label).
_DAY_FIELDS = [
    ("settlement_name", "Name of the Settlement / Rural / Urban Area - Street"),
    ("distance_time_from_takeoff", "Distance from the take-off point and time required to reach the settlement"),
    ("transport", "Type of transport required"),
    ("settlement_profile", "Settlement Profile"),
    ("scattered_households", "Does this settlement have scattered households? (if yes, list heads)"),
    ("high_risk", "Is the settlement / Urban area high risk?"),
    ("start_point", "Name of the first household owner with landmarks (Start Point)"),
    ("via_midpoint", "Via / Midpoint / Landmark"),
    ("end_point", "Name of the last household owner with landmarks (End Point)"),
    ("important_places", "Important Places to be covered by H-to-H team"),
    ("team_meeting_point", "Team Meeting Point"),
    ("social_event", "Social Event"),
    ("households_planned", "Number of Households Planned to be visited"),
    ("vaccine_doses_required", "Vaccine Doses Required"),
    ("vials_given", "Number of Vials of vaccine Given"),
    ("safety_boxes", "Number of safety Boxes"),
]

# Recorded after the day (W-MOB13-060) — its own block under its own heading, so the
# `_DAY_FIELDS` block above stays a faithful mirror of the official form.
_OUTCOME_FIELDS = [
    ("implementation_status", "Implementation status"),
    ("outcome_reason", "Reason (if not fully achieved)"),
    ("outcome_comment", "Comment"),
    ("outcome_recorded", "Recorded by / at"),
]

_SIGN_OFF_ORDER = [("team_supervisor", "Team Supervisor"), ("group_supervisor", "Group Supervisor"), ("wfp", "WFP")]


def build_dip_workbook(ctx: dict, org: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "DIP"

    thin = Side(style="thin", color="B8BCC8")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")
    wrap_center = Alignment(wrap_text=True, vertical="center", horizontal="center")
    label_font = Font(bold=True, size=10)
    title_font = Font(bold=True, size=14, color="21295C")
    header_fill = PatternFill("solid", fgColor="EEF1F8")
    section_font = Font(bold=True, size=11, color="21295C")

    days = ctx.get("days", [])
    n_days = max(len(days), 1)
    last_col = 1 + n_days  # col A = labels, then one per day

    def _merge_row(row: int, text: str, *, font=None, fill=None, align=None, span=None):
        end = span or last_col
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=end)
        cell = ws.cell(row=row, column=1, value=text)
        if font:
            cell.font = font
        if fill:
            cell.fill = fill
        cell.alignment = align or Alignment(wrap_text=True, vertical="center")
        return cell

    r = 1
    # 1. Title block.
    _merge_row(r, org.get("org_name") or "Detailed Implementation Plan", font=title_font)
    ws.row_dimensions[r].height = 22
    r += 1
    _merge_row(r, "Detailed Implementation Plan (DIP) — Micro-planning", font=Font(bold=True, size=11))
    r += 2

    # 2. Header block (label: value lines).
    header_lines = [
        f"Round: {ctx.get('round_label', '')}   Year: {ctx.get('year', '')}",
        f"State: {ctx.get('state_name', '')}    LGA: {ctx.get('lga_name', '')}    Ward: {ctx.get('ward_name', '')}",
        f"Team code: {ctx.get('team_code', '')}    Settlement head: {ctx.get('settlement_head', '')}    Status: {ctx.get('status_label', '')}",
    ]
    for line in header_lines:
        _merge_row(r, line, font=Font(size=10))
        r += 1
    r += 1

    # 3. Transposed day grid.
    ws.cell(row=r, column=1, value="Field").font = label_font
    ws.cell(row=r, column=1).fill = header_fill
    ws.cell(row=r, column=1).border = border
    for d in range(n_days):
        date = days[d]["date"] if d < len(days) and days[d].get("date") else ""
        cell = ws.cell(row=r, column=2 + d, value=f"Day {d + 1}" + (f"\n({date})" if date else ""))
        cell.font = label_font
        cell.fill = header_fill
        cell.alignment = wrap_center
        cell.border = border
    r += 1

    for key, label in _DAY_FIELDS:
        lc = ws.cell(row=r, column=1, value=label)
        lc.font = label_font
        lc.alignment = wrap
        lc.border = border
        for d in range(n_days):
            value = days[d].get(key, "") if d < len(days) else ""
            vc = ws.cell(row=r, column=2 + d, value=value)
            vc.alignment = wrap
            vc.border = border
        ws.row_dimensions[r].height = 30
        r += 1
    r += 1

    # 3b. Implementation outcome — what the team recorded after each day (W-MOB13-060).
    _merge_row(r, "Implementation outcome (recorded after the day)", font=section_font)
    r += 1
    for key, label in _OUTCOME_FIELDS:
        lc = ws.cell(row=r, column=1, value=label)
        lc.font = label_font
        lc.alignment = wrap
        lc.border = border
        for d in range(n_days):
            value = days[d].get(key, "") if d < len(days) else ""
            vc = ws.cell(row=r, column=2 + d, value=value)
            vc.alignment = wrap
            vc.border = border
        r += 1
    r += 1

    # 4. Sign-offs.
    _merge_row(r, "Approval sign-offs", font=section_font)
    r += 1
    by_role = {s.get("role_code"): s for s in ctx.get("sign_offs", [])}
    for code, label in _SIGN_OFF_ORDER:
        signed = by_role.get(code)
        value = f"{signed['user_name']} — {signed['at']}" if signed else "________________________"
        lc = ws.cell(row=r, column=1, value=f"Signature of the {label}:")
        lc.font = Font(size=10)
        lc.border = border
        vc = ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=last_col)
        cell = ws.cell(row=r, column=2, value=value)
        cell.alignment = Alignment(vertical="center")
        cell.border = border
        r += 1
    r += 1

    # 5. Catchment-area map placeholder.
    map_note = "Catchment area map: attached (view in the app)" if ctx.get("catchment_map_attached") else "Map of the Vaccination Team Catchment area (attach / draw day-by-day activity)"
    cell = _merge_row(r, map_note, font=Font(italic=True, size=10))
    cell.border = border
    ws.row_dimensions[r].height = 40
    r += 2

    # 6. Place-listing table.
    _merge_row(r, "Listing of Important Places to be covered", font=section_font)
    r += 1
    place_headers = ["Day of Activity", "Name of Settlement", "Islamic", "Quranic", "Nursery", "Primary", "Weekly", "Daily", "Evening", "Planned timings for visit", "Number Target"]
    # Group markers: Schools spans Islamic..Primary; Market spans Weekly..Evening.
    ws.cell(row=r, column=3, value="Schools").font = label_font
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=6)
    ws.cell(row=r, column=3).alignment = wrap_center
    ws.cell(row=r, column=7, value="Market").font = label_font
    ws.merge_cells(start_row=r, start_column=7, end_row=r, end_column=9)
    ws.cell(row=r, column=7).alignment = wrap_center
    r += 1
    for col, head in enumerate(place_headers, start=1):
        cell = ws.cell(row=r, column=col, value=head)
        cell.font = label_font
        cell.fill = header_fill
        cell.alignment = wrap_center
        cell.border = border
    r += 1
    tick = "✓"
    for place in ctx.get("places", []):
        row_vals = [
            place.get("day_label", ""),
            place.get("settlement", ""),
            tick if place.get("school_islamic") else "",
            tick if place.get("school_quranic") else "",
            tick if place.get("school_nursery") else "",
            tick if place.get("school_primary") else "",
            tick if place.get("market_type") == "Weekly" else "",
            tick if place.get("market_type") == "Daily" else "",
            tick if place.get("market_type") == "Evening" else "",
            place.get("planned_visit_timing", ""),
            place.get("number_target", ""),
        ]
        for col, val in enumerate(row_vals, start=1):
            cell = ws.cell(row=r, column=col, value=val)
            cell.border = border
            cell.alignment = wrap_center if col >= 3 else wrap
        r += 1
    if not ctx.get("places"):
        _merge_row(r, "No places listed.", span=11, align=Alignment(horizontal="center"))
        r += 1
    r += 1

    # 7. Tally-sheet footnote.
    footnote = (
        "Note: the tally sheet (co-administration / house-to-house execution — visit statuses, "
        "vaccine accountability, supervisor visits) is captured by the Monitoring component "
        "(W-MOB13-040) and is not part of this plan export."
    )
    _merge_row(r, footnote, font=Font(italic=True, size=9, color="6B7280"))
    ws.row_dimensions[r].height = 30

    # Column widths.
    ws.column_dimensions["A"].width = 42
    for d in range(n_days):
        ws.column_dimensions[get_column_letter(2 + d)].width = 24
    # Ensure place-listing columns beyond the day grid stay readable.
    for col in range(2, max(last_col, 11) + 1):
        letter = get_column_letter(col)
        if ws.column_dimensions[letter].width is None or ws.column_dimensions[letter].width < 12:
            ws.column_dimensions[letter].width = 12

    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()
