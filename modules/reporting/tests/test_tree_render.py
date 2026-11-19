"""Problem-tree rasteriser (MOB-11 / W-MOB11-030).

The export has to be the diagram the reviewer saw on screen — cards, trunk,
connectors — not a bullet list of the same data. These tests hold that shape by
reading the pixels back, and hold the font resolution that a Linux-only
regression once broke silently.
"""

import io

import pytest
from PIL import Image, ImageFont

from reporting.tree_render import _font, _wrap, font_is_real, render_png

pytestmark = pytest.mark.django_db(transaction=False)

CORE_NAVY = (33, 41, 92)
EFFECT_RED = (176, 58, 46)
CAUSE_BLUE = (28, 114, 147)

TREE = {
    "core_problem": "Low routine immunisation uptake",
    "causes": [
        {"text": "Caregiver hesitancy", "children": [{"text": "Rumours about vaccine safety"}]},
        {"text": "Distance to the facility", "children": [{"text": "No transport on market days"}]},
    ],
    "effects": [{"text": "Measles outbreak risk", "children": [{"text": "Under-5 deaths"}]}],
}


def _image(tree=TREE, community="Demo Community 1") -> Image.Image:
    return Image.open(io.BytesIO(render_png(tree, community)))


def _colour_count(img: Image.Image, rgb, tolerance: int = 12) -> int:
    return sum(count for count, pixel in img.convert("RGB").getcolors(maxcolors=1 << 24) if all(abs(a - b) <= tolerance for a, b in zip(pixel, rgb)))


def test_render_draws_the_diagram_not_a_list():
    """Trunk band, effect cards and cause cards all present, in that vertical order."""
    img = _image()
    assert _colour_count(img, CORE_NAVY) > 5000, "no filled core-problem band"
    assert _colour_count(img, EFFECT_RED) > 400, "no effect card borders"
    assert _colour_count(img, CAUSE_BLUE) > 400, "no cause card borders"

    rgb = img.convert("RGB")

    def rows_of(colour):
        return [y for y in range(rgb.height) if any(rgb.getpixel((x, y)) == colour for x in range(0, rgb.width, 3))]

    rows = {"effect": rows_of(EFFECT_RED), "core": rows_of(CORE_NAVY), "cause": rows_of(CAUSE_BLUE)}
    # Effects above the trunk, causes below it — the standard problem-tree layout.
    assert max(rows["effect"]) < max(rows["core"])
    assert min(rows["cause"]) > min(rows["core"])


def test_width_follows_the_widest_row():
    """A row of six cards must not be squeezed into the width three would take."""
    narrow = _image()
    wide = _image({**TREE, "causes": [{"text": f"Cause {n}"} for n in range(6)]})
    assert wide.width > narrow.width


def test_bold_font_resolves_to_a_real_file():
    """Regression: the bold candidates were macOS-only, so every bold string on a
    Linux container fell back to PIL's bitmap default — which has no em dash and
    drew the title separator as a tofu box."""
    assert font_is_real(bold=True), "bold text would fall back to PIL's default font"
    assert font_is_real(bold=False)
    assert isinstance(_font(24, True), ImageFont.FreeTypeFont)
    assert _font(24, True).getmask("—").size != (0, 0), "em dash has no glyph in the chosen bold font"


def test_long_label_wraps_then_ellipsises():
    from PIL import ImageDraw

    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines = _wrap(draw, "a very long problem statement " * 12, _font(23), 300, 3)
    assert len(lines) == 3
    assert lines[-1].endswith("…")


def test_empty_tree_still_renders():
    """Defensive: the schema demands at least one of each, the renderer must not
    assume it (a normalizer drops nodes with blank text)."""
    img = _image({"core_problem": "Nothing captured", "causes": [], "effects": []})
    assert img.width > 0 and img.height > 0
    assert _colour_count(img, CORE_NAVY) > 5000


def test_png_is_a_png():
    assert render_png(TREE, "Demo")[:8] == b"\x89PNG\r\n\x1a\n"
