"""Failure scenarios: corrupted, empty, wrong-type, encrypted, oversized and engine-down cases."""
import pytest
from pytesseract import TesseractNotFoundError

from app.config import Settings
from app.ingestion import IngestionError, ingest_file


def _code(path, settings=None, **kw) -> str:
    with pytest.raises(IngestionError) as e:
        ingest_file(path, settings=settings, **kw)
    return e.value.code


def test_missing_file(docs, settings):
    assert _code(docs / "nope.pdf", settings) == "FILE_NOT_FOUND"


def test_empty_file(docs, settings):
    p = docs / "empty.pdf"
    p.write_bytes(b"")
    assert _code(p, settings) == "EMPTY_FILE"


def test_random_bytes_named_pdf_is_corrupt(docs, settings):
    p = docs / "garbage.pdf"
    p.write_bytes(bytes(range(256)) * 40)
    assert _code(p, settings) == "CORRUPT_FILE"


def test_truncated_xlsx_is_corrupt(docs, xlsx_file, settings):
    p = docs / "cut.xlsx"
    p.write_bytes(xlsx_file.read_bytes()[:300])
    assert _code(p, settings) == "CORRUPT_FILE"


def test_truncated_pdf_never_crashes(docs, digital_pdf, settings):
    p = docs / "cut.pdf"
    p.write_bytes(digital_pdf.read_bytes()[:400])
    try:
        res = ingest_file(p, settings=settings)       # PyMuPDF may repair it ...
        assert res.page_count >= 1
    except IngestionError as e:                       # ... or we report a typed error
        assert e.code in {"CORRUPT_FILE", "NO_CONTENT", "OCR_FAILED", "OCR_UNAVAILABLE"}


def test_encrypted_pdf(encrypted_pdf, settings):
    assert _code(encrypted_pdf, settings) == "ENCRYPTED_FILE"


def test_zip_that_is_not_excel_is_unsupported(docs, settings):
    import zipfile
    p = docs / "fake.xlsx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", "<w/>")
    assert _code(p, settings) == "UNSUPPORTED_TYPE"


def test_plain_text_with_wrong_extension_is_unsupported(docs, settings):
    p = docs / "notes.txt"
    p.write_text("hello world")
    assert _code(p, settings) == "UNSUPPORTED_TYPE"


def test_binary_named_csv_is_corrupt(docs, settings):
    p = docs / "bin.csv"
    p.write_bytes(b"\x00\x01\x02\xff" * 500)
    assert _code(p, settings) == "CORRUPT_FILE"


def test_csv_with_only_blank_lines_has_no_content(docs, settings):
    p = docs / "blank.csv"
    p.write_text("\n\n  \n")
    assert _code(p, settings) == "NO_CONTENT"


def test_extension_mismatch_is_a_warning_not_an_error(docs, png_image, settings):
    p = docs / "actually_png.jpg"
    p.write_bytes(png_image.read_bytes())
    if __import__("shutil").which("tesseract"):
        res = ingest_file(p, settings=settings)
        assert any(w.startswith("EXTENSION_MISMATCH") for w in res.warnings)


def test_size_and_page_limits(digital_pdf):
    assert _code(digital_pdf, Settings(max_upload_mb=0)) == "FILE_TOO_LARGE"
    assert _code(digital_pdf, Settings(max_pdf_pages=2)) == "TOO_MANY_PAGES"


def test_ocr_engine_down_fails_scanned_pdf_with_clear_code(scanned_pdf, settings, monkeypatch):
    def boom(*a, **k):
        raise TesseractNotFoundError()
    monkeypatch.setattr("app.ingestion.ocr.pytesseract.image_to_data", boom)
    assert _code(scanned_pdf, settings) == "OCR_UNAVAILABLE"


def test_ocr_engine_down_still_returns_the_digital_pages(mixed_pdf, settings, monkeypatch):
    def boom(*a, **k):
        raise TesseractNotFoundError()
    monkeypatch.setattr("app.ingestion.ocr.pytesseract.image_to_data", boom)
    res = ingest_file(mixed_pdf, settings=settings)
    assert res.pages[0].method == "text_layer" and not res.pages[0].failed
    assert res.pages[1].failed and res.failed_pages == [2]
    assert res.pages[1].warnings[0].startswith("OCR_UNAVAILABLE")
