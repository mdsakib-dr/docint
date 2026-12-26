import numpy as np
import pytest
from PIL import Image

from app.ingestion import IngestionError, ingest_file
from app.ingestion.ocr import estimate_skew
from tests.conftest import INVOICE_LINES, degrade, needs_tesseract, render_text_image

pytestmark = needs_tesseract


@pytest.mark.parametrize("fixture", ["png_image", "jpg_image"])
def test_png_and_jpg_are_ocrd(fixture, request, settings):
    res = ingest_file(request.getfixturevalue(fixture), settings=settings)
    assert res.kind == "image" and res.page_count == 1
    text = res.pages[0].text
    assert "INVOICE" in text.upper() and "1100.00" in text and "Globex" in text


def test_multipage_tiff_yields_one_page_per_frame(tiff_multipage, settings):
    res = ingest_file(tiff_multipage, settings=settings)
    assert res.subtype == "tiff" and res.page_count == 2
    assert "0042" in res.pages[0].text and "0043" in res.pages[1].text


def test_poor_quality_scan_is_still_readable(poor_quality_image, settings):
    res = ingest_file(poor_quality_image, settings=settings)
    text = res.pages[0].text.upper()
    assert "INVOICE" in text and "1100" in text
    assert res.pages[0].ocr_confidence is not None


def test_skew_estimate_recovers_rotation_angle():
    skewed = degrade(render_text_image(INVOICE_LINES), angle=3.0, noise=0, blur=0)
    from app.ingestion.ocr import to_gray
    angle = estimate_skew(to_gray(skewed))
    assert abs(abs(angle) - 3.0) < 1.0


def test_tiny_image_gets_low_resolution_warning(docs, settings):
    from PIL import ImageDraw, ImageFont
    path = docs / "tiny.png"
    img = Image.new("RGB", (400, 120), "white")
    ImageDraw.Draw(img).text((20, 30), "Total: 55.00", fill="black", font=ImageFont.load_default(size=32))
    img.save(path)
    res = ingest_file(path, settings=settings)
    assert "LOW_RESOLUTION" in res.pages[0].warnings
    assert "55.00" in res.pages[0].text


def test_blank_image_is_rejected_as_no_content(docs, settings):
    path = docs / "blank.png"
    Image.new("RGB", (800, 600), "white").save(path)
    with pytest.raises(IngestionError) as e:
        ingest_file(path, settings=settings)
    assert e.value.code == "NO_CONTENT"


def test_truncated_image_recovers_what_it_can(docs, png_image, settings):
    path = docs / "truncated.png"
    data = png_image.read_bytes()
    path.write_bytes(data[: int(len(data) * 0.7)])
    res = ingest_file(path, settings=settings)
    assert any(w.startswith("IMAGE_TRUNCATED") for w in res.pages[0].warnings)
    assert "INVOICE" in res.pages[0].text.upper()
