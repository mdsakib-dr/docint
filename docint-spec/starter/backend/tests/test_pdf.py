from app.ingestion import ingest_file
from app.ingestion.pdf import pdf_chunks
from tests.conftest import needs_tesseract


def test_digital_pdf_uses_text_layer_without_ocr(digital_pdf, settings):
    res = ingest_file(digital_pdf, settings=settings)
    assert (res.kind, res.page_count) == ("pdf", 3)
    assert all(p.method == "text_layer" and p.ocr_confidence is None for p in res.pages)
    assert "INV-2024-0001" in res.pages[0].text
    assert "INV-2024-0003" in res.pages[2].text
    assert res.stats["ocr_pages"] == 0


@needs_tesseract
def test_scanned_pdf_falls_back_to_ocr(scanned_pdf, settings):
    res = ingest_file(scanned_pdf, settings=settings)
    assert res.page_count == 2 and all(p.method == "ocr" for p in res.pages)
    text = res.pages[0].text
    assert "INVOICE" in text.upper()
    assert "1100.00" in text and "Acme" in text
    assert res.pages[0].ocr_confidence and res.pages[0].ocr_confidence > 70


@needs_tesseract
def test_mixed_pdf_chooses_method_per_page(mixed_pdf, settings):
    res = ingest_file(mixed_pdf, settings=settings)
    assert [p.method for p in res.pages] == ["text_layer", "ocr"]
    assert "INV-2024-0042" in res.pages[0].text


def test_page_range_for_chunked_or_resumed_processing(digital_pdf, settings):
    res = ingest_file(digital_pdf, settings=settings, start_page=2, end_page=3)
    assert res.page_count == 3
    assert [p.page_no for p in res.pages] == [2, 3]


def test_progress_callback_fires_once_per_page(digital_pdf, settings):
    seen = []
    ingest_file(digital_pdf, settings=settings, on_page=lambda page, total: seen.append((page.page_no, total)))
    assert seen == [(1, 3), (2, 3), (3, 3)]


def test_pdf_chunks_cover_every_page_exactly_once():
    assert pdf_chunks(60, 25) == [(1, 25), (26, 50), (51, 60)]
    assert pdf_chunks(1, 25) == [(1, 1)]
    covered = [n for s, e in pdf_chunks(1000, 25) for n in range(s, e + 1)]
    assert covered == list(range(1, 1001))
