"""
Server-side Influence–Interest matrix rasteriser (MOB-06 / W-SYS-032, W-BE-013).

Pillow draws the 2×2 matrix to a PNG once; the JPEG export is that raster and the
PDF export embeds the same raster, so the web SVG and both server renders agree
(W-MOB06-030). Influence is the vertical axis (High top, Low bottom); Interest is
the horizontal axis (Low left, High right):

    Q2 Keep Satisfied | Q1 Key Players      (High influence)
    -----------------------------------
    Q4 Monitor        | Q3 Keep Informed    (Low influence)
      (Low interest)      (High interest)
"""

import io
from typing import Optional

# quadrant key → (column, row): col 0=left/low-interest, 1=right/high-interest;
# row 0=top/high-influence, 1=bottom/low-influence.
_CELL = {
    "q2_keep_satisfied": (0, 0),
    "q1_key_players": (1, 0),
    "q4_monitor": (0, 1),
    "q3_keep_informed": (1, 1),
}
_CELL_TINT = {
    "q1_key_players": (232, 240, 233),
    "q2_keep_satisfied": (235, 238, 246),
    "q3_keep_informed": (245, 241, 233),
    "q4_monitor": (241, 241, 243),
}

_W = 1100
_H = 1000
_MARGIN_L = 150
_MARGIN_T = 130
_MARGIN_R = 60
_MARGIN_B = 90
_INK = (33, 41, 92)
_MUTED = (122, 122, 122)


def _font(size: int):
    from PIL import ImageFont

    for path in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/Arial.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)  # Pillow ≥10.1
    except TypeError:  # pragma: no cover — very old Pillow
        return ImageFont.load_default()


def render_png(payload: dict, title: str = "Stakeholder Influence–Interest Matrix") -> bytes:
    """Render the matrix payload (QuadrantService.matrix_payload) to PNG bytes."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (_W, _H), "white")
    draw = ImageDraw.Draw(img)

    title_font = _font(34)
    axis_font = _font(22)
    label_font = _font(24)
    chip_font = _font(20)
    hint_font = _font(18)

    draw.text((_MARGIN_L, 40), title, fill=_INK, font=title_font)

    grid_l, grid_t = _MARGIN_L, _MARGIN_T
    grid_r, grid_b = _W - _MARGIN_R, _H - _MARGIN_B
    mid_x = (grid_l + grid_r) // 2
    mid_y = (grid_t + grid_b) // 2
    cell_w = (grid_r - grid_l) // 2
    cell_h = (grid_b - grid_t) // 2

    by_key = {q["key"]: q for q in payload.get("quadrants", [])}

    # Cell tints + labels + chips.
    for key, (col, row) in _CELL.items():
        x0 = grid_l + col * cell_w
        y0 = grid_t + row * cell_h
        x1, y1 = x0 + cell_w, y0 + cell_h
        draw.rectangle([x0, y0, x1, y1], fill=_CELL_TINT.get(key, (245, 245, 245)))
        q = by_key.get(key, {})
        label = q.get("label", key)
        chips = q.get("stakeholders", [])
        draw.text((x0 + 18, y0 + 14), f"{label}  ({len(chips)})", fill=_INK, font=label_font)
        cy = y0 + 58
        for chip in chips:
            if cy > y1 - 30:
                draw.text((x0 + 18, cy), "…", fill=_MUTED, font=chip_font)
                break
            name = chip.get("name", "")
            role = chip.get("role", "")
            text = f"• {name}" + (f" — {role}" if role else "")
            if len(text) > 42:
                text = text[:41] + "…"
            draw.text((x0 + 18, cy), text, fill=(40, 40, 40), font=chip_font)
            cy += 30

    # Grid lines.
    draw.rectangle([grid_l, grid_t, grid_r, grid_b], outline=_INK, width=3)
    draw.line([mid_x, grid_t, mid_x, grid_b], fill=_INK, width=3)
    draw.line([grid_l, mid_y, grid_r, mid_y], fill=_INK, width=3)

    # Axis labels.
    draw.text((grid_l, grid_b + 16), "Low interest", fill=_MUTED, font=axis_font)
    draw.text((grid_r - 120, grid_b + 16), "High interest", fill=_MUTED, font=axis_font)
    draw.text((mid_x - 40, grid_b + 48), "INTEREST →", fill=_INK, font=axis_font)

    _vtext(img, "High influence", (30, grid_t + 20), _MUTED, axis_font)
    _vtext(img, "Low influence", (30, mid_y + 20), _MUTED, axis_font)
    _vtext(img, "↑ INFLUENCE", (95, mid_y - 60), _INK, axis_font)

    if payload.get("stakeholder_count", 0) == 0:
        draw.text((mid_x - 200, mid_y - 10), "No stakeholders mapped yet", fill=_MUTED, font=hint_font)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _vtext(img, text: str, xy, fill, font) -> None:
    """Draw text rotated 90° (for the vertical influence axis)."""
    from PIL import Image, ImageDraw

    tmp = Image.new("RGBA", (360, 40), (255, 255, 255, 0))
    d = ImageDraw.Draw(tmp)
    d.text((0, 0), text, fill=fill, font=font)
    rotated = tmp.rotate(90, expand=True)
    img.paste(rotated, (int(xy[0]), int(xy[1])), rotated)


def png_to_jpeg(png_bytes: bytes) -> bytes:
    from PIL import Image

    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def render_jpeg(payload: dict, title: Optional[str] = None) -> bytes:
    return png_to_jpeg(render_png(payload, title) if title else render_png(payload))
