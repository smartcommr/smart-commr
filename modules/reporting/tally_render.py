"""
The tally report → Excel, in the geometry of eHA's paper *OPV Tally Sheet for House to
House Vaccination teams* (W-REP-007.1, phase 47).

Sheet 1 ("Tally Sheet") follows the paper row by row — title, instructions, the
identifier lines, the first-household landmark, the 10 × 10 household grid (number +
derived mark / under-5 / immunized, with band totals), the totals row, the marks row,
the last-household landmark, grand total, zero-dose, vaccine accountability beside the
surveillance questions, supervisor visits, the revisit strategy block and the
signature lines. When the report consolidates MORE than one tally the household grid
cannot be printed (a hundred boxes belong to one team's day), so that block becomes a
single line pointing at the "Tallies" and "Households" sheets, and every other block
carries the sums — which is what a ward or LGA officer reads off the paper anyway.

Sheets 2–4 are plain grids: one row per tally, one row per household, one row per
non-compliance / child-absent household (the reverse side, IPD NC-1).

openpyxl is imported lazily (repo convention). Numbers are computed by the report
service from the rows it just read — the workbook never sums a stored total.
"""

import io
from datetime import date

_TITLE = "OPV Tally Sheet for House to House Vaccination teams - Nigeria"
_INSTRUCTIONS = (
    "Instructions:\n"
    "1. Fill all the identifier details before the start of the activity\n"
    "2. Write the name and address of the first house owner with landmark where the team starts work\n"
    "3. Record data for each household visited in appropriate boxes\n"
    "4. Enquire the total eligible children <5 years old in the household and record it in the appropriate box\n"
    "5. Record the number of children immunized in the same household in the box below\n"
    '6. Put the sign "N" "V","R","Rx" beside each household number in the tally sheet as per the guidelines\n'
    "7. Use separate tally sheet for separate settlement\n"
    "8. Use additional tally sheets if needed to complete visit to all households on that planned day."
)
_SITE_ORDER = ("street", "motor_park", "playground", "school", "water_point", "social_event", "other")
_SITE_LABELS = {"street": "Streets", "motor_park": "Motor parks", "playground": "Playgrounds", "school": "Schools", "water_point": "Water points", "social_event": "Social events", "other": "Other"}
_VACCINES = (("nopv2", "nOPV2"), ("bopv", "bOPV"))
_SIGN_OFF_ROLES = (
    ("team_supervisor", "Signature of the Team Supervisor"),
    ("vws", "Name / signature of Volunteer Ward Supervisor (VWS)"),
    ("wfp", "Name / signature of the Ward Focal Person (WFP)"),
    ("settlement_head", "Name / signature of the Settlement Head"),
)
_LAST = 14  # columns A..N, as the paper


def _join(values, fallback="all"):
    values = [v for v in values if v]
    return ", ".join(values) if values else fallback


def _mark(household):
    marks = household.get("mark") or []
    return " ".join(str(m) for m in marks)


