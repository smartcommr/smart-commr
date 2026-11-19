"""
A narrative report as a Word document (W-REP-010).

The second .docx the application renders, built from the **same context** the PDF
template reads (`ReportService._render_context`), so the two formats cannot drift.
It shares `profile_render`'s palette and its by-hand OXML conventions (schema-ordered
property elements, PAGE/NUMPAGES fields); the helpers are re-stated here as module
functions because the profile's live nested inside its builder — when a third
document arrives, hoisting them into one module is the obvious next step.

Unlike the profile, the letterhead here **does** carry the organization's logo: the
service reads the bytes once through the media seam and passes them in
(`org_logo_bytes`), so a zip of forty reports fetches it once, not forty times.
"""

from __future__ import annotations

import io
import re
from html import unescape
from typing import Any, Optional

from .profile_render import ACCENT, BODY_FONT, FAINT, INK, MUTED, PBDR_ORDER, PPR_ORDER, RULE, SHADE_HEAD, SUBTITLE, TCPR_ORDER

_TAG = re.compile(r"<[^>]+>")
_PARA_BREAK = re.compile(r"</p>|<br\s*/?>|</li>|</h[1-6]>", re.I)


def _dash(value: Any) -> str:
    if value is None or value == "" or value == []:
        return "—"
    return str(value)


def paragraphs_of(html: str) -> list[str]:
    """Rich text → plain paragraphs. The editor stores `<p>…</p>` blocks; anything
    else degrades to its text. Word gets paragraphs, never markup."""
    if not html:
        return []
    text = _PARA_BREAK.sub("\n", html)
    text = _TAG.sub("", text)
    text = unescape(text)
    return [line.strip() for line in text.split("\n") if line.strip()]


