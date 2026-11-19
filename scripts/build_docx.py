#!/usr/bin/env python3
"""
docs/*.md  ->  docs/*.docx

A Word export for the two documents that leave the repository: the deployment
runbook and the user guide. The markdown stays canonical — this renders from it,
so a .docx can never say something the markdown does not.

    python scripts/build_docx.py                    # deployment + user guide
    python scripts/build_docx.py docs/foo.md        # any single file
    python scripts/build_docx.py --out /tmp/x.docx docs/foo.md

The same bounded set of constructs the HTML builder covers (h1-h6, hr, pipe
tables, ordered/unordered lists with one level of nesting, blockquotes, inline
bold/italic/code/links) plus fenced code blocks, which the runbook is full of.
Anything outside that set is reported on stderr rather than silently dropped.

Requires python-docx (dev dependency; not imported by the app).
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCES = [ROOT / "docs" / "deployment.md", ROOT / "docs" / "user-guide.md"]

# The app's palette, same hues the HTML build uses, as Word has no CSS vars.
INK = RGBColor(0x10, 0x18, 0x22)
INK_SOFT = RGBColor(0x3D, 0x48, 0x55)
INK_MUTE = RGBColor(0x5A, 0x65, 0x75)
ACCENT = RGBColor(0x2C, 0x6B, 0xD1)
APPROVED = RGBColor(0x2C, 0x7A, 0x57)
CAUTION = RGBColor(0x8F, 0x5E, 0x0D)
CODE_INK = RGBColor(0x1B, 0x2A, 0x3D)

SERIF = "Georgia"
SANS = "Calibri"
MONO = "Consolas"

SHADE_CODE = "F1F4F8"
SHADE_HEAD = "EEF2F7"
SHADE_NOTE = "F6F8FB"
SHADE_GATE = "E8F4EE"
SHADE_CAUTION = "FBF1DE"
RULE = "D8E0EA"


# --------------------------------------------------------------------------- #
# Inline
# --------------------------------------------------------------------------- #
@dataclass
class Frag:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    href: str | None = None


TOKEN = re.compile(
    r"`([^`]+)`"  # code span
    r"|\*\*(.+?)\*\*"  # bold
    r"|(?<!\*)\*(?!\s)([^*]+?)\*(?!\*)"  # emphasis
    r"|\[([^\]]+)\]\(([^)]+)\)",  # link
    re.S,
)


def inline(text: str, **inherit) -> list[Frag]:
    """Flatten inline markup to a run list. Bold and emphasis nest; a code span
    never does — its contents are literal, which is why it is matched first."""
    frags: list[Frag] = []
    pos = 0
    for m in TOKEN.finditer(text):
        if m.start() > pos:
            frags.append(Frag(text[pos : m.start()], **inherit))
        code, bold, em, label, href = m.groups()
        if code is not None:
            frags.append(Frag(code, code=True, **inherit))
        elif bold is not None:
            frags.extend(inline(bold, **{**inherit, "bold": True}))
        elif em is not None:
            frags.extend(inline(em, **{**inherit, "italic": True}))
        else:
            frags.extend(inline(label, **{**inherit, "href": href}))
        pos = m.end()
    if pos < len(text):
        frags.append(Frag(text[pos:], **inherit))
    return frags


def slug(title: str) -> str:
    """GitHub's anchor rules, so the markdown's own in-document links resolve."""
    s = re.sub(r"[^\w\s-]", "", title.strip().lower())
    return s.replace(" ", "-")


def bookmark_name(anchor: str) -> str:
    """Word bookmarks: letters, digits and underscore only, 40 chars max."""
    return ("_" + re.sub(r"[^\w]", "_", anchor))[:40]


# --------------------------------------------------------------------------- #
# Low-level docx helpers
# --------------------------------------------------------------------------- #
# Word rejects a document whose property elements are out of schema order, so
# anything python-docx has no accessor for (w:pBdr, w:shd) is placed by hand.
PPR_ORDER = [
    "w:pStyle",
    "w:keepNext",
    "w:keepLines",
    "w:pageBreakBefore",
    "w:framePr",
    "w:widowControl",
    "w:numPr",
    "w:suppressLineNumbers",
    "w:pBdr",
    "w:shd",
    "w:tabs",
    "w:suppressAutoHyphens",
    "w:kinsoku",
    "w:wordWrap",
    "w:overflowPunct",
    "w:topLinePunct",
    "w:autoSpaceDE",
    "w:autoSpaceDN",
    "w:bidi",
    "w:adjustRightInd",
    "w:snapToGrid",
    "w:spacing",
    "w:ind",
    "w:contextualSpacing",
    "w:mirrorIndents",
    "w:suppressOverlap",
    "w:jc",
    "w:textDirection",
    "w:textAlignment",
    "w:textboxTightWrap",
    "w:outlineLvl",
    "w:divId",
    "w:cnfStyle",
    "w:rPr",
    "w:sectPr",
    "w:pPrChange",
]
PBDR_ORDER = ["w:top", "w:left", "w:bottom", "w:right", "w:between", "w:bar"]
TCPR_ORDER = [
    "w:cnfStyle",
    "w:tcW",
    "w:gridSpan",
    "w:hMerge",
    "w:vMerge",
    "w:tcBorders",
    "w:shd",
    "w:noWrap",
    "w:tcMar",
    "w:textDirection",
    "w:tcFitText",
    "w:vAlign",
    "w:hideMark",
    "w:headers",
    "w:tcPrChange",
]
TRPR_ORDER = [
    "w:cnfStyle",
    "w:divId",
    "w:gridBefore",
    "w:gridAfter",
    "w:wBefore",
    "w:wAfter",
    "w:cantSplit",
    "w:trHeight",
    "w:tblHeader",
    "w:tblCellSpacing",
    "w:jc",
    "w:hidden",
    "w:ins",
    "w:del",
    "w:trPrChange",
]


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


def keep_lines(paragraph) -> None:
    """Hold a code block on one page where it fits."""
    paragraph._p.get_or_add_pPr().get_or_add_keepLines()


def add_bookmark(paragraph, name: str, bid: int) -> None:
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(bid))
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(bid))
    body = paragraph._p
    pPr = body.find(qn("w:pPr"))
    body.insert(list(body).index(pPr) + 1 if pPr is not None else 0, start)
    body.append(end)


def add_hyperlink(paragraph, frags: list[Frag], href: str, styler) -> None:
    link = OxmlElement("w:hyperlink")
    if href.startswith("#"):
        link.set(qn("w:anchor"), bookmark_name(slug(href[1:])))
    else:
        rid = paragraph.part.relate_to(
            href,
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
            is_external=True,
        )
        link.set(qn("r:id"), rid)
    paragraph._p.append(link)
    for frag in frags:
        run = paragraph.add_run()
        link.append(run._r)  # move the run inside the hyperlink
        styler(run, frag)
        run.font.color.rgb = ACCENT
        run.font.underline = True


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


# --------------------------------------------------------------------------- #
# Blocks — the same grammar the HTML builder parses
# --------------------------------------------------------------------------- #
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
HR = re.compile(r"^---+$")
TABLE_ROW = re.compile(r"^\|(.*)\|\s*$")
TABLE_RULE = re.compile(r"^\|[\s:|-]+\|\s*$")
QUOTE = re.compile(r"^>\s?(.*)$")
OL_ITEM = re.compile(r"^(\d+)\.\s+(.*)$")
UL_ITEM = re.compile(r"^(\s*)-\s+(.*)$")
FENCE = re.compile(r"^```\s*([\w+-]*)\s*$")


def callout_kind(body: str) -> str:
    low = body.lower()
    if "known issue" in low:
        return "caution"
    if "approved" in low and "records" in low and "only" in low:
        return "gate"
    return "note"


def cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


class DocxWriter:
    def __init__(self, lines: list[str], title: str, source: Path):
        self.lines = lines
        self.i = 0
        self.title = title
        self.source = source
        self.doc = Document()
        self.bid = 1
        self.warnings: list[str] = []
        self._styles()

    # -- setup ------------------------------------------------------------ #
    def _styles(self) -> None:
        section = self.doc.sections[0]
        section.page_width, section.page_height = Cm(21.0), Cm(29.7)  # A4
        section.top_margin = section.bottom_margin = Cm(2.2)
        section.left_margin = section.right_margin = Cm(2.2)

        normal = self.doc.styles["Normal"]
        normal.font.name = SANS
        normal.font.size = Pt(10.5)
        normal.font.color.rgb = INK
        normal.paragraph_format.space_after = Pt(8)
        normal.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        normal.paragraph_format.line_spacing = 1.22
        # Word's East-Asian font default otherwise overrides the Latin one.
        normal.element.rPr.rFonts.set(qn("w:eastAsia"), SANS)

        for name, size, colour, space_before in (
            ("Heading 1", 21, INK, 0),
            ("Heading 2", 16, INK, 20),
            ("Heading 3", 12.5, INK, 14),
            ("Heading 4", 11, INK_SOFT, 12),
            ("Heading 5", 10.5, INK_SOFT, 10),
            ("Heading 6", 10.5, INK_MUTE, 10),
        ):
            st = self.doc.styles[name]
            st.font.name = SERIF
            st.font.size = Pt(size)
            st.font.color.rgb = colour
            st.font.bold = name in ("Heading 5", "Heading 6")
            st.font.italic = False
            st.paragraph_format.space_before = Pt(space_before)
            st.paragraph_format.space_after = Pt(6)
            st.paragraph_format.keep_with_next = True

        title_st = self.doc.styles["Title"]
        title_st.font.name = SERIF
        title_st.font.size = Pt(26)
        title_st.font.bold = False
        title_st.font.color.rgb = INK
        title_st.paragraph_format.space_after = Pt(4)

        footer = self.doc.sections[0].footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        footer.text = ""
        run = footer.add_run(f"{self.title}  ·  ")
        for r in (run,):
            r.font.size = Pt(8)
            r.font.color.rgb = INK_MUTE
            r.font.name = SANS
        add_field(footer, " PAGE ", "1")
        for r in footer.runs:
            r.font.size = Pt(8)
            r.font.color.rgb = INK_MUTE
            r.font.name = SANS

    def style_run(self, run, frag: Frag) -> None:
        run.text = frag.text
        run.bold = frag.bold or None
        run.italic = frag.italic or None
        if frag.code:
            run.font.name = MONO
            run.font.size = Pt(9.5)
            run.font.color.rgb = CODE_INK

    def runs(self, paragraph, frags: list[Frag]) -> None:
        """Emit fragments, grouping consecutive ones that share a hyperlink."""
        buf: list[Frag] = []
        href: str | None = None
        for frag in frags:
            if frag.href != href:
                if buf:
                    self._flush(paragraph, buf, href)
                buf, href = [], frag.href
            buf.append(frag)
        if buf:
            self._flush(paragraph, buf, href)

    def _flush(self, paragraph, buf: list[Frag], href: str | None) -> None:
        if href:
            add_hyperlink(paragraph, buf, href, self.style_run)
        else:
            for frag in buf:
                self.style_run(paragraph.add_run(), frag)

    def para(self, text: str, style: str | None = None):
        p = self.doc.add_paragraph(style=style)
        self.runs(p, inline(text))
        return p

    # -- helpers ---------------------------------------------------------- #
    def peek(self, offset: int = 0) -> str | None:
        j = self.i + offset
        return self.lines[j] if j < len(self.lines) else None

    def blank(self, line: str | None) -> bool:
        return line is None or not line.strip()

    def para_text(self) -> str:
        parts = [self.lines[self.i].strip()]
        self.i += 1
        while True:
            nxt = self.peek()
            if self.blank(nxt):
                break
            if any(p.match(nxt) for p in (HEADING, HR, TABLE_ROW, QUOTE, OL_ITEM, UL_ITEM, FENCE)):
                break
            parts.append(nxt.strip())
            self.i += 1
        return " ".join(parts)

    # -- block handlers --------------------------------------------------- #
    def heading(self) -> None:
        hashes, text = HEADING.match(self.lines[self.i]).groups()
        depth = len(hashes)
        self.i += 1
        p = self.doc.add_paragraph(style=f"Heading {depth}")
        self.runs(p, inline(text))
        add_bookmark(p, bookmark_name(slug(text)), self.bid)
        self.bid += 1
        if depth == 2:
            border(p, "top", size=8)
            p.paragraph_format.space_before = Pt(22)
        if depth <= 2:
            self.doc.paragraphs[-1].paragraph_format.page_break_before = False

    def hr(self) -> None:
        # A rule immediately before a heading is redundant: the h2 draws its own.
        j = self.i + 1
        while j < len(self.lines) and not self.lines[j].strip():
            j += 1
        self.i += 1
        if j < len(self.lines) and HEADING.match(self.lines[j]):
            return
        p = self.doc.add_paragraph()
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(10)
        border(p, "bottom", size=6)

    def code_block(self) -> None:
        lang = FENCE.match(self.lines[self.i]).group(1)
        self.i += 1
        body: list[str] = []
        while (line := self.peek()) is not None and not FENCE.match(line):
            body.append(line.rstrip())
            self.i += 1
        if self.peek() is None:
            self.warnings.append(f"unterminated code fence (```{lang}) at end of file")
        else:
            self.i += 1
        while body and not body[-1].strip():
            body.pop()
        p = self.doc.add_paragraph()
        pf = p.paragraph_format
        pf.left_indent = Cm(0.35)
        pf.right_indent = Cm(0.1)
        pf.space_before = Pt(6)
        pf.space_after = Pt(10)
        pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
        pf.line_spacing = 1.08
        shade(p._p, SHADE_CODE)
        for side in ("top", "bottom", "left", "right"):
            border(p, side, size=4, color="E1E8F0")
        keep_lines(p)
        for n, line in enumerate(body):
            run = p.add_run(("\n" if n else "") + line)
            run.font.name = MONO
            run.font.size = Pt(9)
            run.font.color.rgb = CODE_INK

    def table(self) -> None:
        header = cells(self.lines[self.i])
        self.i += 2  # header row + alignment rule
        body: list[list[str]] = []
        while (line := self.peek()) is not None and TABLE_ROW.match(line):
            body.append(cells(line))
            self.i += 1
        width = max([len(header)] + [len(r) for r in body])
        table = self.doc.add_table(rows=0, cols=width)
        table.style = self.doc.styles["Table Grid"]
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = True

        for row_cells, is_head in [(header, True)] + [(r, False) for r in body]:
            row = table.add_row()
            for n in range(width):
                cell = row.cells[n]
                cell.paragraphs[0].text = ""
                p = cell.paragraphs[0]
                p.paragraph_format.space_before = Pt(3)
                p.paragraph_format.space_after = Pt(3)
                p.paragraph_format.line_spacing = 1.1
                self.runs(p, inline(row_cells[n] if n < len(row_cells) else ""))
                if is_head:
                    shade(cell._tc, SHADE_HEAD)
                    for run in p.runs:
                        run.bold = True
                for run in p.runs:
                    if run.font.size is None:
                        run.font.size = Pt(9.5)
                    elif run.font.name == MONO:
                        run.font.size = Pt(8.5)
            if is_head:
                # repeat the header row when a table breaks across pages
                insert_ordered(row._tr.get_or_add_trPr(), OxmlElement("w:tblHeader"), TRPR_ORDER)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(2)

    def blockquote(self) -> None:
        parts: list[str] = []
        while (line := self.peek()) is not None and QUOTE.match(line):
            parts.append(QUOTE.match(line).group(1).strip())
            self.i += 1
        chunks, current = [], []
        for part in parts:
            if part:
                current.append(part)
            elif current:
                chunks.append(" ".join(current))
                current = []
        if current:
            chunks.append(" ".join(current))

        kind = callout_kind(" ".join(chunks))
        fill = {"gate": SHADE_GATE, "caution": SHADE_CAUTION, "note": SHADE_NOTE}[kind]
        edge = {"gate": "2C7A57", "caution": "8F5E0D", "note": "2C6BD1"}[kind]
        ink = {"gate": APPROVED, "caution": CAUTION, "note": INK_SOFT}[kind]
        for n, chunk in enumerate(chunks):
            p = self.doc.add_paragraph()
            pf = p.paragraph_format
            pf.left_indent = Cm(0.45)
            pf.right_indent = Cm(0.1)
            pf.space_before = Pt(8 if n == 0 else 2)
            pf.space_after = Pt(8 if n == len(chunks) - 1 else 2)
            shade(p._p, fill)
            border(p, "left", size=18, color=edge, space=6)
            self.runs(p, inline(chunk))
            for run in p.runs:
                if run.font.color.rgb is None or run.font.name != MONO:
                    run.font.color.rgb = ink
                if run.font.size is None:
                    run.font.size = Pt(10)

    def list_item(self, text: str, ordered: bool, level: int, number: int) -> None:
        style = "List Number" if ordered else "List Bullet"
        if level:
            style += " 2"
        p = self.doc.add_paragraph(style=style)
        pf = p.paragraph_format
        pf.left_indent = Cm(0.75 + 0.65 * level)
        pf.first_line_indent = Cm(-0.55)
        pf.space_after = Pt(4)
        # Word's own numbering would restart per document; the markdown's numbers
        # are meaningful (ordered runbook steps), so they are written literally.
        marker = p.add_run(f"{number}." if ordered else "•")
        marker.bold = ordered or None
        marker.font.color.rgb = ACCENT if ordered else INK_MUTE
        p.add_run("\t")
        self.runs(p, inline(text))
        self._numbering_off(p)
        return p

    def _numbering_off(self, paragraph) -> None:
        """The List styles give the indent and spacing; their automatic marker
        would double up with the literal one, so it is switched off."""
        numpr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        ilvl = OxmlElement("w:ilvl")
        ilvl.set(qn("w:val"), "0")
        num_id = OxmlElement("w:numId")
        num_id.set(qn("w:val"), "0")
        numpr.append(ilvl)
        numpr.append(num_id)

    def sub_paragraph(self, text: str, level: int) -> None:
        p = self.doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.75 + 0.65 * level)
        p.paragraph_format.space_after = Pt(4)
        self.runs(p, inline(text))

    def list_block(self, ordered: bool) -> None:
        pattern = OL_ITEM if ordered else UL_ITEM
        while True:
            line = self.peek()
            if line is None or not pattern.match(line):
                break
            m = pattern.match(line)
            if not ordered and m.group(1):
                break  # an indented bullet belongs to the item above
            self.i += 1
            number = int(m.group(1)) if ordered else 0
            raw = m.group(2)
            trailing: list[tuple[str, str]] = []  # ("sub"|"nested", text)
            broke = False
            while True:
                nxt = self.peek()
                if nxt is None:
                    break
                if not nxt.strip():
                    after = self.peek(1)
                    if after is not None and re.match(r"^\s{2,}\S", after) and not pattern.match(after):
                        self.i += 1
                        broke = True
                        continue
                    break
                if pattern.match(nxt) and not (not ordered and UL_ITEM.match(nxt).group(1)):
                    break
                if any(p.match(nxt) for p in (HEADING, HR, QUOTE, TABLE_ROW, FENCE)):
                    break
                nested = UL_ITEM.match(nxt)
                if nested and nested.group(1):
                    while (l2 := self.peek()) is not None and UL_ITEM.match(l2) and UL_ITEM.match(l2).group(1):
                        sub_text = UL_ITEM.match(l2).group(2)
                        self.i += 1
                        while (l3 := self.peek()) is not None and l3.strip() and not UL_ITEM.match(l3) and re.match(r"^\s{4,}\S", l3):
                            sub_text += " " + l3.strip()
                            self.i += 1
                        trailing.append(("nested", sub_text))
                    continue
                if re.match(r"^\s{2,}\S", nxt) and broke:
                    para = [nxt.strip()]
                    self.i += 1
                    while (l2 := self.peek()) is not None and l2.strip() and re.match(r"^\s{2,}\S", l2) and not UL_ITEM.match(l2) and not pattern.match(l2):
                        para.append(l2.strip())
                        self.i += 1
                    trailing.append(("sub", " ".join(para)))
                    continue
                raw += " " + nxt.strip()
                self.i += 1

            self.list_item(raw, ordered, 0, number)
            for kind, text in trailing:
                if kind == "nested":
                    self.list_item(text, False, 1, 0)
                else:
                    self.sub_paragraph(text, 1)

    # -- driver ----------------------------------------------------------- #
    def run(self) -> Document:
        # The document's own h1 becomes the Word title block.
        if self.lines and HEADING.match(self.lines[0]) and len(HEADING.match(self.lines[0]).group(1)) == 1:
            heading = HEADING.match(self.lines[0]).group(2)
            self.i = 1
            p = self.doc.add_paragraph(style="Title")
            self.runs(p, inline(heading))
            add_bookmark(p, bookmark_name(slug(heading)), self.bid)
            self.bid += 1
            sub = self.doc.add_paragraph()
            sub.paragraph_format.space_after = Pt(14)
            run = sub.add_run(f"SMART CoMM-R  ·  generated from {self.source.name}")
            run.font.size = Pt(8.5)
            run.font.name = MONO
            run.font.color.rgb = INK_MUTE
            border(sub, "bottom", size=8)

        while self.i < len(self.lines):
            line = self.lines[self.i]
            if not line.strip():
                self.i += 1
            elif FENCE.match(line):
                self.code_block()
            elif HEADING.match(line):
                self.heading()
            elif HR.match(line):
                self.hr()
            elif TABLE_ROW.match(line) and TABLE_RULE.match(self.peek(1) or ""):
                self.table()
            elif QUOTE.match(line):
                self.blockquote()
            elif OL_ITEM.match(line):
                self.list_block(ordered=True)
            elif UL_ITEM.match(line):
                self.list_block(ordered=False)
            elif TABLE_ROW.match(line):
                self.warnings.append(f"line {self.i + 1}: table row without an alignment rule — kept as text")
                self.para(self.para_text())
            else:
                self.para(self.para_text())
        return self.doc


def convert(source: Path, out: Path) -> list[str]:
    lines = source.read_text(encoding="utf-8").splitlines()
    first = HEADING.match(lines[0]) if lines else None
    title = first.group(2) if first else source.stem
    title = re.sub(r"[*`]", "", title)
    writer = DocxWriter(lines, title, source)
    doc = writer.run()
    doc.core_properties.title = title
    doc.core_properties.subject = "SMART CoMM-R"
    doc.core_properties.comments = f"Generated from {source.name}; the markdown is canonical."
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return writer.warnings


def main() -> int:
    ap = argparse.ArgumentParser(description="Render project markdown to .docx")
    ap.add_argument("sources", nargs="*", type=Path, help="markdown files (default: deployment + user guide)")
    ap.add_argument("--out", type=Path, help="output path (only with a single source)")
    args = ap.parse_args()

    sources = args.sources or DEFAULT_SOURCES
    if args.out and len(sources) != 1:
        ap.error("--out takes exactly one source")

    status = 0
    for source in sources:
        if not source.exists():
            print(f"missing: {source}", file=sys.stderr)
            status = 1
            continue
        out = args.out or source.with_suffix(".docx")
        warnings = convert(source, out)
        size = out.stat().st_size / 1024
        print(f"{source.relative_to(ROOT) if ROOT in source.parents else source} -> {out}  ({size:.0f} KB)")
        for warning in warnings:
            print(f"  ! {warning}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
