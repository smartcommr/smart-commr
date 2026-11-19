"""
Server-side Problem Tree rasteriser (MOB-11 / W-MOB11-030).

Draws the diagram the web draws: effects (branches) as cards along the top, the
core problem (the trunk) as a band across the middle, root causes (roots) as
cards along the bottom, each card tied to the trunk by a connector. Sub-nodes sit
inside their parent's card, one indented line each.

The layout mirrors `frontend/src/features/communities/ProblemsTab.tsx` — same
arrangement, same palette — so the exported PNG (and the PDF that embeds it) is
the picture the reviewer saw on screen, not a second rendering of the same data
in a different shape. It is drawn at print scale, so where the SVG's fixed-width
cards clip a long label with an ellipsis, this wraps it instead.
"""

import io
from functools import lru_cache
from typing import Optional

# Palette, shared with the SVG.
_INK = (33, 41, 92)
_EFFECT = (176, 58, 46)  # warm — consequences above
_CAUSE = (28, 114, 147)  # cool — causes below
_CORE_BG = (33, 41, 92)
_CARD_BG = (255, 255, 255)
_NODE_INK = (40, 40, 40)
_CHILD_INK = (85, 85, 85)
_EFFECT_WIRE = (224, 207, 203)
_CAUSE_WIRE = (207, 224, 231)
_MUTED = (122, 122, 122)

# Geometry (print scale — roughly twice the SVG's).
_MARGIN = 56
_CARD_W = 340
_CARD_GAP = 30
_CARD_PAD = 18
_CARD_RADIUS = 12
_MIN_W = 1100
_ROW_GAP = 46
_CORE_H = 82
_CORE_MAX_W = 900

_TITLE_SIZE = 32
_LABEL_SIZE = 24
_CORE_SIZE = 26
_NODE_SIZE = 23
_CHILD_SIZE = 20

# Real font files, in the order we would rather have them. The bold list used to
# hold macOS paths only, so on a Linux container every bold string — the title,
# the core band, the section labels — silently fell back to PIL's bitmap default,
# which has no em dash and rendered the title's separator as a tofu box.
_BOLD_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
)
_REGULAR_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
)


@lru_cache(maxsize=32)
def _font(size: int, bold: bool = False):
    from PIL import ImageFont

    for path in _BOLD_FONTS if bold else _REGULAR_FONTS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:  # pragma: no cover — only on a host with no usable font at all
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover
        return ImageFont.load_default()


def font_is_real(bold: bool = False) -> bool:
    """True when a font file resolved rather than PIL's glyph-poor default."""
    from PIL import ImageFont

    return isinstance(_font(_NODE_SIZE, bold), ImageFont.FreeTypeFont)


# --------------------------------------------------------------------------- #
# Text
# --------------------------------------------------------------------------- #
def _text_w(draw, text: str, font) -> float:
    return draw.textlength(text, font=font)


def _wrap(draw, text: str, font, max_w: int, max_lines: int) -> list[str]:
    """Greedy wrap to `max_w`, ellipsising whatever will not fit in `max_lines`."""
    text = " ".join(str(text or "").split())
    if not text:
        return [""]
    lines: list[str] = []
    current = ""
    words = text.split(" ")
    for index, word in enumerate(words):
        trial = f"{current} {word}".strip()
        if not current or _text_w(draw, trial, font) <= max_w:
            current = trial
            continue
        lines.append(current)
        current = word
        if len(lines) == max_lines:
            # Nothing more will fit — put the remainder back and ellipsise below.
            current = " ".join(words[index:])
            break
    if len(lines) < max_lines:
        lines.append(current)
        return lines
    lines[-1] = _ellipsise(draw, f"{lines[-1]} {current}".strip(), font, max_w)
    return lines


def _ellipsise(draw, text: str, font, max_w: int) -> str:
    if _text_w(draw, text, font) <= max_w:
        return text
    while text and _text_w(draw, text + "…", font) > max_w:
        text = text[:-1]
    return text.rstrip() + "…"


def _line_h(font) -> int:
    return int(font.size * 1.32)


# --------------------------------------------------------------------------- #
# Cards
# --------------------------------------------------------------------------- #
def _node_lines(draw, node) -> tuple[list[str], list[list[str]]]:
    """(wrapped title lines, [wrapped lines per child]) for one cause/effect."""
    inner = _CARD_W - 2 * _CARD_PAD
    if not isinstance(node, dict):
        return _wrap(draw, str(node), _font(_NODE_SIZE, True), inner, 3), []
    title = _wrap(draw, node.get("text", ""), _font(_NODE_SIZE, True), inner, 3)
    children = [_wrap(draw, (child.get("text", "") if isinstance(child, dict) else str(child)), _font(_CHILD_SIZE), inner - 20, 2) for child in (node.get("children") or [])]
    return title, children


def _card_h(title: list[str], children: list[list[str]]) -> int:
    height = 2 * _CARD_PAD + len(title) * _line_h(_font(_NODE_SIZE, True))
    if children:
        height += 8 + sum(len(lines) * _line_h(_font(_CHILD_SIZE)) for lines in children)
    return height


