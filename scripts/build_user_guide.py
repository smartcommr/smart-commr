#!/usr/bin/env python3
"""
docs/user-guide.md  ->  docs/user-guide.html

The markdown is canonical; this renders it so the HTML can never drift from it.
No third-party markdown dependency — the guide uses a bounded set of constructs
(h1-h3, hr, tables, ordered/unordered lists, blockquotes, and inline
bold/italic/code/links), so the converter covers exactly those and shouts if it
meets something it does not understand.

    python scripts/build_user_guide.py          # writes docs/user-guide.html
    python scripts/build_user_guide.py --check  # non-zero exit if HTML is stale

Palette and type are derived from the product itself: the app's navy shell and
interactive blue, plus the two semantic hues its review-gate badges already use
(green "Approved only", amber "Includes unreviewed").
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "user-guide.md"
OUT = ROOT / "docs" / "user-guide.html"


# --------------------------------------------------------------------------- #
# Inline
# --------------------------------------------------------------------------- #
def inline(text: str) -> str:
    """Escape, then apply inline markup. Code spans are masked first so their
    contents are never re-interpreted as bold/italic/link syntax."""
    spans: list[str] = []

    def stash(m: re.Match) -> str:
        spans.append(m.group(1))
        return f"\x00{len(spans) - 1}\x00"

    text = re.sub(r"`([^`]+)`", stash, text)
    text = html.escape(text, quote=False)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', text)
    # Non-greedy so bold may contain emphasis: **a *b* c**.
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text, flags=re.S)
    text = re.sub(r"(?<!\*)\*(?!\s)([^*]+?)\*(?!\*)", r"<em>\1</em>", text)
    return re.sub(
        r"\x00(\d+)\x00",
        lambda m: f"<code>{html.escape(spans[int(m.group(1))], quote=False)}</code>",
        text,
    )


def slug(title: str) -> str:
    """GitHub's anchor rules, so in-document links match the markdown's own."""
    s = re.sub(r"[^\w\s-]", "", title.strip().lower())
    return s.replace(" ", "-")


# --------------------------------------------------------------------------- #
# Blocks
# --------------------------------------------------------------------------- #
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
HR = re.compile(r"^---+$")
TABLE_ROW = re.compile(r"^\|(.*)\|\s*$")
TABLE_RULE = re.compile(r"^\|[\s:|-]+\|\s*$")
QUOTE = re.compile(r"^>\s?(.*)$")
OL_ITEM = re.compile(r"^(\d+)\.\s+(.*)$")
UL_ITEM = re.compile(r"^(\s*)-\s+(.*)$")


def callout_kind(body: str) -> str:
    """Blockquotes carry meaning in this guide; class them by what they say.

    The review gate is the document's thesis and gets the app's "approved" green;
    anything flagging a defect gets the "unreviewed" amber; the rest are notes.
    """
    low = body.lower()
    if "known issue" in low:
        return "caution"
    if "approved" in low and "records" in low and "only" in low:
        return "gate"
    return "note"


def cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


class Converter:
    def __init__(self, lines: list[str]):
        self.lines = lines
        self.i = 0
        self.out: list[str] = []
        self.toc: list[tuple[str, str]] = []  # (number, title) for h2

    # -- helpers ---------------------------------------------------------- #
    def peek(self, offset: int = 0) -> str | None:
        j = self.i + offset
        return self.lines[j] if j < len(self.lines) else None

    def blank(self, line: str | None) -> bool:
        return line is None or not line.strip()

    def para_text(self, stop_extra=()) -> str:
        """Consume a paragraph, joining lazy continuation lines."""
        parts = [self.lines[self.i].strip()]
        self.i += 1
        while True:
            nxt = self.peek()
            if self.blank(nxt):
                break
            if HEADING.match(nxt) or HR.match(nxt) or TABLE_ROW.match(nxt) or QUOTE.match(nxt):
                break
            if OL_ITEM.match(nxt) or UL_ITEM.match(nxt):
                break
            if any(p.match(nxt) for p in stop_extra):
                break
            parts.append(nxt.strip())
            self.i += 1
        return " ".join(parts)

    # -- block handlers --------------------------------------------------- #
    def heading(self) -> None:
        level, title = HEADING.match(self.lines[self.i]).groups()
        depth = len(level)
        self.i += 1
        anchor = slug(title)
        num = re.match(r"^(\d+)\.\s*(.*)$", title)
        if depth == 2 and num:
            n, rest = num.groups()
            self.toc.append((n, rest))
            self.out.append(
                f'<h2 id="{anchor}"><span class="secno" aria-hidden="true">{n}</span>'
                f"<span>{inline(rest)}</span></h2>"
            )
        else:
            if depth == 2:
                self.toc.append(("", title))
            self.out.append(f'<h{depth} id="{anchor}">{inline(title)}</h{depth}>')

    def table(self) -> None:
        header = cells(self.lines[self.i])
        self.i += 2  # header + alignment rule
        body: list[list[str]] = []
        while not self.blank(self.peek()) and TABLE_ROW.match(self.peek() or ""):
            body.append(cells(self.lines[self.i]))
            self.i += 1
        head = "".join(f"<th>{inline(c)}</th>" for c in header)
        rows = "".join(
            "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in body
        )
        self.out.append(
            '<div class="table-wrap"><table><thead><tr>'
            f"{head}</tr></thead><tbody>{rows}</tbody></table></div>"
        )

    def blockquote(self) -> None:
        parts: list[str] = []
        while (line := self.peek()) is not None and QUOTE.match(line):
            parts.append(QUOTE.match(line).group(1).strip())
            self.i += 1
        # A blank quote line separates paragraphs inside the callout.
        chunks, current = [], []
        for p in parts:
            if p:
                current.append(p)
            elif current:
                chunks.append(" ".join(current))
                current = []
        if current:
            chunks.append(" ".join(current))
        body = " ".join(chunks)
        inner = "".join(f"<p>{inline(c)}</p>" for c in chunks)
        self.out.append(f'<blockquote class="callout {callout_kind(body)}">{inner}</blockquote>')

    def list_block(self, ordered: bool) -> None:
        tag = "ol" if ordered else "ul"
        pattern = OL_ITEM if ordered else UL_ITEM
        items: list[str] = []
        while True:
            line = self.peek()
            if line is None or not pattern.match(line):
                break
            if not ordered and UL_ITEM.match(line).group(1):
                break  # an indented bullet belongs to the item above
            m = pattern.match(line)
            self.i += 1
            # `raw` accumulates the item's own text so inline markup that wraps
            # across a line break is converted once, over the joined string.
            raw = m.group(2)
            chunks: list[str] = []
            # An indented line is only a *new paragraph* if a blank line separated
            # it from the item's text; otherwise it is a lazy continuation of the
            # same sentence, and must be joined before inline markup is applied.
            broke = False
            # Continuations: wrapped text, indented paragraphs, or a nested list.
            while True:
                nxt = self.peek()
                if nxt is None:
                    break
                if not nxt.strip():
                    after = self.peek(1)
                    # a blank line then an indented line keeps the item open
                    if after is not None and re.match(r"^\s{2,}\S", after) and not pattern.match(after):
                        self.i += 1
                        broke = True
                        continue
                    break
                if pattern.match(nxt) and not (not ordered and UL_ITEM.match(nxt).group(1)):
                    break
                if HEADING.match(nxt) or HR.match(nxt) or QUOTE.match(nxt):
                    break
                if TABLE_ROW.match(nxt):
                    break
                nested = UL_ITEM.match(nxt)
                if nested and nested.group(1):
                    sub: list[str] = []
                    while (l2 := self.peek()) is not None and UL_ITEM.match(l2) and UL_ITEM.match(l2).group(1):
                        sub_text = UL_ITEM.match(l2).group(2)
                        self.i += 1
                        while (l3 := self.peek()) is not None and l3.strip() and not UL_ITEM.match(l3) and re.match(r"^\s{4,}\S", l3):
                            sub_text += " " + l3.strip()
                            self.i += 1
                        sub.append(f"<li>{inline(sub_text)}</li>")
                    chunks.append("<ul>" + "".join(sub) + "</ul>")
                    continue
                if re.match(r"^\s{2,}\S", nxt) and broke:
                    # A genuine sub-paragraph: gather its own wrapped lines before
                    # converting, for the same reason as `raw`.
                    para = [nxt.strip()]
                    self.i += 1
                    while (l2 := self.peek()) is not None and l2.strip() and re.match(r"^\s{2,}\S", l2) \
                            and not UL_ITEM.match(l2) and not pattern.match(l2):
                        para.append(l2.strip())
                        self.i += 1
                    chunks.append(f"<p>{inline(' '.join(para))}</p>")
                    continue
                # lazy continuation of the item's own text
                raw += " " + nxt.strip()
                self.i += 1
            items.append("<li>" + inline(raw) + "".join(chunks) + "</li>")
        self.out.append(f"<{tag}>" + "".join(items) + f"</{tag}>")

    # -- driver ----------------------------------------------------------- #
    def run(self) -> str:
        while self.i < len(self.lines):
            line = self.lines[self.i]
            if not line.strip():
                self.i += 1
            elif HEADING.match(line):
                self.heading()
            elif HR.match(line):
                # A rule immediately before a heading is redundant — the heading
                # carries its own top border. Drop it rather than hiding it in CSS,
                # where a `hr + h2` selector would risk hiding the heading instead.
                j = self.i + 1
                while j < len(self.lines) and not self.lines[j].strip():
                    j += 1
                if j >= len(self.lines) or not HEADING.match(self.lines[j]):
                    self.out.append("<hr />")
                self.i += 1
            elif TABLE_ROW.match(line) and TABLE_RULE.match(self.peek(1) or ""):
                self.table()
            elif QUOTE.match(line):
                self.blockquote()
            elif OL_ITEM.match(line):
                self.list_block(ordered=True)
            elif UL_ITEM.match(line):
                self.list_block(ordered=False)
            else:
                self.out.append(f"<p>{inline(self.para_text())}</p>")
        return "\n".join(self.out)


# --------------------------------------------------------------------------- #
# Page shell
# --------------------------------------------------------------------------- #
CSS = """
*, *::before, *::after { box-sizing: border-box; }