def build_tally_workbook(report: dict, org: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    scope, summary, tallies, detail = report.get("scope") or {}, report.get("summary") or {}, report.get("tallies") or [], report.get("detail")
    single = detail if len(tallies) == 1 and detail else None
    first = tallies[0] if tallies else {}

    wb = Workbook()
    ws = wb.active
    ws.title = "Tally Sheet"

    thin = Side(style="thin", color="000000")
    medium = Side(style="medium", color="000000")
    grid = Border(left=thin, right=thin, top=thin, bottom=thin)
    heavy = Border(left=medium, right=medium, top=medium, bottom=medium)
    fill = PatternFill("solid", fgColor="EEF1F8")
    label_font = Font(name="Arial", bold=True, size=9)
    body_font = Font(name="Arial", size=9)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    wrap = Alignment(vertical="center", wrap_text=True)

    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 12
    for c in range(3, _LAST + 1):
        ws.column_dimensions[get_column_letter(c)].width = 8.5

    def merged(row, text, *, start=1, end=_LAST, font=None, align=None, border=None, height=None):
        if end > start:
            ws.merge_cells(start_row=row, start_column=start, end_row=row, end_column=end)
        cell = ws.cell(row=row, column=start, value=text)
        cell.font = font or body_font
        cell.alignment = align or wrap
        if border:
            for c in range(start, end + 1):
                ws.cell(row=row, column=c).border = border
        if height:
            ws.row_dimensions[row].height = height
        return cell

    def box(row, col, value, *, font=None, align=None, number=False):
        cell = ws.cell(row=row, column=col, value=value)
        cell.font = font or body_font
        cell.alignment = align or (Alignment(horizontal="right", vertical="center") if number else wrap)
        cell.border = grid
        return cell

    # --- header ------------------------------------------------------------------
    r = 1
    merged(r, _TITLE, font=Font(name="Arial", bold=True, size=14), align=center, border=heavy, height=26)
    r += 1
    merged(r, _INSTRUCTIONS, font=Font(name="Arial", size=8), border=grid, height=118)
    r += 1
    when = f"{scope.get('date_from') or '—'}" if scope.get("date_from") == scope.get("date_to") else f"{scope.get('date_from') or '—'} to {scope.get('date_to') or '—'}"
    merged(
        r,
        f"State: {_join(scope.get('states') or [])}        LGA: {_join(scope.get('lgas') or [])}        Ward: {_join(scope.get('wards') or [])}        Date: {when}",
        font=label_font,
        border=grid,
        height=20,
    )
    r += 1
    merged(
        r,
        f"Name of Settlement: {_join(scope.get('settlements') or [])}        Team: {_join(scope.get('teams') or [])}        Organization: {org.get('org_name') or '—'}",
        font=label_font,
        border=grid,
        height=20,
    )
    r += 1
    vaccinators = _join([t.get("vaccinator_names") for t in tallies], "—")
    recorders = _join([t.get("recorder_name") for t in tallies], "—")
    merged(r, f"Name of Vaccinator: {vaccinators}        Name of the Recorder: {recorders}        Field user: {_join(scope.get('workers') or [], '—')}", font=label_font, border=grid, height=20)
    r += 1
    if len(tallies) != 1:
        merged(
            r,
            f"CONSOLIDATED — {scope.get('tally_count', 0)} approved tallies, {len(scope.get('teams') or [])} team(s), {len(scope.get('workers') or [])} field user(s). Approved records only.",
            font=Font(name="Arial", bold=True, size=9, color="9A3412"),
            border=grid,
            height=18,
        )
        r += 1
    r += 1
    merged(
        r,
        (
            f"Name and address of first household owner with landmarks: {first.get('first_household_landmark') or '—'}"
            if single
            else "Name and address of first household owner with landmarks: (per tally — see the Tallies sheet)"
        ),
        border=grid,
        height=18,
    )
    r += 1

    # --- household grid ---------------------------------------------------------
    if single:
        households = {int(h.get("n") or 0): h for h in single.get("households") or [] if str(h.get("n", "")).isdigit()}
        top = max(list(households) + [0])
        bands = max(10, (top + 9) // 10)
        cum_u5 = cum_imm = 0
        for band in range(bands):
            start = band * 10 + 1
            numbers = list(range(start, start + 10))
            box(r, 1, "Household Number", font=label_font)
            box(r, 2, "")
            for i, n in enumerate(numbers):
                h = households.get(n)
                box(r, 3 + i, f"{n} {_mark(h)}".strip() if h else n, font=label_font if h else body_font, align=center)
            box(r, 13, "Total" if band == 0 else "", font=label_font, align=center)
            box(r, 14, "Cumulative" if band == 0 else "", font=label_font, align=center)
            r += 1
            for key, label in (("children_u5", "Total number of under 5 years old children in the household"), ("children_immunized", "Number of under 5 years old children immunized")):
                box(r, 1, label)
                box(r, 2, "")
                band_total = 0
                for i, n in enumerate(numbers):
                    h = households.get(n)
                    value = int(h.get(key) or 0) if h else None
                    band_total += value or 0
                    box(r, 3 + i, value, number=True)
                if key == "children_u5":
                    cum_u5 += band_total
                    box(r, 13, band_total, number=True)
                    box(r, 14, cum_u5, number=True)
                else:
                    cum_imm += band_total
                    box(r, 13, band_total, number=True)
                    box(r, 14, cum_imm, number=True)
                r += 1
    else:
        merged(
            r,
            f"Household grid not printed: {scope.get('tally_count', 0)} tallies consolidated. Every household is listed on the Households sheet; every team's day on the Tallies sheet.",
            font=Font(name="Arial", italic=True, size=9),
            border=grid,
            height=30,
        )
        r += 1

    # --- totals row ---------------------------------------------------------------
    box(r, 1, "Total", font=label_font)
    merged(r, "Total Households Visited", start=2, end=5, font=label_font, border=grid)
    box(r, 6, summary.get("households_visited", 0), font=label_font, number=True)
    merged(r, "Total Children (<5)", start=7, end=9, font=label_font, border=grid)
    box(r, 10, summary.get("children_u5", 0), font=label_font, number=True)
    merged(r, "Immunized", start=11, end=13, font=label_font, border=grid)
    box(r, 14, summary.get("children_immunized", 0), font=label_font, number=True)
    r += 1

    # --- marks row ------------------------------------------------------------------
    marks = {m["site_type"]: m["children_immunized"] for m in summary.get("marks_by_site") or []}
    merged(r, "Number of Children immunized on Streets, Motor Parks, Playgrounds, Schools, Water points, Social events, etc (Marks)", start=1, end=2, font=label_font, border=grid, height=42)
    for i, code in enumerate(_SITE_ORDER):
        box(r, 3 + i, _SITE_LABELS[code], font=label_font, align=center).fill = fill
    merged(r, "Sites visited", start=10, end=12, font=label_font, border=grid, align=center)
    merged(r, "Total (marks)", start=13, end=14, font=label_font, border=grid, align=center)
    r += 1
    merged(r, "", start=1, end=2, border=grid)
    for i, code in enumerate(_SITE_ORDER):
        box(r, 3 + i, marks.get(code, 0), number=True)
    merged(r, summary.get("sites_visited", 0), start=10, end=12, border=grid, align=Alignment(horizontal="right", vertical="center"))
    merged(r, summary.get("out_of_house_total", 0), start=13, end=14, font=label_font, border=grid, align=Alignment(horizontal="right", vertical="center"))
    r += 1
    merged(
        r,
        (
            f"Name and address of last house owner with landmarks: {first.get('last_household_landmark') or '—'}"
            if single
            else "Name and address of last house owner with landmarks: (per tally — see the Tallies sheet)"
        ),
        border=grid,
        height=18,
    )
    r += 1
    merged(r, "Grand Total (children immunized in households + marks)", start=1, end=12, font=label_font, border=grid, align=Alignment(horizontal="right", vertical="center"))
    merged(
        r, int(summary.get("children_immunized", 0)) + int(summary.get("out_of_house_total", 0)), start=13, end=14, font=label_font, border=grid, align=Alignment(horizontal="right", vertical="center")
    )
    r += 1

    # --- zero dose + vaccine accountability + surveillance ----------------------------
    vials = {v["vaccine"]: v for v in summary.get("vaccine_accountability") or []}
    merged(r, "Vaccine Accountability", start=1, end=1, font=label_font, border=grid)
    box(r, 2, "nOPV2", font=label_font, align=center)
    box(r, 3, "bOPV", font=label_font, align=center)
    merged(r, "Zero Dose Children immunized (0-11 months)", start=4, end=11, font=label_font, border=grid)
    merged(r, summary.get("zero_dose_0_11", 0), start=12, end=14, border=grid, align=Alignment(horizontal="right", vertical="center"))
    r += 1
    rows = (
        ("vials_received", "Vaccine Vials Received"),
        ("vials_used", "Vaccine Vials Used"),
        ("vials_returned", "Vaccine Vials Returned Unused"),
        ("balance", "Balance (received − used − returned)"),
    )
    side = [
        ("Zero Dose Children immunized (12-59 months)", summary.get("zero_dose_12_59", 0)),
        ("Number of AFP cases seen in this Settlement", summary.get("afp_cases_seen", 0)),
        (
            "Have you seen any Guinea worm disease in this settlement in the last 12 months",
            ("Yes" if summary.get("guinea_worm_reports") else "No") if single else f"{summary.get('guinea_worm_reports', 0)} of {scope.get('tally_count', 0)} tallies: Yes",
        ),
        ("Children absent / non-compliant recorded at the door", f"{summary.get('children_absent', 0)} absent · {summary.get('children_noncompliant', 0)} non-compliant"),
    ]
    for (key, label), (side_label, side_value) in zip(rows, side):
        box(r, 1, label, font=label_font)
        box(r, 2, (vials.get("nopv2") or {}).get(key, 0), number=True)
        box(r, 3, (vials.get("bopv") or {}).get(key, 0), number=True)
        merged(r, side_label, start=4, end=11, font=label_font, border=grid)
        merged(r, side_value, start=12, end=14, border=grid, align=Alignment(horizontal="right", vertical="center"))
        r += 1

    # --- supervisor visits ---------------------------------------------------------------
    visits = (single or {}).get("supervisor_visits") or []
    merged(r, "Group Supervisors Visit Details", start=1, end=3, font=label_font, border=grid)
    for i, label in enumerate(("First Visit", "Second Visit", "Third Visit")):
        merged(r, label, start=4 + 3 * i, end=6 + 3 * i, font=label_font, border=grid, align=center)
    merged(r, "Other supervisors (name, time)", start=13, end=14, font=label_font, border=grid, align=center)
    r += 1
    if single:
        merged(r, "Household number when the supervisor met the team; supervisor and time", start=1, end=3, border=grid, height=30)
        for i in range(3):
            v = visits[i] if i < len(visits) else {}
            text = f"HH {v.get('household_at_meet', '')} → {v.get('household_at_leave', '')}\n{v.get('supervisor_name', '')} {v.get('time', '')}".strip() if v else ""
            merged(r, text, start=4 + 3 * i, end=6 + 3 * i, border=grid, align=center)
        merged(r, "\n".join(f"{v.get('supervisor_name', '')} {v.get('time', '')}".strip() for v in visits[3:]) or "", start=13, end=14, border=grid)
    else:
        merged(
            r,
            f"{summary.get('supervisor_visits', 0)} supervisor visits recorded across {scope.get('tally_count', 0)} tallies (per tally on the Tallies sheet)",
            start=1,
            end=14,
            border=grid,
            height=18,
        )
    r += 1

    # --- revisit strategy ------------------------------------------------------------------
    kinds = summary.get("revisit_by_kind") or {}
    absent, nc = kinds.get("child_absent") or {}, kinds.get("noncompliance") or {}
    merged(r, "Revisit Strategy", font=label_font, border=grid, align=center)
    r += 1
    merged(r, "Child Absent Details", start=1, end=2, font=label_font, border=grid)
    merged(r, "Household", start=3, end=4, font=label_font, border=grid, align=center)
    merged(r, "Children", start=5, end=6, font=label_font, border=grid, align=center)
    merged(r, "Non Compliance Household Details", start=7, end=11, font=label_font, border=grid)
    merged(r, "Household", start=12, end=13, font=label_font, border=grid, align=center)
    box(r, 14, "Children", font=label_font, align=center)
    r += 1
    strategy = (
        ("Identified and Recorded", absent.get("households", 0), absent.get("children", 0), "Non Compliance Household identified and recorded", nc.get("households", 0), nc.get("children", 0)),
        (
            "Revisited and Resolved",
            absent.get("resolved_households", 0),
            absent.get("resolved_children", 0),
            "Non Compliance Household revisited and resolved",
            nc.get("resolved_households", 0),
            nc.get("resolved_children", 0),
        ),
        (
            "Pending Child Absent",
            absent.get("pending_households", 0),
            max(absent.get("children", 0) - absent.get("resolved_children", 0), 0),
            "Pending Non Compliance",
            nc.get("pending_households", 0),
            max(nc.get("children", 0) - nc.get("resolved_children", 0), 0),
        ),
    )
    for label_a, hh_a, ch_a, label_n, hh_n, ch_n in strategy:
        merged(r, label_a, start=1, end=2, border=grid)
        merged(r, hh_a, start=3, end=4, border=grid, align=Alignment(horizontal="right", vertical="center"))
        merged(r, ch_a, start=5, end=6, border=grid, align=Alignment(horizontal="right", vertical="center"))
        merged(r, label_n, start=7, end=11, border=grid)
        merged(r, hh_n, start=12, end=13, border=grid, align=Alignment(horizontal="right", vertical="center"))
        box(r, 14, ch_n, number=True)
        r += 1

    # --- signatures -------------------------------------------------------------------------
    sign_offs = {s.get("role"): s for s in ((single or {}).get("sign_offs") or [])}
    by_role = summary.get("sign_offs_by_role") or {}
    for role, label in _SIGN_OFF_ROLES:
        if single:
            s = sign_offs.get(role)
            text = f"{label}: {s.get('user_name') or ''} — recorded {str(s.get('at') or '')[:10]}" if s else f"{label}: ____________________"
        else:
            text = f"{label}: recorded on {by_role.get(role, 0)} of {scope.get('tally_count', 0)} tallies"
        merged(r, text, border=grid, height=18)
        r += 1
    r += 1
    merged(
        r,
        f"Approved tallies only (review-gated). Generated {date.today().isoformat()} by SMART CoMM-R · sign-offs are recorded as review actions, never images.",
        font=Font(name="Arial", italic=True, size=8, color="6B7280"),
    )

    # --- grids ------------------------------------------------------------------------------
    def table(title, columns, rows):
        sheet = wb.create_sheet(title[:31])
        for i, (key, label, width) in enumerate(columns):
            sheet.column_dimensions[get_column_letter(i + 1)].width = width
            cell = sheet.cell(row=1, column=i + 1, value=label)
            cell.font = label_font
            cell.fill = fill
            cell.border = grid
            cell.alignment = center
        for r_i, row in enumerate(rows, start=2):
            for c_i, (key, _label, _width) in enumerate(columns):
                cell = sheet.cell(row=r_i, column=c_i + 1, value=row.get(key))
                cell.font = body_font
                cell.border = grid
        sheet.freeze_panes = "A2"

    def worker(t):
        return (t.get("field_user") or {}).get("name") or ""

    tally_columns = [
        ("implementation_date", "Date", 12),
        ("state", "State", 12),
        ("lga", "LGA", 14),
        ("ward", "Ward", 14),
        ("settlement", "Settlement", 18),
        ("team_code", "Team", 8),
        ("worker", "Field user", 18),
        ("vaccinator_names", "Vaccinator(s)", 18),
        ("recorder_name", "Recorder", 14),
        ("households_visited", "Households", 10),
        ("children_u5", "Children <5", 10),
        ("children_immunized", "Immunized", 10),
        ("coverage", "Coverage", 9),
        ("out_of_house_total", "Marks", 8),
        ("sites_visited", "Sites", 7),
        ("zero_dose_0_11", "ZDI 0–11m", 9),
        ("zero_dose_12_59", "ZDI 12–59m", 9),
        ("children_absent", "Absent", 8),
        ("children_noncompliant", "Non-compliant", 12),
        ("afp", "AFP", 6),
        ("guinea", "Guinea worm", 10),
        ("nopv2_received", "nOPV2 recv", 10),
        ("nopv2_used", "nOPV2 used", 10),
        ("nopv2_returned", "nOPV2 ret", 10),
        ("bopv_received", "bOPV recv", 10),
        ("bopv_used", "bOPV used", 10),
        ("bopv_returned", "bOPV ret", 10),
        ("identified", "Revisit: identified", 12),
        ("resolved", "Revisit: resolved", 12),
        ("pending", "Revisit: pending", 12),
        ("sign_offs", "Sign-offs", 22),
        ("first_household_landmark", "First household", 24),
        ("last_household_landmark", "Last household", 24),
    ]
    tally_rows = []
    for t in tallies:
        vs = {v["vaccine"]: v for v in t.get("vaccine_accountability") or []}
        rev = t.get("revisit") or {}
        tally_rows.append(
            {
                **t,
                "worker": worker(t),
                "coverage": f"{round((t.get('coverage_rate') or 0) * 100)}%" if t.get("coverage_rate") is not None else "",
                "afp": t.get("afp_cases_seen", 0),
                "guinea": "Yes" if t.get("guinea_worm_seen") else "No",
                **{f"{code}_{k}": (vs.get(code) or {}).get(f"vials_{k}", 0) for code, _l in _VACCINES for k in ("received", "used", "returned")},
                "identified": rev.get("identified", 0),
                "resolved": rev.get("revisited_resolved", 0),
                "pending": rev.get("pending", 0),
                "sign_offs": ", ".join(t.get("sign_offs") or []),
            }
        )
    table("Tallies", tally_columns, tally_rows)

    household_columns = [
        ("implementation_date", "Date", 12),
        ("settlement", "Settlement", 18),
        ("team_code", "Team", 8),
        ("worker", "Field user", 18),
        ("n", "Household #", 10),
        ("mark_text", "Mark", 7),
        ("children_u5", "Children <5", 10),
        ("children_immunized", "Immunized", 10),
        ("zero_dose_0_11", "ZDI 0–11m", 9),
        ("zero_dose_12_59", "ZDI 12–59m", 9),
        ("children_absent", "Absent", 8),
        ("children_noncompliant", "Non-compliant", 12),
        ("head_name", "Household head", 20),
        ("location_street", "Location / street", 20),
        ("absent_reason_code", "Reason absent", 16),
        ("noncompliance_reason_code", "Reason non-compliance", 20),
        ("reason_other", "Other reason", 18),
    ]
    household_rows = [
        {**h, "implementation_date": t.get("implementation_date"), "settlement": t.get("settlement"), "team_code": t.get("team_code"), "worker": worker(t), "mark_text": _mark(h)}
        for t in tallies
        for h in (t.get("households") or [])
    ]
    table("Households", household_columns, household_rows)

    site_rows = [
        {
            **s_,
            "implementation_date": t.get("implementation_date"),
            "settlement": t.get("settlement"),
            "team_code": t.get("team_code"),
            "worker": worker(t),
            "site_label": _SITE_LABELS.get(s_.get("site_type"), s_.get("site_type")),
        }
        for t in tallies
        for s_ in (t.get("sites") or [])
    ]
    site_columns = [
        ("implementation_date", "Date", 12),
        ("settlement", "Settlement", 18),
        ("team_code", "Team", 8),
        ("worker", "Field user", 18),
        ("n", "Site #", 8),
        ("site_label", "Type of site", 14),
        ("children_immunized", "Children immunized", 12),
    ]
    table("Sites", site_columns, site_rows)

    revisit_columns = [
        ("implementation_date", "Date", 12),
        ("settlement", "Settlement (A)", 18),
        ("team_code", "Team", 8),
        ("household_number", "Household number put by team", 12),
        ("head_name", "Head of household / school (B)", 22),
        ("location_street", "Location / street (C)", 20),
        ("children_absent_count", "Children absent (D1)", 10),
        ("children_noncompliant_count", "Non-compliance (D2)", 10),
        ("absent_reason_code", "Reason absent (E1)", 16),
        ("noncompliance_reason_code", "Reason non-compliance (E2)", 18),
        ("revisited", "Revisited? (F)", 10),
        ("revisit_date", "Date of revisit", 12),
        ("children_immunized_on_revisit", "Immunized on revisit (G)", 12),
        ("children_not_immunized", "Not immunized (H)", 12),
        ("who_intervened_code", "Who intervened (I)", 16),
        ("who_intervened", "Who intervened (name)", 18),
    ]
    seen_days = set()
    revisit_rows = []
    for t in tallies:
        if t.get("dip_day") in seen_days:
            continue  # merged rows are per DIP day; a duplicate tally for the day prints them once
        seen_days.add(t.get("dip_day"))
        for row in t.get("noncompliance_rows") or []:
            revisited = "Yes" if str(row.get("revisited") or "").lower() in ("yes", "true") else "No"
            revisit_rows.append(
                {**row, "implementation_date": t.get("implementation_date"), "settlement": row.get("settlement") or t.get("settlement"), "team_code": t.get("team_code"), "revisited": revisited}
            )
    table("Revisits (NC-1)", revisit_columns, revisit_rows)

    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()