def _draw_card(draw, x: int, y: int, height: int, title: list[str], children: list[list[str]], color) -> None:
    draw.rounded_rectangle([x, y, x + _CARD_W, y + height], radius=_CARD_RADIUS, fill=_CARD_BG, outline=color, width=3)
    title_font = _font(_NODE_SIZE, True)
    child_font = _font(_CHILD_SIZE)
    cursor = y + _CARD_PAD
    for line in title:
        draw.text((x + _CARD_PAD, cursor), line, fill=_NODE_INK, font=title_font)
        cursor += _line_h(title_font)
    if children:
        cursor += 8
    for lines in children:
        for index, line in enumerate(lines):
            prefix = "– " if index == 0 else "   "
            draw.text((x + _CARD_PAD + 10, cursor), prefix + line, fill=_CHILD_INK, font=child_font)
            cursor += _line_h(child_font)


def _columns(count: int, content_w: int, left: int) -> list[int]:
    """Left x of each card, spread evenly across the content width (as the SVG does)."""
    if count <= 0:
        return []
    slot = content_w / count
    return [int(left + index * slot + (slot - _CARD_W) / 2) for index in range(count)]


# --------------------------------------------------------------------------- #
# Render
# --------------------------------------------------------------------------- #
def render_png(tree: dict, community_name: str = "") -> bytes:
    from PIL import Image, ImageDraw

    effects = list(tree.get("effects") or [])
    causes = list(tree.get("causes") or [])
    core = tree.get("core_problem", "")

    # A first pass on a scratch image: text measurement needs a draw context, and
    # the canvas cannot be sized until every card has been measured.
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    effect_cards = [_node_lines(probe, node) for node in effects]
    cause_cards = [_node_lines(probe, node) for node in causes]

    cols = max(len(effect_cards), len(cause_cards), 1)
    content_w = max(cols * _CARD_W + (cols - 1) * _CARD_GAP, _MIN_W - 2 * _MARGIN)
    width = content_w + 2 * _MARGIN

    title_font = _font(_TITLE_SIZE, True)
    label_font = _font(_LABEL_SIZE, True)
    core_font = _font(_CORE_SIZE, True)

    effect_h = max([_card_h(*card) for card in effect_cards], default=0)
    cause_h = max([_card_h(*card) for card in cause_cards], default=0)
    empty_h = _line_h(_font(_NODE_SIZE)) + 8
    effect_h = effect_h or empty_h
    cause_h = cause_h or empty_h

    core_w = min(content_w, _CORE_MAX_W)
    core_lines = _wrap(probe, f"CORE PROBLEM:  {core}", core_font, core_w - 2 * _CARD_PAD, 2)
    core_h = max(_CORE_H, 2 * _CARD_PAD + len(core_lines) * _line_h(core_font))

    label_h = _line_h(label_font) + 10
    head_h = _MARGIN + _line_h(title_font) + 26
    height = head_h + label_h + effect_h + _ROW_GAP + core_h + _ROW_GAP + label_h + cause_h + _MARGIN

    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)

    heading = f"Problem Tree — {community_name}" if community_name else "Problem Tree"
    draw.text((_MARGIN, _MARGIN), _ellipsise(draw, heading, title_font, content_w), fill=_INK, font=title_font)

    effect_y = head_h + label_h
    core_y = effect_y + effect_h + _ROW_GAP
    cause_label_y = core_y + core_h + _ROW_GAP
    cause_y = cause_label_y + label_h
    mid_x = width // 2

    draw.text((_MARGIN, head_h), "EFFECTS", fill=_EFFECT, font=label_font)
    draw.text((_MARGIN, cause_label_y), "ROOT CAUSES", fill=_CAUSE, font=label_font)

    # Connectors first, so the cards and the trunk sit on top of them.
    for x in _columns(len(effect_cards), content_w, _MARGIN):
        draw.line([mid_x, core_y, x + _CARD_W // 2, effect_y + effect_h], fill=_EFFECT_WIRE, width=3)
    for x in _columns(len(cause_cards), content_w, _MARGIN):
        draw.line([mid_x, core_y + core_h, x + _CARD_W // 2, cause_y], fill=_CAUSE_WIRE, width=3)

    for x, (title, children) in zip(_columns(len(effect_cards), content_w, _MARGIN), effect_cards):
        _draw_card(draw, x, effect_y, effect_h, title, children, _EFFECT)
    for x, (title, children) in zip(_columns(len(cause_cards), content_w, _MARGIN), cause_cards):
        _draw_card(draw, x, cause_y, cause_h, title, children, _CAUSE)

    if not effect_cards:
        draw.text((_MARGIN, effect_y), "None recorded.", fill=_MUTED, font=_font(_NODE_SIZE))
    if not cause_cards:
        draw.text((_MARGIN, cause_y), "None recorded.", fill=_MUTED, font=_font(_NODE_SIZE))

    # The trunk, drawn last so it reads as the anchor of the diagram.
    core_x = mid_x - core_w // 2
    draw.rounded_rectangle([core_x, core_y, core_x + core_w, core_y + core_h], radius=_CARD_RADIUS, fill=_CORE_BG)
    cursor = core_y + (core_h - len(core_lines) * _line_h(core_font)) // 2
    for line in core_lines:
        draw.text((mid_x - _text_w(draw, line, core_font) / 2, cursor), line, fill=(255, 255, 255), font=core_font)
        cursor += _line_h(core_font)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def png_to_pdf_html(png_bytes: bytes) -> str:
    import base64

    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


def render(tree: dict, community_name: str, fmt: str) -> Optional[bytes]:
    """PNG bytes for fmt in {png}; None for unsupported (PDF handled by caller via template)."""
    if fmt in ("png",):
        return render_png(tree, community_name)
    return None