:root {
  color-scheme: light dark;

  /* Type: a system serif for headings (document authority, deliberately unlike
     the product's sans chrome); system sans for reading; mono pulls real weight
     because the guide is full of permission and geo codes. */
  --serif: "Iowan Old Style", "Charter", "Bitstream Charter", Georgia, "Times New Roman", serif;
  --sans: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  --mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace;

  /* Palette taken from the app: its navy shell, its interactive blue, and the
     two semantic hues its review-gate badges already use. */
  --ground:      #f6f8fb;
  --surface:     #ffffff;
  --surface-alt: #eef2f7;
  --ink:         #101822;
  --ink-soft:    #3d4855;
  --ink-mute:    #5a6575;
  --rule:        #d8e0ea;
  --rule-soft:   #e6ecf3;
  --accent:      #2c6bd1;
  --accent-soft: #eaf1fc;
  --approved:    #2c7a57;
  --approved-bg: #e8f4ee;
  --caution:     #8f5e0d;
  --caution-bg:  #fbf1de;
  --shadow:      0 1px 2px rgba(16, 24, 34, .05), 0 8px 24px -16px rgba(16, 24, 34, .18);
}

@media (prefers-color-scheme: dark) {
  :root {
    --ground:      #0d131b;
    --surface:     #131b25;
    --surface-alt: #182231;
    --ink:         #e6ecf3;
    --ink-soft:    #b7c2d0;
    --ink-mute:    #8b98a8;
    --rule:        #26313f;
    --rule-soft:   #1d2734;
    --accent:      #79aaf2;
    --accent-soft: #16243a;
    --approved:    #6cc39a;
    --approved-bg: #10241c;
    --caution:     #e0ac5c;
    --caution-bg:  #251c0e;
    --shadow:      0 1px 2px rgba(0, 0, 0, .4), 0 8px 24px -16px rgba(0, 0, 0, .6);
  }
}

