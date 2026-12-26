"""Detect the real file type from content (magic bytes), not from the extension."""
from __future__ import annotations

import codecs
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.ingestion.errors import IngestionError

# extension -> subtypes that are acceptable for that extension
EXT_SUBTYPES: dict[str, set[str]] = {
    ".pdf": {"pdf"},
    ".jpg": {"jpeg"}, ".jpeg": {"jpeg"},
    ".png": {"png"},
    ".tif": {"tiff"}, ".tiff": {"tiff"},
    ".xlsx": {"xlsx"}, ".xlsm": {"xlsx"},
    ".xls": {"xls"},
    ".csv": {"csv"}, ".tsv": {"csv"},
}
SUPPORTED_EXTENSIONS = sorted(EXT_SUBTYPES)
MAX_UNCOMPRESSED_BYTES = 500 * 1024 * 1024   # zip-bomb guard (gap G1)

_SUBTYPE_INFO = {
    "pdf": ("pdf", "application/pdf"),
    "png": ("image", "image/png"),
    "jpeg": ("image", "image/jpeg"),
    "tiff": ("image", "image/tiff"),
    "xlsx": ("spreadsheet", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "xls": ("spreadsheet", "application/vnd.ms-excel"),
    "csv": ("csv", "text/csv"),
}


@dataclass(frozen=True)
class Sniffed:
    kind: str                 # pdf | image | spreadsheet | csv
    subtype: str
    mime: str
    warnings: tuple[str, ...] = ()


def _looks_like_text(head: bytes) -> bool:
    if head.startswith((codecs.BOM_UTF8, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return True
    if b"\x00" in head:
        return False
    bad = sum(1 for b in head if b < 9 or 13 < b < 32)
    return bad / max(len(head), 1) < 0.02


def _detect_subtype(path: Path, head: bytes, ext: str) -> str:
    if b"%PDF-" in head[:1024]:
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head[:4] in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
        return "tiff"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        if not zipfile.is_zipfile(path):
            raise IngestionError("CORRUPT_FILE", "ZIP container is truncated or damaged")
        try:
            with zipfile.ZipFile(path) as z:
                names = set(z.namelist())
                if sum(info.file_size for info in z.infolist()) > MAX_UNCOMPRESSED_BYTES:
                    raise IngestionError("FILE_TOO_LARGE",
                                         "uncompressed workbook exceeds the safety limit")
        except zipfile.BadZipFile as e:
            raise IngestionError("CORRUPT_FILE", f"damaged ZIP container: {e}")
        if "xl/workbook.xml" in names:
            return "xlsx"
        raise IngestionError("UNSUPPORTED_TYPE", "ZIP-based file is not an Excel (.xlsx) workbook")
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "xls"           # OLE2 container; xlrd decides if it is really a workbook
    if _looks_like_text(head):
        if ext in (".csv", ".tsv"):
            return "csv"
        raise IngestionError("UNSUPPORTED_TYPE", f"plain-text file with extension '{ext or '(none)'}' is not supported")
    if ext in EXT_SUBTYPES:
        raise IngestionError("CORRUPT_FILE", f"content does not match a valid {ext} file")
    raise IngestionError("UNSUPPORTED_TYPE", f"unrecognized file type '{ext or '(none)'}'")


def sniff_file(path: str | Path, filename: str | None = None) -> Sniffed:
    path = Path(path)
    ext = Path(filename or path.name).suffix.lower()
    with open(path, "rb") as f:
        head = f.read(4096)
    if not head:
        raise IngestionError("EMPTY_FILE", "file is empty")

    subtype = _detect_subtype(path, head, ext)
    kind, mime = _SUBTYPE_INFO[subtype]
    warnings: list[str] = []
    allowed = EXT_SUBTYPES.get(ext)
    if allowed is not None and subtype not in allowed:
        warnings.append(f"EXTENSION_MISMATCH: extension is '{ext}' but content is {subtype}")
    return Sniffed(kind=kind, subtype=subtype, mime=mime, warnings=tuple(warnings))
