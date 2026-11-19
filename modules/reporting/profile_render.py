"""
The community profile as a Word document (W-MOB04-050).

python-docx is imported lazily and the small style helpers live here rather than
in a shared util — the same convention `dip_render` set for the first styled
workbook. This is the first .docx the application renders; if a second one
arrives, these helpers are what it should share.

The content is assembled from the identical context dict the PDF template reads
(`ExportService.render_community_profile`), so the two formats cannot drift: any
field added to one is visible to the other, and the normalization of MOB-04's
looser blob fields happens once, in the service.

Word rejects a document whose property elements are out of schema order, so
anything python-docx has no accessor for — `w:shd`, `w:pBdr`, the footer's PAGE
field — is placed by hand, exactly as `scripts/build_docx.py` does for the docs.
"""

from __future__ import annotations

from typing import Any

# The palette of `templates/reporting/community_profile.html`, as hex strings —
# Word has no CSS variables, and the two renderings are the same document.
INK = "21295C"
ACCENT = "065A82"
SUBTITLE = "1C7293"
MUTED = "5A6575"
FAINT = "7A7A7A"
SHADE_HEAD = "F2F3F8"
RULE = "D9DCEB"

BODY_FONT = "Calibri"

# Schema order for the property elements we place by hand.
PPR_ORDER = [
    "w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr", "w:widowControl", "w:numPr",
    "w:suppressLineNumbers", "w:pBdr", "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
    "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd",
    "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
    "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr",
    "w:sectPr", "w:pPrChange",
]
PBDR_ORDER = ["w:top", "w:left", "w:bottom", "w:right", "w:between", "w:bar"]
TCPR_ORDER = [
    "w:cnfStyle", "w:tcW", "w:gridSpan", "w:hMerge", "w:vMerge", "w:tcBorders", "w:shd", "w:noWrap", "w:tcMar",
    "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark", "w:headers", "w:tcPrChange",
]


def _dash(value: Any) -> str:
    """Every empty cell reads the same way, so a blank is visibly *asked and unanswered*."""
    if value is None or value == "" or value == []:
        return "—"
    return str(value)