/* The viewer's toggle must win over the media query, in both directions. */
:root[data-theme="dark"] {
  --ground: #0d131b; --surface: #131b25; --surface-alt: #182231;
  --ink: #e6ecf3; --ink-soft: #b7c2d0; --ink-mute: #8b98a8;
  --rule: #26313f; --rule-soft: #1d2734;
  --accent: #79aaf2; --accent-soft: #16243a;
  --approved: #6cc39a; --approved-bg: #10241c;
  --caution: #e0ac5c; --caution-bg: #251c0e;
  --shadow: 0 1px 2px rgba(0,0,0,.4), 0 8px 24px -16px rgba(0,0,0,.6);
}
:root[data-theme="light"] {
  --ground: #f6f8fb; --surface: #ffffff; --surface-alt: #eef2f7;
  --ink: #101822; --ink-soft: #3d4855; --ink-mute: #5a6575;
  --rule: #d8e0ea; --rule-soft: #e6ecf3;
  --accent: #2c6bd1; --accent-soft: #eaf1fc;
  --approved: #2c7a57; --approved-bg: #e8f4ee;
  --caution: #8f5e0d; --caution-bg: #fbf1de;
  --shadow: 0 1px 2px rgba(16,24,34,.05), 0 8px 24px -16px rgba(16,24,34,.18);
}

