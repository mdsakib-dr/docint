"""Single entry point for all file types: ingest_file(path) -> IngestResult."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from app.config import Settings, get_settings
from app.ingestion.errors import IngestionError
from app.ingestion.image import ingest_image
from app.ingestion.pdf import ingest_pdf
from app.ingestion.sniff import sniff_file
from app.ingestion.spreadsheet import ingest_csv, ingest_excel
from app.ingestion.types import IngestResult, PageResult

_ALL_FAILED_CODE = {"pdf": "OCR_FAILED", "image": "OCR_FAILED", "spreadsheet": "PARSE_FAILED", "csv": "PARSE_FAILED"}
_KNOWN_CODES = {
    "CORRUPT_FILE", "ENCRYPTED_FILE", "OCR_UNAVAILABLE", "OCR_FAILED", "IMAGE_TOO_LARGE",
    "PARSE_FAILED", "PAGE_ERROR",
}


def _code_from_warning(w: str) -> str | None:
    code = w.split(":", 1)[0]
    return code if code in _KNOWN_CODES else None


def ingest_file(
    path: str | Path,
    original_name: str | None = None,
    settings: Settings | None = None,
    on_page: Callable[[PageResult, int], None] | None = None,
    start_page: int = 1,
    end_page: int | None = None,
) -> IngestResult:
    """Extract per-page text (+ tables for spreadsheets) from any supported file.

    `start_page` / `end_page` apply to PDFs only: resume from a checkpoint or process a chunk.
    `on_page(page, total)` is called after each page so callers can persist progress.
    Raises IngestionError with a stable `.code` when the file cannot be processed at all;
    individual bad pages/sheets are returned as method="failed" instead of aborting.
    """
    settings = settings or get_settings()
    p = Path(path)
    try:
        size = p.stat().st_size
    except FileNotFoundError:
        raise IngestionError("FILE_NOT_FOUND", f"{p} does not exist")
    if size == 0:
        raise IngestionError("EMPTY_FILE", "file is empty")
    if size > settings.max_upload_mb * 1024 * 1024:
        raise IngestionError("FILE_TOO_LARGE", f"{size / 1e6:.1f} MB exceeds limit of {settings.max_upload_mb} MB")

    sniffed = sniff_file(p, original_name)
    warnings = list(sniffed.warnings)

    if sniffed.kind == "pdf":
        total, pages, w = ingest_pdf(p, settings, on_page, start_page, end_page)
    elif sniffed.kind == "image":
        total, pages, w = ingest_image(p, settings, on_page)
    elif sniffed.kind == "spreadsheet":
        total, pages, w = ingest_excel(p, sniffed.subtype, settings, on_page)
    else:
        total, pages, w = ingest_csv(p, settings, on_page)
    warnings += w

    resuming = sniffed.kind == "pdf" and (start_page > 1 or end_page is not None)
    if pages and all(pg.failed for pg in pages):
        first = pages[0].warnings[0] if pages[0].warnings else ""
        code = _code_from_warning(first) or _ALL_FAILED_CODE[sniffed.kind]
        raise IngestionError(code, f"all {len(pages)} page(s) failed; first error: {first}")
    if not resuming and not any(pg.text.strip() for pg in pages):
        raise IngestionError("NO_CONTENT", "no text could be extracted (blank or unreadable document)")

    return IngestResult(kind=sniffed.kind, subtype=sniffed.subtype, mime_type=sniffed.mime,
                        page_count=total, pages=pages, warnings=warnings)
