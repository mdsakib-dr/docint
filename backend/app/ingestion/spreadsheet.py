"""Spreadsheet ingestion: XLSX / XLS (multi-sheet) and CSV/TSV (encoding + delimiter detection).

Every sheet becomes one PageResult with:
  - `text`:  readable pipe-separated rendering (for search / LLM extraction)
  - `table`: {"header", "rows", "preface", "n_rows"} (for deterministic PDF<->Excel reconciliation)
Values are kept as native types (numbers stay numbers); CSV values stay strings so that
invoice numbers like "00123" are never mangled.
"""
from __future__ import annotations

import codecs
import csv
import io
import logging
import math
import re
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import chardet
import pandas as pd

from app.config import Settings
from app.ingestion.errors import IngestionError
from app.ingestion.types import PageResult

log = logging.getLogger(__name__)

MAX_TABLE_ROWS = 100_000      # rows kept in table_json per sheet
MAX_TEXT_ROWS = 20_000        # rows rendered into searchable text per sheet
_NUMERIC = re.compile(r"^[\s$€£¥]*[-+(]?\d[\d.,\s]*[)%]?\s*$")


# --------------------------------------------------------------------------- value helpers
def _jsonable(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, str):
        v = v.strip()
        return v or None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, (pd.Timestamp, datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    if hasattr(v, "item"):          # numpy scalar
        v = v.item()
    if isinstance(v, (bool, int, float)):
        return v
    return str(v)


def _fmt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return str(int(v))
    return str(v)


def _clean_rows(rows: list[list[Any]]) -> list[list[Any]]:
    cleaned = [[_jsonable(v) for v in r] for r in rows]
    cleaned = [r for r in cleaned if any(v is not None for v in r)]
    if not cleaned:
        return []
    last = max(i for r in cleaned for i, v in enumerate(r) if v is not None)
    width = last + 1
    return [(r + [None] * (width - len(r)))[:width] for r in cleaned]


def _trim_trailing_none(row: list[Any]) -> list[Any]:
    end = len(row)
    while end and row[end - 1] is None:
        end -= 1
    return row[:end]


def _is_text(v: Any) -> bool:
    return isinstance(v, str) and not _NUMERIC.match(v)


def _detect_header(rows: list[list[Any]]) -> int | None:
    width = len(rows[0])
    need = max(min(2, width), math.ceil(0.6 * width))
    for idx, r in enumerate(rows[:10]):
        filled = [v for v in r if v is not None]
        if len(filled) >= need and sum(_is_text(v) for v in filled) / len(filled) >= 0.7:
            return idx
    return None


def _dedupe(names: list[str]) -> list[str]:
    seen: Counter = Counter()
    out = []
    for n in names:
        seen[n] += 1
        out.append(n if seen[n] == 1 else f"{n}_{seen[n]}")
    return out


def _rows_to_page(page_no: int, name: str | None, rows: list[list[Any]], warnings: list[str]) -> PageResult:
    rows = _clean_rows(rows)
    if not rows:
        return PageResult(page_no, "", "table", label=name,
                          table={"header": [], "rows": [], "preface": [], "n_rows": 0},
                          warnings=warnings + ["EMPTY_SHEET"])

    h = _detect_header(rows)
    if h is None:
        header = [f"col_{i + 1}" for i in range(len(rows[0]))]
        preface, body = [], rows
        warnings.append("HEADER_NOT_DETECTED")
    else:
        header = _dedupe([str(v) if v is not None else f"col_{i + 1}" for i, v in enumerate(rows[h])])
        preface = [_trim_trailing_none(r) for r in rows[:h]]
        body = rows[h + 1:]

    n_rows = len(body)
    if n_rows > MAX_TABLE_ROWS:
        warnings.append(f"TABLE_TRUNCATED: kept {MAX_TABLE_ROWS} of {n_rows} rows")
    table = {"header": header, "rows": body[:MAX_TABLE_ROWS], "preface": preface, "n_rows": n_rows}

    lines = [f"[Sheet: {name}]"] if name else []
    lines += [" | ".join(_fmt(v) for v in r).strip(" |") for r in preface]
    lines.append(" | ".join(header))
    lines += [" | ".join(_fmt(v) for v in r) for r in body[:MAX_TEXT_ROWS]]
    if n_rows > MAX_TEXT_ROWS:
        warnings.append(f"TEXT_TRUNCATED: searchable text holds first {MAX_TEXT_ROWS} of {n_rows} rows")
    return PageResult(page_no, "\n".join(lines), "table", label=name, table=table, warnings=warnings)


# --------------------------------------------------------------------------- Excel
def _sheet_hidden(xl: pd.ExcelFile, name: str, subtype: str) -> bool:
    try:
        if subtype == "xlsx":
            return xl.book[name].sheet_state != "visible"
        return xl.book.sheet_by_name(name).visibility != 0
    except Exception:
        return False


def ingest_excel(path, subtype: str, settings: Settings,
                 on_page: Callable[[PageResult, int], None] | None = None) -> tuple[int, list[PageResult], list[str]]:
    engine = "xlrd" if subtype == "xls" else "openpyxl"
    try:
        xl = pd.ExcelFile(path, engine=engine)
    except Exception as e:
        msg = str(e)
        if "encrypt" in msg.lower() or "password" in msg.lower():
            raise IngestionError("ENCRYPTED_FILE", "workbook is password protected")
        raise IngestionError("CORRUPT_FILE", f"cannot open {subtype} workbook: {type(e).__name__}: {msg[:200]}")

    names = list(xl.sheet_names)
    if not names:
        raise IngestionError("CORRUPT_FILE", "workbook contains no sheets")

    pages: list[PageResult] = []
    try:
        for i, name in enumerate(names, start=1):
            warnings: list[str] = []
            if _sheet_hidden(xl, name, subtype):
                warnings.append("HIDDEN_SHEET")
            try:
                df = xl.parse(sheet_name=name, header=None, dtype=object)
                page = _rows_to_page(i, name, df.values.tolist(), warnings)
            except Exception as e:
                log.warning("sheet %r failed: %s", name, e)
                page = PageResult(i, "", "failed", label=name,
                                  warnings=warnings + [f"PARSE_FAILED: {type(e).__name__}: {str(e)[:200]}"])
            pages.append(page)
            if on_page:
                on_page(page, len(names))
    finally:
        xl.close()
    return len(names), pages, []


# --------------------------------------------------------------------------- CSV
def _decode(data: bytes) -> tuple[str, list[str]]:
    warnings: list[str] = []
    if data.startswith(codecs.BOM_UTF8):
        return data.decode("utf-8-sig"), warnings
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16"), warnings
    try:
        return data.decode("utf-8"), warnings
    except UnicodeDecodeError:
        pass
    guess = chardet.detect(data[:200_000])
    enc, conf = guess.get("encoding"), guess.get("confidence") or 0
    if enc and conf >= 0.5:
        try:
            text = data.decode(enc)
            warnings.append(f"ENCODING_GUESSED: {enc} ({conf:.0%} confidence)")
            return text, warnings
        except (UnicodeDecodeError, LookupError):
            pass
    warnings.append("ENCODING_FALLBACK_CP1252: some characters may be wrong")
    return data.decode("cp1252", errors="replace"), warnings


def _detect_delimiter(text: str) -> str:
    lines = [ln for ln in text.splitlines()[:50] if ln.strip()]
    best, best_score = ",", 0
    for d in (",", ";", "\t", "|"):
        counts = [ln.count(d) for ln in lines]
        if not counts:
            continue
        mode, freq = Counter(counts).most_common(1)[0]
        if mode == 0:
            continue
        score = freq * mode
        if score > best_score:
            best, best_score = d, score
    return best


def ingest_csv(path, settings: Settings,
               on_page: Callable[[PageResult, int], None] | None = None) -> tuple[int, list[PageResult], list[str]]:
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise IngestionError("FILE_NOT_FOUND", str(e))

    text, warnings = _decode(data)
    delim = _detect_delimiter(text)
    csv.field_size_limit(10_000_000)
    rows: list[list[str]] = []
    try:
        for r in csv.reader(io.StringIO(text.replace("\x00", "")), delimiter=delim):
            rows.append(r)
    except csv.Error as e:
        warnings.append(f"CSV_PARSE_ERROR_PARTIAL: stopped at row {len(rows) + 1}: {e}")

    widths = Counter(len(r) for r in rows if any(c.strip() for c in r))
    if widths:
        modal = widths.most_common(1)[0][0]
        ragged = sum(c for w, c in widths.items() if w != modal)
        if ragged:
            warnings.append(f"RAGGED_ROWS: {ragged} rows differ from the usual width of {modal} columns")

    page = _rows_to_page(1, None, rows, list(warnings))
    if on_page:
        on_page(page, 1)
    return 1, [page], []