body {
  margin: 0;
  background: var(--ground);
  color: var(--ink);
  font-family: var(--sans);
  font-size: 16.5px;
  line-height: 1.65;
  -webkit-font-smoothing: antialiased;
}

.masthead {
  border-bottom: 1px solid var(--rule);
  background: var(--surface);
}
.masthead-inner {
  max-width: 1180px; margin: 0 auto; padding: 2.4rem 1.5rem 2rem;
  display: flex; flex-direction: column; gap: .5rem;
}
.eyebrow {
  font-family: var(--mono); font-size: .7rem; letter-spacing: .14em;
  text-transform: uppercase; color: var(--accent);
}
.masthead h1 {
  font-family: var(--serif); font-weight: 600; font-size: clamp(2rem, 4.4vw, 2.9rem);
  line-height: 1.1; margin: 0; letter-spacing: -.015em; text-wrap: balance;
}
.standfirst {
  margin: 0; max-width: 62ch; color: var(--ink-soft); font-size: 1.03rem;
}

.shell {
  max-width: 1180px; margin: 0 auto; padding: 0 1.5rem 6rem;
  display: grid; grid-template-columns: 1fr; gap: 3rem;
}
@media (min-width: 1080px) {
  .shell { grid-template-columns: 15rem minmax(0, 1fr); gap: 4rem; align-items: start; }
  .rail { position: sticky; top: 2rem; max-height: calc(100vh - 4rem); overflow-y: auto; }
}

.rail { padding-top: 2.75rem; }
.rail h2 {
  font-family: var(--mono); font-size: .68rem; letter-spacing: .14em;
  text-transform: uppercase; color: var(--ink-mute);
  margin: 0 0 .85rem; padding-bottom: .6rem; border-bottom: 1px solid var(--rule);
}
.rail ol { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: .1rem; }
.rail a {
  display: grid; grid-template-columns: 1.6rem 1fr; gap: .35rem;
  padding: .28rem .4rem; border-radius: 4px;
  color: var(--ink-soft); text-decoration: none; font-size: .855rem; line-height: 1.35;
}
.rail a:hover { background: var(--surface-alt); color: var(--ink); }
.rail a .n {
  font-family: var(--mono); font-size: .74rem; color: var(--ink-mute);
  font-variant-numeric: tabular-nums; text-align: right;
}
.rail a.active { background: var(--accent-soft); color: var(--accent); font-weight: 600; }
.rail a.active .n { color: var(--accent); }
.rail a:focus-visible, .doc a:focus-visible, .themer:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 2px;
}

.doc { min-width: 0; padding-top: 2.5rem; max-width: 72ch; }
.doc > * { margin-inline: 0; }

.doc h2 {
  font-family: var(--serif); font-weight: 600; letter-spacing: -.01em;
  font-size: clamp(1.5rem, 2.6vw, 1.95rem); line-height: 1.2;
  margin: 3.4rem 0 1.1rem; padding-top: 1.6rem; border-top: 1px solid var(--rule);
  display: grid; grid-template-columns: auto 1fr; gap: .7rem; align-items: baseline;
  text-wrap: balance; scroll-margin-top: 1.5rem;
}
.doc h2:first-child { margin-top: 0; border-top: 0; padding-top: 0; }
.doc h2 .secno {
  font-family: var(--mono); font-size: .82rem; font-weight: 500;
  color: var(--accent); font-variant-numeric: tabular-nums;
  transform: translateY(-.15em);
}
.doc h3 {
  font-family: var(--sans); font-weight: 650; font-size: 1.06rem; letter-spacing: -.005em;
  margin: 2.1rem 0 .6rem; color: var(--ink); scroll-margin-top: 1.5rem;
}
.doc h4 { font-size: .98rem; font-weight: 650; margin: 1.5rem 0 .4rem; }

.doc p { margin: 0 0 1.05rem; }
.doc a { color: var(--accent); text-decoration-thickness: 1px; text-underline-offset: 2px; }

