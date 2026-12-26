from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PageResult:
    """One unit of extracted content: a PDF page, an image frame, or a spreadsheet sheet."""

    page_no: int                      # 1-based
    text: str
    method: str                       # text_layer | ocr | table | failed
    label: str | None = None          # sheet name for spreadsheets
    ocr_confidence: float | None = None   # 0..100, only for OCR pages
    table: dict[str, Any] | None = None   # {"header", "rows", "preface", "n_rows"}
    warnings: list[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return self.method == "failed"


@dataclass
class IngestResult:
    kind: str                         # pdf | image | spreadsheet | csv
    subtype: str                      # pdf | png | jpeg | tiff | xlsx | xls | csv
    mime_type: str
    page_count: int                   # total pages in the file (may exceed len(pages) when resuming)
    pages: list[PageResult]
    warnings: list[str] = field(default_factory=list)   # file-level warnings

    @property
    def failed_pages(self) -> list[int]:
        return [p.page_no for p in self.pages if p.failed]

    @property
    def stats(self) -> dict[str, Any]:
        confs = [p.ocr_confidence for p in self.pages if p.ocr_confidence is not None]
        return {
            "pages_total": self.page_count,
            "pages_returned": len(self.pages),
            "text_layer_pages": sum(p.method == "text_layer" for p in self.pages),
            "ocr_pages": sum(p.method == "ocr" for p in self.pages),
            "table_pages": sum(p.method == "table" for p in self.pages),
            "failed_pages": len(self.failed_pages),
            "chars": sum(len(p.text) for p in self.pages),
            "mean_ocr_confidence": round(sum(confs) / len(confs), 1) if confs else None,
        }