def build_report_docx(ctx: dict) -> bytes:
    """Render a report context (`ReportService._render_context`) to .docx bytes."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    def rgb(hex_str: str) -> RGBColor:
        return RGBColor(int(hex_str[0:2], 16), int(hex_str[2:4], 16), int(hex_str[4:6], 16))

    def insert_ordered(parent, element, order: list[str]) -> None:
        rank = {qn(tag): n for n, tag in enumerate(order)}
        mine = rank[element.tag]
        for child in parent:
            if rank.get(child.tag, -1) > mine:
                child.addprevious(element)
                return
        parent.append(element)

    def shade(element, fill: str) -> None:
        is_para = element.tag == qn("w:p")
        pr = element.get_or_add_pPr() if is_para else element.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), fill)
        insert_ordered(pr, shd, PPR_ORDER if is_para else TCPR_ORDER)

    def border(paragraph, side: str, size: int = 6, color: str = RULE, space: int = 4) -> None:
        pr = paragraph._p.get_or_add_pPr()
        bdr = pr.find(qn("w:pBdr"))
        if bdr is None:
            bdr = OxmlElement("w:pBdr")
            insert_ordered(pr, bdr, PPR_ORDER)
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(size))
        el.set(qn("w:space"), str(space))
        el.set(qn("w:color"), color)
        existing = bdr.find(qn(f"w:{side}"))
        if existing is not None:
            bdr.remove(existing)
        insert_ordered(bdr, el, PBDR_ORDER)

    def add_field(paragraph, instruction: str, placeholder: str) -> None:
        begin = OxmlElement("w:fldChar")
        begin.set(qn("w:fldCharType"), "begin")
        instr = OxmlElement("w:instrText")
        instr.set(qn("xml:space"), "preserve")
        instr.text = instruction
        sep = OxmlElement("w:fldChar")
        sep.set(qn("w:fldCharType"), "separate")
        end = OxmlElement("w:fldChar")
        end.set(qn("w:fldCharType"), "end")
        run = paragraph.add_run()
        run._r.append(begin)
        run._r.append(instr)
        run._r.append(sep)
        paragraph.add_run(placeholder)
        paragraph.add_run()._r.append(end)

    org = ctx.get("org") or {}
    report = ctx.get("report") or {}
    variant = ctx.get("variant", "official")

    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21.0), Cm(29.7)
    section.left_margin = section.right_margin = Cm(1.8)
    section.top_margin, section.bottom_margin = Cm(1.5), Cm(1.8)

    normal = document.styles["Normal"]
    normal.font.name = BODY_FONT
    normal.font.size = Pt(10)
    normal.font.color.rgb = rgb(INK)
    normal.paragraph_format.space_after = Pt(3)

    def para(text: str = "", *, size: float = 10, bold: bool = False, italic: bool = False, color: str = INK, before: float = 0, after: float = 3, caps: bool = False, align=None):
        p = document.add_paragraph()
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.space_after = Pt(after)
        if align is not None:
            p.alignment = align
        if text:
            run = p.add_run(text)
            run.bold = bold
            run.italic = italic
            run.font.size = Pt(size)
            run.font.color.rgb = rgb(color)
            run.font.all_caps = caps
        return p

    def heading(text: str) -> None:
        p = para(text, size=9, bold=True, color=ACCENT, before=14, after=5, caps=True)
        p.paragraph_format.keep_with_next = True
        border(p, "bottom", size=6, color=RULE, space=2)

    def pairs(rows: list[tuple[str, Any]]) -> None:
        table = document.add_table(rows=0, cols=2)
        table.autofit = True
        for label, value in rows:
            cells = table.add_row().cells
            key = cells[0].paragraphs[0].add_run(str(label).upper())
            key.font.size = Pt(7.5)
            key.font.color.rgb = rgb(MUTED)
            cells[0].width = Cm(5.5)
            val = cells[1].paragraphs[0].add_run(_dash(value))
            val.font.size = Pt(9.5)

    def grid(headers: list[str], rows: list[list[Any]], *, notes: Optional[list[list[str]]] = None, size: float = 9) -> None:
        """`size` drops for wide tables: the ten-column payee sheet (W-REP-015) does not
        fit A4 portrait at 9pt without the bank name shoving the amount off the page."""
        table = document.add_table(rows=1, cols=len(headers))
        table.style = "Table Grid"
        for cell, text in zip(table.rows[0].cells, headers):
            run = cell.paragraphs[0].add_run(str(text).upper())
            run.bold = True
            run.font.size = Pt(7.5)
            run.font.color.rgb = rgb(INK)
            shade(cell._tc, SHADE_HEAD)
        for i, row in enumerate(rows):
            cells = table.add_row().cells
            for j, (cell, text) in enumerate(zip(cells, row)):
                run = cell.paragraphs[0].add_run(_dash(text))
                run.font.size = Pt(size)
                note = (notes[i][j] if notes and i < len(notes) and j < len(notes[i]) else "") if notes else ""
                if note:
                    extra = cell.paragraphs[0].add_run(f"  {note}")
                    extra.font.size = Pt(7)
                    extra.italic = True
                    extra.font.color.rgb = rgb("8A5A00")

    def empty(text: str = "Not written.") -> None:
        para(text, size=9, italic=True, color=FAINT)

    # -- letterhead: logo + organization, ruled ------------------------------ #
    head = document.add_paragraph()
    head.paragraph_format.space_after = Pt(8)
    logo = ctx.get("org_logo_bytes")
    if logo:
        try:
            head.add_run().add_picture(io.BytesIO(logo), height=Cm(1.6))
            head.add_run("   ")
        except Exception:  # noqa: BLE001 — an unreadable logo is a plain letterhead
            pass
    name_run = head.add_run(org.get("org_name", ""))
    name_run.bold = True
    name_run.font.size = Pt(15)
    name_run.font.color.rgb = rgb(INK)
    border(head, "bottom", size=18, color=INK, space=4)

    # Header (every page): organization · template · project.
    header_p = section.header.paragraphs[0]
    header_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    header_run = header_p.add_run(" · ".join(x for x in [org.get("org_name", ""), report.get("template_label", ""), report.get("project_name", "")] if x))
    header_run.font.size = Pt(7.5)
    header_run.font.color.rgb = rgb(FAINT)

    para(ctx.get("title", ""), size=15, bold=True, before=6, after=1)
    subtitle = " · ".join(x for x in [report.get("project_name", ""), f"{report.get('period_start', '')} to {report.get('period_end', '')}"] if x)
    if variant == "enhanced":
        subtitle += " · enhanced narrative"
    para(subtitle, size=10, bold=True, color=SUBTITLE, after=6)

    heading("Report information")
    meta_rows: list[tuple[str, Any]] = [
        ("Template", report.get("template_label")),
        ("Reporting period", f"{report.get('period_start', '')} — {report.get('period_end', '')}"),
        ("Prepared by", report.get("prepared_by")),
    ]
    if ctx.get("scope_label"):
        meta_rows.append(("Scope", ctx["scope_label"]))
    community = ctx.get("community") or {}
    if community:
        meta_rows.append(("Community", community.get("name")))
        meta_rows.append(("LGA / State", " / ".join(x for x in [community.get("lga_name", ""), community.get("state_name", "")] if x)))
    submitted_by = ctx.get("submitted_by") or {}
    if submitted_by:
        meta_rows.append(("Submitted from the field by", submitted_by.get("name") or submitted_by.get("email")))
    locations = ctx.get("locations") or []
    meta_rows.append(("Locations covered", ", ".join(str(x) for x in locations) if locations else None))
    pairs(meta_rows)

    prefill = [row for row in (ctx.get("prefill") or []) if row.get("kind") != "evidence"]
    if prefill:
        heading("Figures")
        grid(
            ["Element", "Value", "Deterministic"],
            [[row.get("label"), row.get("value"), row.get("deterministic_value")] for row in prefill],
            notes=[["", (f"edited — {row.get('justification') or ''} ({row.get('actor') or ''})".strip() if row.get("edited") else ""), ""] for row in prefill],
        )

    activities = ctx.get("activities") or []
    if activities:
        heading("Activities")
        grid(["Activity", "Location", "Status", "Responsible"], [[a.get("activity"), a.get("community_name"), a.get("status"), a.get("responsible")] for a in activities])

    for g in ctx.get("grids") or []:
        if not g.get("rows"):
            continue
        heading(g.get("label", ""))
        columns = g.get("columns") or []
        rows, notes = [], []
        for row in g["rows"]:
            cells = row.get("printable_cells") or []
            rows.append([c.get("value") for c in cells])
            notes.append([(f"edited from {_dash(c.get('deterministic_value'))}" + (f" — {c['justification']}" if c.get("justification") else "")) if c.get("edited") else "" for c in cells])
        grid([c.get("label", "") for c in columns], rows, notes=notes)

    # The author's own grids (W-REP-008): as reported, marked so.
    for g in ctx.get("field_grids") or []:
        if not g.get("rows"):
            continue
        heading(g.get("label", ""))
        columns = g.get("columns") or []
        grid([c.get("label", "") for c in columns], [[row.get(c["key"]) for c in columns] for row in g["rows"]])

    for s in ctx.get("sections") or []:
        heading(s.get("label", ""))
        paragraphs = paragraphs_of(s.get("text") or "")
        if not paragraphs:
            empty()
            continue
        for text in paragraphs:
            para(text, size=10, after=4)
        marks = []
        if s.get("enhanced"):
            marks.append("AI-enhanced narrative")
        elif s.get("field_authored"):
            marks.append("as reported from the field" + (", edited on review" if s.get("edited_after_submission") else ""))
        if s.get("ai_drafted") and not s.get("enhanced"):
            marks.append("AI-drafted, human-reviewed")
        if marks:
            note_text = "; ".join(marks)
            para(note_text[0].upper() + note_text[1:], size=7.5, italic=True, color=FAINT, after=2)

    # The activity's own pictures (phase 49): two to a row, each with its caption.
    photos = [p for p in (ctx.get("activity_photos") or []) if p.get("image_bytes")]
    if photos:
        heading("Activity pictures")
        table = document.add_table(rows=(len(photos) + 1) // 2, cols=2)
        for index, photo in enumerate(photos):
            cell = table.cell(index // 2, index % 2)
            shot = cell.paragraphs[0]
            shot.alignment = WD_ALIGN_PARAGRAPH.CENTER
            try:
                shot.add_run().add_picture(io.BytesIO(photo["image_bytes"]), width=Cm(7.5))
            except Exception:  # noqa: BLE001 — an unreadable picture costs its cell, not the export
                shot.add_run("Picture could not be read.")
            if photo.get("caption"):
                caption = cell.add_paragraph()
                caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
                run = caption.add_run(photo["caption"])
                run.italic = True
                run.font.size = Pt(8)
        para("", after=4)

    evidence = ctx.get("evidence") or []
    if evidence:
        heading("Means of verification")
        for item in evidence:
            line = f"{item.get('kind_label', '')}: {_dash(item.get('label'))}"
            if item.get("date"):
                line += f" — {item['date']}"
            para(line, size=9.5, after=2)
            # A cited attendance sheet prints as the sheet: the people who were
            # there, which is what "means of verification" means for an attendance
            # session. A line saying a sheet exists verifies nothing.
            roster = item.get("attendee_rows") or []
            if roster:
                grid(
                    ["#", "Full name", "Sex", "Designation", "Organization", "Phone", "Signature"],
                    [
                        [
                            i + 1,
                            row.get("full_name"),
                            row.get("sex_label"),
                            row.get("designation"),
                            row.get("organization"),
                            row.get("phone"),
                            "Yes" if row.get("signature_present") else "",
                        ]
                        for i, row in enumerate(roster)
                    ],
                )
                para(f"{len(roster)} attendee{'s' if len(roster) != 1 else ''} on this sheet.", size=7.5, italic=True, color=FAINT, before=2, after=6)
            # A cited payment sheet prints as the sheet too: who was paid, how much and
            # against whose signature (W-REP-015). Ten columns, unmasked by decision —
            # see W-REP-015.1 for what that suspends and what it keeps.
            payees = item.get("payee_rows") or []
            if payees:
                grid(
                    ["#", "Full name", "Sex", "Designation", "Phone", "Account name", "Account number", "Bank", "Amount", "Signature"],
                    [
                        [
                            i + 1,
                            row.get("full_name"),
                            row.get("sex_label"),
                            row.get("designation"),
                            row.get("phone"),
                            row.get("account_name"),
                            row.get("account_number"),
                            row.get("bank_name"),
                            row.get("amount_label"),
                            "Yes" if row.get("signature_present") else "",
                        ]
                        for i, row in enumerate(payees)
                    ],
                    size=7,
                )
                caption = f"{len(payees)} payee{'s' if len(payees) != 1 else ''} paid"
                if item.get("total_amount"):
                    caption += f" · {item.get('total_amount_label') or ''} total"
                excluded = item.get("excluded_count") or 0
                if excluded:
                    caption += f" · {excluded} row{'s' if excluded != 1 else ''} excluded and not paid"
                para(f"{caption}.", size=7.5, italic=True, color=FAINT, before=2, after=6)
            # …and the photographed pages it was read from, so a reader can check the
            # transcription against the handwriting. A register runs to continuation
            # sheets (phase 41), so every page prints, each captioned with its number.
            for page in item.get("sheet_images") or []:
                blob = page.get("image_bytes")
                if not blob:
                    continue
                try:
                    shot = document.add_paragraph()
                    shot.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    shot.paragraph_format.space_before = Pt(2)
                    shot.paragraph_format.space_after = Pt(1)
                    shot.add_run().add_picture(io.BytesIO(blob), width=Cm(15.0))
                except Exception:  # noqa: BLE001 — an unreadable page costs its page, not the export
                    continue
                para(f"Page {page.get('page_number') or '—'} of the signed sheet.", size=7.5, italic=True, color=FAINT, after=6)

    heading("Approval")
    approvals = ctx.get("approvals") or []
    if approvals:
        grid(
            ["Gate", "Name", "Role", "When", "Facts version"],
            [[a.get("gate"), a.get("signatory_name") or a.get("user_name"), a.get("signatory_role"), str(a.get("at", ""))[:19], f"v{a.get('facts_version', '')}"] for a in approvals],
        )
    else:
        empty("No sign-off recorded.")

    lines = list(ctx.get("provenance_lines") or [])
    lines.append(
        f"Figures in this report were assembled from approved records only, facts version v{ctx.get('facts_version', '')}. "
        "Edited figures are shown with their deterministic value and the justification recorded at edit time."
    )
    note = para(" ".join(lines), size=7.5, color=FAINT, before=16)
    border(note, "top", size=6, color=RULE, space=6)

    # Footer (every page): template · community/project · period · page X of Y.
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    label = footer.add_run(f"{ctx.get('footer_label', '')}    Page ")
    add_field(footer, "PAGE", "1")
    footer.add_run(" of ")
    add_field(footer, "NUMPAGES", "1")
    for run in footer.runs:
        run.font.size = Pt(7.5)
        run.font.color.rgb = rgb(FAINT)
    label.font.size = Pt(7.5)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


__all__ = ["build_report_docx", "paragraphs_of"]