.doc ul, .doc ol { margin: 0 0 1.15rem; padding-left: 1.35rem; display: flex; flex-direction: column; gap: .42rem; }
.doc li > ul, .doc li > ol { margin: .42rem 0 .1rem; }
.doc li > p { margin: .5rem 0 0; }
.doc li::marker { color: var(--ink-mute); }
.doc ol > li::marker { font-family: var(--mono); font-size: .85em; }

.doc code {
  font-family: var(--mono); font-size: .855em;
  background: var(--surface-alt); border: 1px solid var(--rule-soft);
  padding: .08em .34em; border-radius: 3px;
  /* Long identifiers (docs/integration-contract-v1.md) must be able to break on a
     narrow screen rather than push the page sideways. */
  overflow-wrap: anywhere;
}
.doc strong { font-weight: 650; color: var(--ink); }

.doc hr { border: 0; border-top: 1px solid var(--rule-soft); margin: 2.5rem 0; }

/* Tables carry a lot of this guide: roles x permissions, exports, trackers. */
.table-wrap {
  overflow-x: auto; margin: 0 0 1.4rem;
  border: 1px solid var(--rule); border-radius: 6px; background: var(--surface);
  box-shadow: var(--shadow);
}
table { border-collapse: collapse; width: 100%; font-size: .9rem; }
thead th {
  text-align: left; font-family: var(--mono); font-weight: 500;
  font-size: .68rem; letter-spacing: .1em; text-transform: uppercase;
  color: var(--ink-mute); background: var(--surface-alt);
  padding: .62rem .85rem; border-bottom: 1px solid var(--rule); white-space: nowrap;
}
tbody td { padding: .68rem .85rem; border-bottom: 1px solid var(--rule-soft); vertical-align: top; }
tbody tr:last-child td { border-bottom: 0; }
tbody td:first-child { color: var(--ink); }
tbody code { overflow-wrap: anywhere; }

/* Callouts mirror the app's own state language rather than decorating. */
.callout {
  margin: 0 0 1.4rem; padding: .95rem 1.1rem;
  border-left: 3px solid var(--ink-mute); border-radius: 0 6px 6px 0;
  background: var(--surface); color: var(--ink-soft);
}
.callout p { margin: 0; }
.callout p + p { margin-top: .7rem; }
.callout.note { border-left-color: var(--accent); background: var(--accent-soft); }
.callout.gate {
  border-left-color: var(--approved); background: var(--approved-bg);
  color: var(--ink); font-size: 1.05rem;
}
.callout.gate strong { color: var(--approved); }
.callout.caution { border-left-color: var(--caution); background: var(--caution-bg); }
.callout.caution strong { color: var(--caution); }

.themer {
  position: fixed; right: 1rem; bottom: 1rem; z-index: 10;
  display: inline-flex; align-items: center; gap: .4rem;
  font-family: var(--mono); font-size: .7rem; letter-spacing: .08em; text-transform: uppercase;
  padding: .5rem .7rem; border-radius: 999px; cursor: pointer;
  background: var(--surface); color: var(--ink-mute);
  border: 1px solid var(--rule); box-shadow: var(--shadow);
}
.themer:hover { color: var(--ink); }

.colophon {
  max-width: 1180px; margin: 0 auto; padding: 1.6rem 1.5rem 3rem;
  border-top: 1px solid var(--rule); color: var(--ink-mute); font-size: .85rem;
}

@media (prefers-reduced-motion: reduce) {
  * { animation: none !important; transition: none !important; scroll-behavior: auto !important; }
}

