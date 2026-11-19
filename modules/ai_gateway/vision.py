"""
Image preprocessing for Tier B (SAD §13.3 shipped artifacts: deskew + contrast),
plus page detection (phase 39).

A photographed sheet is rarely square to the page, rarely evenly lit, and rarely
alone in the frame — a hand holding it, a desk around it, a floor beyond that — and
all three cost accuracy before the model sees a single character. The prototype's
`run_extraction.py` preprocessed with OpenCV, and this is that step.

**Page detection is here rather than on the handset**, decided 2026-09-09. The
device-side scanners all failed one bar or another: the mature one detects edges with
Google ML Kit, a proprietary binary that would change what an organization inherits
when it builds the app (and which the mobile repo's licence gate explicitly cannot
see inside a plugin's native half), while the Apache-2.0 alternatives are two years
stale or effectively unused. OpenCV is already here, already audited, and already
doing the neighbouring work. What the handset keeps is the part that needs a human:
preview, rotate, crop and confirm before the sheet is queued.

Two things it buys, and the first is not cosmetic. Cropping to the page removes
pixels the vision encoder would otherwise spend context on — phase 23 measured 3411
tokens for image and prompt before a single cell was written, and its first live run
died on truncated JSON. The second is perspective: `deskew` corrects *rotation*, and
a photograph taken over the top of a page is a trapezoid, which no rotation fixes.

**OpenCV is optional here on purpose.** The AI tier is an opt-in profile and must not
add a mandatory dependency for the instances that never enable it (the same rule that
keeps `client.py` on stdlib `urllib`). So it lives in `requirements-ai.txt`
(`AI_EXTRAS=1` at image build time): OpenCV does the deskew when it is installed,
Pillow — already a hard dependency for media thumbnails — does grayscale and contrast
normalization when it is not, and the pipeline works either way. What degrades without
OpenCV is accuracy on a crooked photo, not the feature.

Preprocessing never fails the job. An image this cannot improve is sent as-is: a
worse photograph is a worse extraction, which the validators and the reviewer already
bracket, whereas a failed job hides a sheet somebody photographed.
"""

import io
import logging

logger = logging.getLogger(__name__)

# Below this the deskew is noise-fitting rather than correction, and above it the
# estimate is more likely a mis-detected table edge than a genuinely rotated page.
_MIN_DESKEW_DEGREES = 0.3
_MAX_DESKEW_DEGREES = 20.0

# Long edge cap. A 12 MP phone photo carries far more pixels than a 7B VLM's vision
# encoder can use; downscaling first cuts base64 payload and inference time without
# touching legibility of handwriting at sheet scale.
_MAX_LONG_EDGE = 2000

# A detected quadrilateral is only believed when it covers this much of the frame.
# Below it the contour is more likely a printed box, a table border or a shadow than
# the page itself — and cropping to a table would silently discard the rows outside
# it, which is the one failure here that loses data rather than accuracy.
_MIN_PAGE_AREA_RATIO = 0.30

# …and no more than this, because a quad covering the whole frame is the frame: a
# sheet photographed edge to edge has nothing to crop, and "detecting" it is a no-op
# worth skipping rather than a warp worth applying.
_MAX_PAGE_AREA_RATIO = 0.98

# How far a corner may sit from a true rectangle's before the quad is rejected, as a
# fraction of the shorter side. A real page photographed at an angle is a convex
# trapezoid; a wildly irregular quad is a mis-detection.
_MAX_ASPECT_SKEW = 0.45

# How much brighter the inside of a candidate must be than the band just outside it,
# in grey levels, before it is believed to be the page.
#
# This is the check that stops the detector cropping to the sheet's own printed
# table, and it is a property rather than a tuned threshold: **a page sits on a
# darker surface; a table is drawn on the page.** Area alone cannot tell them apart —
# a page on a desk can be 40% of the frame and a table on a full-frame page can be
# 70%, so the ranges overlap. Found by probing a synthetic full-frame sheet, which
# was cropped to its table and lost the signatory row printed underneath it.
_MIN_PAGE_CONTRAST = 18.0

# Thickness of that outside band, as a fraction of the frame's shorter side.
_SURROUND_BAND = 0.02


