"""Image ingestion (JPG / PNG / multi-frame TIFF) via OCR."""
from __future__ import annotations

import logging
from collections.abc import Callable

from PIL import Image, ImageFile, ImageOps, UnidentifiedImageError

from app.config import Settings
from app.ingestion.errors import IngestionError
from app.ingestion.ocr import ocr_page_image
from app.ingestion.types import PageResult

log = logging.getLogger(__name__)


def _read_frame(path, index: int, allow_truncated: bool) -> Image.Image:
    prev = ImageFile.LOAD_TRUNCATED_IMAGES
    ImageFile.LOAD_TRUNCATED_IMAGES = allow_truncated
    try:
        with Image.open(path) as im:
            im.seek(index)
            im.load()
            return ImageOps.exif_transpose(im).copy()
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = prev


def ingest_image(
    path,
    settings: Settings,
    on_page: Callable[[PageResult, int], None] | None = None,
) -> tuple[int, list[PageResult], list[str]]:
    try:
        with Image.open(path) as im:
            n_frames = getattr(im, "n_frames", 1)
    except Image.DecompressionBombError as e:
        raise IngestionError("IMAGE_TOO_LARGE", str(e))
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as e:
        raise IngestionError("CORRUPT_FILE", f"cannot open image: {e}")

    if n_frames > settings.max_pdf_pages:
        raise IngestionError("TOO_MANY_PAGES", f"{n_frames} frames exceeds limit of {settings.max_pdf_pages}")

    pages: list[PageResult] = []
    for i in range(n_frames):
        no = i + 1
        warnings: list[str] = []
        try:
            try:
                frame = _read_frame(path, i, allow_truncated=False)
            except OSError:
                frame = _read_frame(path, i, allow_truncated=True)
                warnings.append("IMAGE_TRUNCATED: file ends early, recovered partial image")
            outcome = ocr_page_image(frame, settings)
            page = PageResult(no, outcome.text, "ocr", ocr_confidence=outcome.confidence,
                              warnings=warnings + outcome.warnings)
        except Image.DecompressionBombError as e:
            page = PageResult(no, "", "failed", warnings=[f"IMAGE_TOO_LARGE: {e}"])
        except IngestionError as e:
            page = PageResult(no, "", "failed", warnings=[f"{e.code}: {e.message}"])
        except (OSError, SyntaxError, ValueError, EOFError) as e:
            page = PageResult(no, "", "failed", warnings=[f"CORRUPT_FILE: frame {no} unreadable: {e}"])
        except Exception as e:
            log.warning("frame %s failed: %s", no, e)
            page = PageResult(no, "", "failed", warnings=[f"PAGE_ERROR: {type(e).__name__}: {e}"])
        pages.append(page)
        if on_page:
            on_page(page, n_frames)
    return n_frames, pages, []