@media print {
  .rail, .themer { display: none; }
  body { background: #fff; color: #000; font-size: 10.5pt; }
  .shell { display: block; max-width: none; padding: 0; }
  .doc { max-width: none; }
  .doc h2 { page-break-after: avoid; }
  .table-wrap, .callout { page-break-inside: avoid; box-shadow: none; }
}
"""

JS = """
(function () {
  var root = document.documentElement;
  var btn = document.querySelector('.themer');
  var label = document.getElementById('themer-label');
  function current() {
    return root.dataset.theme ||
      (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  }
  function paint() { label.textContent = current() === 'dark' ? 'Light' : 'Dark'; }
  btn.addEventListener('click', function () {
    root.dataset.theme = current() === 'dark' ? 'light' : 'dark';
    paint();
  });
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', paint);
  paint();

  // Mark the section being read in the contents rail. Deliberately position-based
  // rather than IntersectionObserver: deep inside a long section no heading is on
  // screen at all, and the reader still needs to know where they are.
  var links = {};
  Array.prototype.forEach.call(document.querySelectorAll('.rail a'), function (a) {
    links[a.getAttribute('href').slice(1)] = a;
  });
  var heads = Array.prototype.slice.call(document.querySelectorAll('.doc h2[id]'));
  if (!heads.length) return;
  var rail = document.querySelector('.rail');
  var active = null;

  function spy() {
    var line = window.innerHeight * 0.28;   // the reader's eye, roughly
    var current = heads[0].id;
    for (var i = 0; i < heads.length; i++) {
      if (heads[i].getBoundingClientRect().top <= line) { current = heads[i].id; } else { break; }
    }
    // At the very bottom, the last section is the one being read.
    if (window.innerHeight + window.scrollY >= document.body.offsetHeight - 4) {
      current = heads[heads.length - 1].id;
    }
    if (current === active) return;
    if (active && links[active]) {
      links[active].classList.remove('active');
      links[active].removeAttribute('aria-current');
    }
    active = current;
    var a = links[active];
    if (!a) return;
    a.classList.add('active');
    a.setAttribute('aria-current', 'true');
    // Keep the marker in view when the rail itself scrolls.
    if (rail && rail.scrollHeight > rail.clientHeight) {
      var top = a.offsetTop - rail.clientHeight / 2;
      rail.scrollTo({ top: top, behavior: 'auto' });
    }
  }

  var queued = false;
  function onScroll() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(function () { queued = false; spy(); });
  }
  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', onScroll);
  spy();
})();
"""


def build() -> str:
    lines = SRC.read_text(encoding="utf-8").split("\n")

    # The H1 becomes the masthead and the hand-written "## Contents" list is
    # replaced by the rail; everything else in the source is carried through.
    title = next(line[2:].strip() for line in lines if line.startswith("# "))
    h1_at = next(i for i, line in enumerate(lines) if line.startswith("# "))
    toc_at = next(i for i, line in enumerate(lines) if line.strip() == "## Contents")
    start = next(i for i, line in enumerate(lines) if re.match(r"^## 1\. ", line))

    # Preamble = between the H1 and the Contents list. Its first paragraph is the
    # standfirst; the rest open the document.
    pre = Converter(lines[h1_at + 1 : toc_at]).run()
    blocks = re.findall(r"<p>.*?</p>|<blockquote.*?</blockquote>|<hr />", pre, flags=re.S)
    blocks = [b for b in blocks if b != "<hr />"]
    standfirst_html = blocks[0][3:-4] if blocks else ""
    preamble = "".join(blocks[1:])

    conv = Converter(lines[start:])
    body = preamble + "\n" + conv.run()

    rail = "".join(
        f'<li><a href="#{slug((n + ". " + t) if n else t)}">'
        f'<span class="n">{n or "—"}</span><span>{html.escape(t, quote=False)}</span></a></li>'
        for n, t in conv.toc
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(title)}</title>
<meta name="description" content="Task-oriented user guide to the SMART CoMM-R web platform." />
<style>{CSS}</style>
</head>
<body>
<header class="masthead">
  <div class="masthead-inner">
    <p class="eyebrow">Web platform &middot; User guide</p>
    <h1>{html.escape(title)}</h1>
    <p class="standfirst">{standfirst_html}</p>
  </div>
</header>

<div class="shell">
  <nav class="rail" aria-label="Contents">
    <h2>Contents</h2>
    <ol>{rail}</ol>
  </nav>
  <main class="doc">
{body}
  </main>
</div>

<footer class="colophon">
  Generated from <code>docs/user-guide.md</code> by <code>scripts/build_user_guide.py</code> —
  edit the markdown, not this file.
</footer>

<button class="themer" type="button" aria-label="Switch colour theme">
  <span id="themer-label">Dark</span>
</button>
<script>{JS}</script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="exit non-zero if the HTML is stale")
    args = ap.parse_args()

    rendered = build()
    if args.check:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != rendered:
            print(f"{OUT.relative_to(ROOT)} is stale — run: python scripts/build_user_guide.py")
            return 1
        print(f"{OUT.relative_to(ROOT)} is up to date.")
        return 0

    OUT.write_text(rendered, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(rendered):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
