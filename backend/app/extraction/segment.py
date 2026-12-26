"""Split a document's pages into invoice segments before any LLM call.

Segmentation runs on stored page text. It is deterministic and cheap, which
matters for 1000-page PDFs: only the pages of an actual invoice are ever sent to
the model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Anchors that usually start a new invoice.
_NUMBER_ANCHOR = re.compile(
    r"(?:invoice|inv|bill|receipt|credit[ \t]*note)[ \t]*(?:no|number|nr|#)?\.?[ \t]*[:#]?[ \t]*"
    r"([A-Z0-9][A-Z0-9/._-]{1,})",
    re.IGNORECASE,
)
_PAGE_OF_N = re.compile(r"page\s+(\d+)\s+of\s+(\d+)", re.IGNORECASE)
_AMOUNT_LIKE = re.compile(
    r"(?:total|amount|subtotal|sub-total|tax|vat|gst|balance|due|net)\b"
    r"|[€£¥₹$]\s*\d|\d+[.,]\d{2}\b",
    re.IGNORECASE,
)
_NON_INVOICE_START = re.compile(r"^(?:cover\s+letter|terms\s+and\s+conditions|t&c|index)\b", re.IGNORECASE)


@dataclass
class Segment:
    page_start: int
    page_end: int
    pages: list[int] = field(default_factory=list)
    text: str = ""
    invoice_number_hint: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.pages)


@dataclass
class SegmentationResult:
    segments: list[Segment]
    skipped_pages: list[int]
    warnings: list[str]


def _anchor(text: str) -> str | None:
    # Iterate: a bare "INVOICE" heading can match the prefix of the pattern.
    for m in _NUMBER_ANCHOR.finditer(text or ""):
        value = m.group(1).strip(".,;:")
        if any(ch.isdigit() for ch in value):
            return value
    return None


def render_segment_text(pages: dict[int, str], page_numbers: list[int]) -> str:
    return "\n\n".join(f"=== PAGE {no} ===\n{pages.get(no, '')}" for no in page_numbers)


def segment_pages(
    pages: list,
    max_segment_pages: int = 8,
) -> SegmentationResult:
    """Group page objects (page_no, text) into invoice segments.

    Returns segments plus the pages deliberately skipped (cover letters, T&Cs).
    """
    if not pages:
        return SegmentationResult([], [], [])

    by_no = {int(p.page_no): p for p in pages}
    texts = {int(p.page_no): (p.text or "") for p in pages}
    ordered = sorted(by_no)
    warnings: list[str] = []

    anchors = {no: _anchor(texts[no]) for no in ordered}
    has_any_anchor = any(anchors.values())

    if not has_any_anchor:
        # Unusual layout: fixed windows of two pages, every invoice flagged.
        segments: list[Segment] = []
        for i in range(0, len(ordered), 2):
            chunk = ordered[i:i + 2]
            segments.append(Segment(
                page_start=chunk[0], page_end=chunk[-1], pages=chunk,
                text=render_segment_text(texts, chunk),
                warnings=["SEGMENTATION_FALLBACK"],
            ))
        return SegmentationResult(segments, [], ["SEGMENTATION_FALLBACK"])

    raw: list[Segment] = []
    skipped: list[int] = []
    current: Segment | None = None
    previous_was_last = False

    for no in ordered:
        text = texts[no]
        anchor = anchors[no]
        page_of_n = _PAGE_OF_N.search(text)
        starts_new = False

        if current is None:
            starts_new = True
        elif page_of_n and int(page_of_n.group(1)) == 1:
            starts_new = True
        elif previous_was_last:
            starts_new = True
        elif anchor is not None and current.invoice_number_hint is not None and anchor != current.invoice_number_hint:
            starts_new = True

        # Skip obvious non-invoice pages only before a segment has started.
        if current is None and not starts_new:
            skipped.append(no)
            continue

        if starts_new:
            if current is None and anchor is None and not _AMOUNT_LIKE.search(text):
                skipped.append(no)
                continue
            if _NON_INVOICE_START.search(text.strip()) and anchor is None:
                skipped.append(no)
                continue
            current = Segment(
                page_start=no, page_end=no, pages=[no],
                invoice_number_hint=anchor,
            )
            raw.append(current)
        else:
            assert current is not None
            current.pages.append(no)
            current.page_end = no
            if current.invoice_number_hint is None and anchor is not None:
                current.invoice_number_hint = anchor

        previous_was_last = bool(page_of_n and int(page_of_n.group(1)) == int(page_of_n.group(2)))

    # Cap segment length: split and flag for review.
    capped: list[Segment] = []
    for seg in raw:
        if len(seg.pages) <= max_segment_pages:
            capped.append(seg)
            continue
        for i in range(0, len(seg.pages), max_segment_pages):
            chunk = seg.pages[i:i + max_segment_pages]
            capped.append(Segment(
                page_start=chunk[0], page_end=chunk[-1], pages=chunk,
                invoice_number_hint=seg.invoice_number_hint,
                warnings=["SEGMENT_TOO_LONG"],
            ))

    for seg in capped:
        seg.text = render_segment_text(texts, seg.pages)
    return SegmentationResult(capped, skipped, warnings)