def build_community_profile_docx(ctx: dict) -> bytes:
    """Render the community profile context to .docx bytes."""
    import io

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
        """A Word field (PAGE, NUMPAGES) with a placeholder Word replaces on open."""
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

    community = ctx.get("community") or {}
    profile = ctx.get("profile") or {}
    summary = ctx.get("summary")

    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21.0), Cm(29.7)
    section.left_margin = section.right_margin = Cm(1.5)
    section.top_margin = section.bottom_margin = Cm(1.5)

    normal = document.styles["Normal"]
    normal.font.name = BODY_FONT
    normal.font.size = Pt(9.5)
    normal.font.color.rgb = rgb(INK)
    normal.paragraph_format.space_after = Pt(2)

    def para(text: str = "", *, size: float = 9.5, bold: bool = False, color: str = INK, before: float = 0, after: float = 2, caps: bool = False):
        p = document.add_paragraph()
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.space_after = Pt(after)
        if text:
            run = p.add_run(text)
            run.bold = bold
            run.font.size = Pt(size)
            run.font.color.rgb = rgb(color)
            run.font.all_caps = caps
        return p

    def heading(text: str) -> None:
        p = para(text, size=8.5, bold=True, color=ACCENT, before=14, after=5, caps=True)
        p.paragraph_format.keep_with_next = True
        border(p, "bottom", size=6, color=RULE, space=2)

    def pairs(rows: list[tuple[str, Any]]) -> None:
        """Label/value rows, unruled — the document's equivalent of the hub's detail grid."""
        table = document.add_table(rows=0, cols=2)
        table.autofit = True
        for label, value in rows:
            cells = table.add_row().cells
            key = cells[0].paragraphs[0].add_run(label.upper())
            key.font.size = Pt(7.5)
            key.font.color.rgb = rgb(MUTED)
            cells[0].width = Cm(6.0)
            val = cells[1].paragraphs[0].add_run(_dash(value))
            val.font.size = Pt(9.5)

    def grid(headers: list[str], rows: list[list[str]]) -> None:
        table = document.add_table(rows=1, cols=len(headers))
        table.style = "Table Grid"
        for cell, text in zip(table.rows[0].cells, headers):
            run = cell.paragraphs[0].add_run(text.upper())
            run.bold = True
            run.font.size = Pt(7.5)
            run.font.color.rgb = rgb(INK)
            shade(cell._tc, SHADE_HEAD)
        for row in rows:
            cells = table.add_row().cells
            for cell, text in zip(cells, row):
                run = cell.paragraphs[0].add_run(_dash(text))
                run.font.size = Pt(9)

    def empty(text: str = "None recorded.") -> None:
        para(text, size=9, color=FAINT)

    # -- letterhead ---------------------------------------------------------- #
    # The organization logo is deliberately absent: the PDF path lets WeasyPrint
    # fetch `org.logo_url` itself, while embedding an image here would mean
    # pulling bytes over the network mid-request. The name carries the letterhead.
    head = para(ctx.get("org", {}).get("org_name", ""), size=15, bold=True, after=8)
    border(head, "bottom", size=18, color=INK, space=4)

    para(community.get("settlement_name", ""), size=15, bold=True, before=6, after=1)
    subtitle = "Community profile"
    if ctx.get("project_name"):
        subtitle += f" · {ctx['project_name']}"
    para(subtitle, size=10, bold=True, color=SUBTITLE, after=6)

    heading("Location")
    gps = "—"
    if community.get("geo_latitude") is not None:
        gps = f"{community['geo_latitude']:.4f}, {community.get('geo_longitude') or 0:.4f}"
        if community.get("geo_accuracy_m"):
            gps += f" (±{round(float(community['geo_accuracy_m']))} m)"
    pairs(
        [
            ("State", community.get("state_name")),
            ("LGA", community.get("lga_name")),
            ("Ward", community.get("ward_name")),
            ("Settlement", community.get("settlement_name")),
            ("GPS", gps),
        ]
    )

    heading("Profile")
    pairs(
        [
            ("Estimated population", f"{community['estimated_population']:,}" if community.get("estimated_population") is not None else None),
            ("Accessibility", community.get("accessibility_status")),
            ("Security situation", community.get("security_situation")),
            ("Volunteers", community.get("volunteer_count")),
        ]
    )

    heading("Accessibility & transport")
    transport = ctx.get("transport_means") or []
    pairs([("Road accessibility", profile.get("road_accessibility")), ("Means of transport", ", ".join(str(t) for t in transport) if transport else None)])

    heading("Key structures & institutions")
    structures = ctx.get("structures") or []
    if structures:
        grid(
            ["Structure", "Description", "Functional", "Location"],
            [[s["structure_type"], s["description"], s["functional"], s["location"]] for s in structures],
        )
    else:
        empty()

    heading("Catchment area")
    para(_dash(profile.get("nearby_communities")), size=9.5)

    heading("Priority needs")
    needs = ctx.get("priority_needs") or []
    if needs:
        pairs([(row["label"], row["value"]) for row in needs])
    else:
        empty()

    heading("Gatekeepers & influencers")
    influencers = ctx.get("influencers") or []
    if influencers:
        grid(
            ["Name", "Title / role", "Influence", "Contact"],
            [[i.get("name"), i.get("title_role"), i.get("influence_level"), i.get("contact")] for i in influencers],
        )
    else:
        empty()

    heading("CBOs / FBOs")
    organizations = ctx.get("organizations") or []
    if organizations:
        grid(
            ["Organization", "Type", "Status"],
            [[o.get("org_name"), o.get("org_type"), "Active" if o.get("active") else "Inactive"] for o in organizations],
        )
    else:
        empty()

    if summary:
        heading("At a glance")
        resources = summary.get("resources", {})
        pairs(
            [
                ("Stakeholders", summary.get("stakeholders", {}).get("total", 0)),
                ("Resources", f"{resources.get('total', 0)} ({resources.get('functional', 0)} functional)"),
                ("Needs assessed", "Yes" if summary.get("needs", {}).get("assessed") else "No"),
                ("Needs prioritized", "Yes" if summary.get("needs", {}).get("prioritized") else "No"),
                ("Problem trees", summary.get("problems", {}).get("trees", 0)),
                ("Problem analyses", summary.get("problems", {}).get("analyses", 0)),
                ("Plans finalized", f"{summary.get('plans', {}).get('final', 0)} of {summary.get('plans', {}).get('total', 0)}"),
            ]
        )

    generated = ctx.get("generated_at")
    stamp = f"{generated.day} {generated.strftime('%B %Y, %H:%M')}" if hasattr(generated, "strftime") else ""
    note = para(
        f"Generated {stamp}. Figures are drawn from approved records only; anything still in review is excluded.",
        size=7.5,
        color=FAINT,
        before=16,
    )
    border(note, "top", size=6, color=RULE, space=6)

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    label = footer.add_run(f"{community.get('settlement_name', '')} — community profile    Page ")
    label.font.size = Pt(7.5)
    label.font.color.rgb = rgb(FAINT)
    add_field(footer, "PAGE", "1")
    of_run = footer.add_run(" of ")
    of_run.font.size = Pt(7.5)
    add_field(footer, "NUMPAGES", "1")
    for run in footer.runs:
        run.font.size = Pt(7.5)
        run.font.color.rgb = rgb(FAINT)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


__all__ = ["build_community_profile_docx"]
