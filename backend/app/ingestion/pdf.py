"""PDF ingestion: text layer when it exists, OCR per page when it doesn't.

Designed for ~1000-page files: pages are processed one at a time, a bad page never aborts the
file, and `start_page`/`end_page` let a worker resume from a checkpoint or process a chunk.
"""
from __future__ import annotations

import logging
import math
from collections.abc import Callable

import pymupdf as fitz  # PyMuPDF >= 1.24.3 ("fitz" alias is deprecated)
from PIL import Image

from app.config import Settings
from app.ingestion.errors import IngestionError
from app.ingestion.ocr import ocr_page_image
from app.ingestion.textutil import normalize_text
from app.ingestion.types import PageResult

log = logging.getLogger(__name__)

MAX_RENDER_PIXELS = 40_000_000


def pdf_chunks(page_count: int, chunk_size: int) -> list[tuple[int, int]]:
    """1-based inclusive page ranges, e.g. 60 pages / 25 -> [(1,25),(26,50),(51,60)]."""
    return [(s, min(s + chunk_size - 1, page_count)) for s in range(1, page_count + 1, chunk_size)]


def open_pdf(path) -> fitz.Document:
    try:
        doc = fitz.open(path)
    except Exception as e:
        raise IngestionError("CORRUPT_FILE", f"cannot open PDF: {e}")
    if doc.needs_pass and not doc.authenticate(""):
        doc.close()
        raise IngestionError("ENCRYPTED_FILE", "PDF is password protected")
    if doc.page_count == 0:
        doc.close()
        raise IngestionError("CORRUPT_FILE", "PDF has no readable pages")
    return doc


def _garbled(text: str) -> bool:
    bad = sum(1 for c in text if c == "�" or (ord(c) < 32 and c not in "\n\r\t"))
    return bad / max(len(text), 1) > 0.2


def _image_coverage(page) -> float:
    try:
        area = page.rect.width * page.rect.height
        if area <= 0:
            return 0.0
        covered = 0.0
        for info in page.get_image_info():
            r = fitz.Rect(info["bbox"]).intersect(page.rect)
            if not r.is_empty:
                covered += r.width * r.height
        return min(1.0, covered / area)
    except Exception:
        return 0.0


def _needs_ocr(text: str, page, settings: Settings) -> tuple[bool, str | None]:
    s = text.strip()
    if len(s) < settings.min_text_chars_per_page:
        return True, ("SPARSE_TEXT_LAYER" if s else None)
    if _garbled(s):
        return True, "GARBLED_TEXT_LAYER"
    if len(s) < 200 and _image_coverage(page) > 0.6:
        return True, "IMAGE_PAGE_WITH_THIN_TEXT"
    return False, None


def _render(page, dpi: int) -> Image.Image:
    r = page.rect
    px = (r.width / 72 * dpi) * (r.height / 72 * dpi)
    if px > MAX_RENDER_PIXELS:
        dpi = max(72, int(dpi * math.sqrt(MAX_RENDER_PIXELS / px)))
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _process_page(doc: fitz.Document, no: int, settings: Settings) -> PageResult:
    warnings: list[str] = []
    try:
        page = doc.load_page(no - 1)
        text = page.get_text("text", sort=True) or ""
        need_ocr, reason = _needs_ocr(text, page, settings)
        if not need_ocr:
            return PageResult(no, normalize_text(text), "text_layer")
        if reason:
            warnings.append(reason)
        outcome = ocr_page_image(_render(page, settings.ocr_dpi), settings)
        warnings += outcome.warnings
        if not outcome.text.strip() and text.strip():
            warnings.append("OCR_EMPTY_USED_TEXT_LAYER")
            return PageResult(no, normalize_text(text), "text_layer", warnings=warnings)
        return PageResult(no, outcome.text, "ocr", ocr_confidence=outcome.confidence, warnings=warnings)
    except IngestionError as e:
        return PageResult(no, "", "failed", warnings=[f"{e.code}: {e.message}"])
    except Exception as e:  # damaged page content stream etc.; never abort the whole file
        log.warning("page %s failed: %s", no, e)
        return PageResult(no, "", "failed", warnings=[f"PAGE_ERROR: {type(e).__name__}: {e}"])


def ingest_pdf(
    path,
    settings: Settings,
    on_page: Callable[[PageResult, int], None] | None = None,
    start_page: int = 1,
    end_page: int | None = None,
) -> tuple[int, list[PageResult], list[str]]:
    """Returns (total_page_count, pages_processed, file_warnings)."""
    doc = open_pdf(path)
    try:
        total = doc.page_count
        if total > settings.max_pdf_pages:
            raise IngestionError("TOO_MANY_PAGES", f"{total} pages exceeds limit of {settings.max_pdf_pages}")
        warnings: list[str] = []
        if getattr(doc, "is_repaired", False):
            warnings.append("PDF_REPAIRED: file structure was damaged and has been repaired")
        last = min(end_page or total, total)
        pages: list[PageResult] = []
        for no in range(max(start_page, 1), last + 1):
            result = _process_page(doc, no, settings)
            pages.append(result)
            if on_page:
                on_page(result, total)
        return total, pages, warnings
    finally:
        doc.close()
