"""
Page detection in the Tier-B preprocessor (phase 39).

A photographed attendance sheet arrives with a desk, a hand or a floor around it.
Cropping to the page and flattening its perspective buys two things: the vision
encoder stops spending context on furniture (phase 23 measured 3411 tokens for image
and prompt before a single cell was written, and its first live run died on truncated
JSON), and a photograph taken over the top of a page stops being a trapezoid — which
`deskew` cannot fix, because rotation is not perspective.

**The important tests here are the refusals.** A missed page costs accuracy. A
*wrongly* detected page costs data: the strongest rectangle on an attendance sheet is
the sheet's own printed table, and cropping to it discards every row written outside
it. That is not a degraded extraction, it is a silently shorter one.

Skipped rather than failed without OpenCV: it lives in `requirements-ai.txt` and the
tier is opt-in, so a default install has no `cv2` and the pipeline is expected to fall
back to Pillow (which does no detection at all).
"""

import pytest

cv2 = pytest.importorskip("cv2", reason="page detection is the OpenCV path; the Pillow fallback does none")
np = pytest.importorskip("numpy")

from ai_gateway.vision import preprocess  # noqa: E402 — after the importorskip guards


def _sheet(width=800, height=1100, *, rows=8, inset=60):
    """A white page carrying a printed attendance table, and one row *below* it.

    That last row is the whole point of the fixture: it is what a table-crop throws
    away, so its survival is what the refusal test actually measures.
    """
    page = np.full((height, width), 250, np.uint8)
    x0, x1 = inset, width - inset
    y0, y1 = inset * 2, height - inset
    cv2.rectangle(page, (x0, y0), (x1, y1), 40, 2)
    for i in range(1, rows):
        y = y0 + i * (y1 - y0) // rows
        cv2.line(page, (x0, y), (x1, y), 40, 1)
        cv2.putText(page, f"Attendee {i}", (x0 + 8, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, 30, 1)
    cv2.putText(page, "Late signatory", (x0 + 8, y1 + 28), cv2.FONT_HERSHEY_SIMPLEX, 0.5, 30, 1)
    return page


def _on_a_surface(page, *, skew=0.0, margin=140, surface=110):
    """The page as photographed: laid on a darker surface, optionally at an angle."""
    height, width = page.shape
    canvas = np.full((height + margin * 2, width + margin * 2), surface, np.uint8)
    canvas[margin : margin + height, margin : margin + width] = page
    if skew:
        rows, cols = canvas.shape
        shift = skew / 100.0 * width
        src = np.array([[margin, margin], [margin + width, margin], [margin + width, margin + height], [margin, margin + height]], "float32")
        dst = np.array(
            [[margin + shift, margin], [margin + width, margin + shift / 2], [margin + width - shift, margin + height], [margin, margin + height - shift / 2]],
            "float32",
        )
        canvas = cv2.warpPerspective(canvas, cv2.getPerspectiveTransform(src, dst), (cols, rows), borderValue=surface)
    return canvas


def _run(image):
    ok, buffer = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    assert ok
    out, notes = preprocess(buffer.tobytes())
    decoded = cv2.imdecode(np.frombuffer(out, np.uint8), cv2.IMREAD_GRAYSCALE)
    return decoded, notes


# --------------------------------------------------------------------------- #
# what it should find
# --------------------------------------------------------------------------- #
def test_a_page_on_a_desk_is_cropped_out_of_the_frame():
    framed = _on_a_surface(_sheet())

    out, notes = _run(framed)

    assert notes["page_detected"] is True
    assert "page_warp" in notes["steps"]
    # The surround is gone: the output is the page, not the photograph.
    assert out.shape[0] < framed.shape[0] and out.shape[1] < framed.shape[1]
    assert out.shape[0] == pytest.approx(1100, abs=60)
    assert out.shape[1] == pytest.approx(800, abs=60)


def test_a_page_photographed_at_an_angle_is_flattened():
    """What `deskew` cannot do. A rotation matrix turns a trapezoid into a rotated
    trapezoid; only a perspective transform squares it up."""
    out, notes = _run(_on_a_surface(_sheet(), skew=9))

    assert notes["page_detected"] is True
    # Squared up to roughly the page's own proportions rather than the skewed frame's.
    assert out.shape[0] / out.shape[1] == pytest.approx(1100 / 800, rel=0.25)


def test_detection_is_recorded_on_the_job_as_provenance():
    """P-QA-7: a reviewer comparing a transcription with the photograph needs to know
    the model was shown a *corrected* image, not the one that was taken."""
    _, notes = _run(_on_a_surface(_sheet()))

    assert set(notes) >= {"opencv", "page_detected", "deskew_degrees", "resized", "steps"}
    assert notes["opencv"] is True


# --------------------------------------------------------------------------- #
# what it must refuse — the tests that protect attendee rows
# --------------------------------------------------------------------------- #
def test_a_sheet_filling_the_frame_is_never_cropped_to_its_own_table():
    """The failure this feature would otherwise have shipped.

    With no desk in shot, the strongest rectangle in the image is the printed table,
    and it comfortably passes an area threshold. Cropping to it would discard the
    signatory written below the last ruled line — a shorter attendance sheet, with
    nothing anywhere saying so. What refuses it is the boundary: a page is brighter
    than what surrounds it, and a table is the same paper on both sides of its line.
    """
    page = _sheet()

    out, notes = _run(page)

    assert notes["page_detected"] is False
    assert "page_warp" not in notes["steps"]
    # Full height kept, so the row under the table is still in the image.
    assert out.shape[0] == page.shape[0]
    assert out.shape[1] == page.shape[1]


def test_noise_with_no_page_in_it_is_left_alone():
    noise = np.random.default_rng(7).integers(0, 255, (600, 800), dtype=np.uint8)

    out, notes = _run(noise)

    assert notes["page_detected"] is False
    assert out.shape == noise.shape


def test_a_page_on_a_surface_of_the_same_brightness_is_refused():
    """A white sheet on a white table has no boundary to find. Refusing costs the
    crop; guessing would cut into the page."""
    _, notes = _run(_on_a_surface(_sheet(), surface=248))

    assert notes["page_detected"] is False


def test_a_tiny_bright_rectangle_is_not_mistaken_for_the_page():
    """Well under the area floor — a form's own signature box, or a reflection."""
    frame = np.full((900, 700), 90, np.uint8)
    cv2.rectangle(frame, (300, 400), (420, 470), 250, -1)

    _, notes = _run(frame)

    assert notes["page_detected"] is False


def test_preprocessing_still_never_fails_the_job():
    """The caller's contract (SAD §13.3): an image this cannot improve is sent as-is.
    Detection is one more thing that must not turn a salvageable sheet into a 500."""
    out, notes = preprocess(b"not an image at all")

    assert out == b"not an image at all"
    assert notes["page_detected"] is False
