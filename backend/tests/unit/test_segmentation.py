from app.extraction.segment import segment_pages
from app.ingestion.types import PageResult


def pages(texts):
    return [PageResult(i + 1, t, "text_layer") for i, t in enumerate(texts)]


def test_anchor_boundaries_and_continuation():
    result = segment_pages(pages([
        "Invoice No: INV-1\nTotal: 10.00",
        "continued line items\nmore items",
        "Invoice No: INV-2\nTotal: 20.00",
    ]))
    assert len(result.segments) == 2
    assert result.segments[0].pages == [1, 2]
    assert result.segments[1].pages == [3]


def test_page_of_n_starts_a_new_invoice():
    result = segment_pages(pages([
        "Invoice No: INV-1\nPage 1 of 2",
        "Invoice No: INV-1\nPage 2 of 2",
        "Invoice No: INV-2\nTotal: 5.00",
    ]))
    assert [s.pages for s in result.segments] == [[1, 2], [3]]


def test_fallback_windows_without_anchors():
    result = segment_pages(pages(["just text 10.00", "more text 20.00", "third page"]))
    assert result.warnings == ["SEGMENTATION_FALLBACK"]
    assert [s.pages for s in result.segments] == [[1, 2], [3]]
    assert all("SEGMENTATION_FALLBACK" in s.warnings for s in result.segments)


def test_long_segment_is_split_and_flagged():
    texts = ["Invoice No: INV-1\nTotal: 10.00"] + ["continuation"] * 9
    result = segment_pages(pages(texts), max_segment_pages=4)
    assert len(result.segments) == 3
    assert all("SEGMENT_TOO_LONG" in s.warnings for s in result.segments)