def preprocess(image_bytes: bytes) -> tuple[bytes, dict]:
    """Return `(bytes to send, notes)`. `notes` is provenance, recorded on the job.

    The returned bytes are always a valid image — on any failure, the input.
    """
    notes: dict = {"opencv": False, "deskew_degrees": 0.0, "resized": False, "page_detected": False, "steps": []}
    try:
        out = _with_opencv(image_bytes, notes)
        if out is None:
            out = _with_pillow(image_bytes, notes)
        return out or image_bytes, notes
    except Exception:  # noqa: BLE001 — a bad photo must not fail a job the reviewer can still salvage
        logger.warning("Attendance image preprocessing failed; sending the original", exc_info=True)
        notes["steps"].append("skipped")
        return image_bytes, notes


def _with_opencv(image_bytes: bytes, notes: dict):
    try:
        import cv2  # noqa: PLC0415 — optional dependency, imported only when present
        import numpy as np
    except ImportError:
        return None

    buffer = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(buffer, cv2.IMREAD_GRAYSCALE)
    if image is None:
        return None
    notes["opencv"] = True

    image = _resize_cv(image, cv2, notes)

    # Page first, and before the contrast pass on purpose: CLAHE equalizes tile by
    # tile, which lifts the desk around the sheet to roughly the sheet's own
    # brightness and takes the page boundary with it. Detect the edge while it is
    # still an edge.
    warped = _page_warp(image, cv2, np)
    if warped is not None:
        image = warped
        notes["page_detected"] = True
        notes["steps"].append("page_warp")

    # CLAHE rather than a global stretch: a sheet photographed indoors is unevenly
    # lit, and one histogram for the whole page washes out the darker half.
    image = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(image)
    notes["steps"].append("clahe")

    angle = _skew_angle(image, cv2, np)
    if _MIN_DESKEW_DEGREES <= abs(angle) <= _MAX_DESKEW_DEGREES:
        height, width = image.shape[:2]
        matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
        image = cv2.warpAffine(image, matrix, (width, height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        notes["deskew_degrees"] = round(float(angle), 2)
        notes["steps"].append("deskew")

    ok, encoded = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    return encoded.tobytes() if ok else None


def _resize_cv(image, cv2, notes: dict):
    height, width = image.shape[:2]
    longest = max(height, width)
    if longest <= _MAX_LONG_EDGE:
        return image
    scale = _MAX_LONG_EDGE / longest
    notes["resized"] = True
    notes["steps"].append("resize")
    return cv2.resize(image, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_AREA)


def _page_warp(image, cv2, np):
    """The page, cropped out of the frame and flattened — or None to leave it alone.

    Deliberately conservative in both directions. A missed page costs some context
    and the perspective the deskew cannot fix; a *wrong* page costs attendee rows,
    because a quad fitted to the sheet's own printed table would crop the names
    outside it clean away. So a candidate has to be a plausible page — four corners,
    convex, a real fraction of the frame but not all of it, and not wildly
    irregular — or nothing happens.
    """
    try:
        blurred = cv2.GaussianBlur(image, (5, 5), 0)
        edges = cv2.Canny(blurred, 50, 150)
        # Close small gaps so a page edge broken by a shadow or a finger still reads
        # as one contour rather than four unusable fragments.
        closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        contours, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None

        frame_area = float(image.shape[0] * image.shape[1])
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
            area = cv2.contourArea(contour)
            if not (_MIN_PAGE_AREA_RATIO * frame_area <= area <= _MAX_PAGE_AREA_RATIO * frame_area):
                continue
            approx = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
            if len(approx) != 4 or not cv2.isContourConvex(approx):
                continue
            quad = _ordered_corners(approx.reshape(4, 2).astype("float32"), np)
            size = _warp_size(quad, np)
            if size is None:
                continue
            if not _sits_on_a_darker_surface(image, quad, cv2, np):
                continue
            width, height = size
            target = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype="float32")
            matrix = cv2.getPerspectiveTransform(quad, target)
            return cv2.warpPerspective(image, matrix, (width, height), flags=cv2.INTER_CUBIC)
        return None
    except Exception:  # noqa: BLE001 — the caller's contract is that preprocessing never fails a job
        logger.debug("Page detection found nothing usable; leaving the frame alone", exc_info=True)
        return None


def _sits_on_a_darker_surface(image, quad, cv2, np) -> bool:
    """Is this quad a page on a surface, or a rectangle drawn on a page?

    The discriminator is the boundary itself. Fill the quad, dilate it, and compare
    the mean brightness inside against the ring the dilation added: a page on a desk,
    a hand or a floor is markedly brighter than what surrounds it, while a printed
    table is the same paper on both sides of its own line.

    A quad that reaches the frame edge leaves no ring to measure, and that is the
    honest answer rather than a problem: a sheet photographed edge to edge has no
    surround, and nothing to crop away.
    """
    inside = np.zeros(image.shape[:2], np.uint8)
    cv2.fillConvexPoly(inside, quad.astype(np.int32), 255)
    band = max(3, int(_SURROUND_BAND * min(image.shape[:2])))
    grown = cv2.dilate(inside, np.ones((band * 2 + 1, band * 2 + 1), np.uint8))
    ring = cv2.subtract(grown, inside)
    # `cv2.mean` returns 0.0 for an all-zero mask, which would read as "pitch black
    # outside" and wave through exactly the case this exists to catch.
    if cv2.countNonZero(ring) < band * 8:
        return False
    return float(cv2.mean(image, mask=inside)[0]) - float(cv2.mean(image, mask=ring)[0]) >= _MIN_PAGE_CONTRAST


def _ordered_corners(points, np):
    """Corners as top-left, top-right, bottom-right, bottom-left.

    `approxPolyDP` returns them in contour order from an arbitrary start, so they
    have to be identified rather than assumed: the sum of the coordinates is smallest
    at the top-left and largest at the bottom-right, and the difference separates the
    other two.
    """
    ordered = np.zeros((4, 2), dtype="float32")
    total = points.sum(axis=1)
    ordered[0] = points[np.argmin(total)]
    ordered[2] = points[np.argmax(total)]
    diff = np.diff(points, axis=1)
    ordered[1] = points[np.argmin(diff)]
    ordered[3] = points[np.argmax(diff)]
    return ordered


def _warp_size(quad, np):
    """`(width, height)` for the flattened page, or None if the quad is not one.

    Each side is measured on both of its edges and the longer taken, so a corner
    pulled in by perspective does not shrink the whole output. A quad whose opposite
    sides disagree wildly is rejected here rather than warped into a smear.
    """
    top_left, top_right, bottom_right, bottom_left = quad
    widths = (np.linalg.norm(top_right - top_left), np.linalg.norm(bottom_right - bottom_left))
    heights = (np.linalg.norm(bottom_left - top_left), np.linalg.norm(bottom_right - top_right))
    width, height = int(max(widths)), int(max(heights))
    if width < 50 or height < 50:
        return None
    # Opposite sides of a page photographed at an angle differ, but not by half.
    if min(widths) < (1 - _MAX_ASPECT_SKEW) * max(widths):
        return None
    if min(heights) < (1 - _MAX_ASPECT_SKEW) * max(heights):
        return None
    return width, height


def _skew_angle(image, cv2, np) -> float:
    """Skew from the dominant near-horizontal lines — a ruled form's own grid is the
    most reliable angle reference on the page."""
    edges = cv2.Canny(image, 50, 150, apertureSize=3)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=120, minLineLength=int(image.shape[1] * 0.35), maxLineGap=20)
    if lines is None:
        return 0.0
    angles = []
    for x1, y1, x2, y2 in lines[:, 0]:
        angle = np.degrees(np.arctan2(float(y2 - y1), float(x2 - x1)))
        if abs(angle) <= _MAX_DESKEW_DEGREES:  # keep near-horizontal lines only
            angles.append(angle)
    return float(np.median(angles)) if angles else 0.0


def _with_pillow(image_bytes: bytes, notes: dict):
    """Fallback: grayscale, autocontrast, downscale. No deskew — a rotation estimate
    without edge detection would be a guess, and a wrongly rotated page is worse than
    a crooked one."""
    from PIL import Image, ImageOps

    image = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes)))
    if max(image.size) > _MAX_LONG_EDGE:
        image.thumbnail((_MAX_LONG_EDGE, _MAX_LONG_EDGE))
        notes["resized"] = True
        notes["steps"].append("resize")
    image = ImageOps.autocontrast(ImageOps.grayscale(image))
    notes["steps"].append("autocontrast")
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=92)
    return out.getvalue()
