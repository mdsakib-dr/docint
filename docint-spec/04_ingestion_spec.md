# 04 — Ingestion Specification (built on Day 1)

Code: `starter/backend/app/ingestion/`. Tests: `starter/backend/tests/` (34 pass).
Entry point: `ingest_file(path, original_name=None, settings=None, on_page=None, start_page=1, end_page=None) -> IngestResult`.

## 1. Contract

Input: a file path. Output: `IngestResult` with `kind`, `subtype`, `mime_type`, `page_count`, `pages`,
`warnings`. Each `PageResult` has `page_no`, `text`, `method` (`text_layer` | `ocr` | `table` |
`failed`), `label` (sheet name), `ocr_confidence` (0–100), `table` (spreadsheets), `warnings`.

Guarantees:

1. A bad page/sheet never aborts the file; it returns `method="failed"` with a coded warning.
2. The file raises `IngestionError(code, message)` only when nothing usable remains.
3. File type comes from content (magic bytes), not extension. A mismatch is a warning.
4. `on_page(page, total)` is called after each page so a worker can persist progress.
5. For PDFs, `start_page`/`end_page` process a range (chunking / resume).

## 2. Error codes

| Code | Cause | Retry helps? |
|---|---|---|
| `EMPTY_FILE` | 0 bytes | No |
| `FILE_TOO_LARGE` | over `MAX_UPLOAD_MB` | No |
| `UNSUPPORTED_TYPE` | unknown content, non-Excel ZIP, plain text without CSV extension | No |
| `CORRUPT_FILE` | unreadable container/stream | No |
| `ENCRYPTED_FILE` | password-protected PDF/workbook | No |
| `TOO_MANY_PAGES` | over `MAX_PDF_PAGES` | No |
| `IMAGE_TOO_LARGE` | decompression-bomb guard | No |
| `NO_CONTENT` | every page empty (blank scan) | No |
| `OCR_UNAVAILABLE` | Tesseract binary missing | Yes (after fix) |
| `OCR_FAILED` | engine error / timeout | Yes |
| `PARSE_FAILED` | spreadsheet parse error | Yes |
| `FILE_NOT_FOUND` | storage path missing | Yes |

Page-level warnings use the same codes plus: `SPARSE_TEXT_LAYER`, `GARBLED_TEXT_LAYER`,
`IMAGE_PAGE_WITH_THIN_TEXT`, `OCR_EMPTY_USED_TEXT_LAYER`, `LOW_RESOLUTION`, `LOW_OCR_CONFIDENCE`,
`OCR_RETRY_BINARIZED`, `NO_TEXT_DETECTED`, `IMAGE_TRUNCATED`, `PDF_REPAIRED`, `HIDDEN_SHEET`,
`EMPTY_SHEET`, `HEADER_NOT_DETECTED`, `TABLE_TRUNCATED`, `TEXT_TRUNCATED`, `ENCODING_GUESSED`,
`ENCODING_FALLBACK_CP1252`, `RAGGED_ROWS`, `CSV_PARSE_ERROR_PARTIAL`, `EXTENSION_MISMATCH`.

## 3. PDF algorithm (`pdf.py`)

Per page: read text layer → decide if OCR is needed → OCR if so.

OCR is needed when any of: fewer than `MIN_TEXT_CHARS_PER_PAGE` characters; more than 20 % garbled
characters; fewer than 200 characters while images cover > 60 % of the page (a scanned page with a
tiny invisible/stamped text layer). The page is rendered at `OCR_DPI` (pixel cap 40 M to protect
memory). If OCR returns nothing but a text layer exists, the text layer is kept.

## 4. Image / OCR algorithm (`image.py`, `ocr.py`)

EXIF-rotate → flatten alpha onto white → grayscale → upscale if the long side < 1200 px (max ×3) →
deskew (projection-profile search over ±10°, refined to 0.2°) → Tesseract (`image_to_data`, 120 s
timeout) → if mean confidence < 60, denoise + adaptive threshold and OCR again, keep the result
with more confident words. Output is reassembled into lines grouped by block with blank lines
between blocks.

TIFF: every frame is a page. Truncated images are recovered with `IMAGE_TRUNCATED`.

## 5. Spreadsheet algorithm (`spreadsheet.py`)

- XLSX via openpyxl, XLS via xlrd, both through `pandas.ExcelFile`; read with `header=None, dtype=object`
  so nothing is coerced.
- Rows/columns that are entirely empty are dropped; trailing empty columns trimmed.
- **Header detection**: first of the first 10 rows where ≥ 60 % of cells are filled and ≥ 70 % of
  those are non-numeric text. Rows above it are `preface` (titles, company name, period).
  No header → generated `col_N` names + `HEADER_NOT_DETECTED`.
- Duplicate header names become `name`, `name_2`, …
- Dates → ISO strings; numbers stay numbers; CSV values stay strings (`00123` survives).
- Each sheet yields `text` (pipe-separated, capped at 20 000 rows) **and** `table`
  (`header`, `rows` capped at 100 000, `preface`, `n_rows`). Extraction uses `table`; search uses `text`.
- CSV: BOM → UTF-8 → UTF-16 → UTF-8 strict → chardet (≥ 50 % confidence) → cp1252 fallback;
  delimiter by consistency of per-line counts over the first 50 lines among `, ; \t |`.

## 6. Measured on Day 1 (clean synthetic pages, single process)

| What | Result |
|---|---|
| 1000-page digital PDF | 0.8 s |
| Scanned PDF at 300 DPI | 0.50 s/page, mean OCR confidence 94.8 (20 pages) |
| Tests | 34 passed |

These are **not** accuracy results. Real scans, stamps, tables and skewed photos will do worse;
the Day 5 evaluation must say how much.

## 7. Known gaps — fix or document (do these before Day 3 ends)

| # | Gap | Why it matters | Suggested fix |
|---|---|---|---|
| G1 | XLSX is a ZIP; no cap on uncompressed size | zip-bomb DoS | sum `ZipInfo.file_size` before opening; reject over a limit (`CORRUPT_FILE` or new `FILE_TOO_LARGE`) |
| G2 | Password-protected `.xlsx` starts with an OLE header, so it is sniffed as `.xls` and likely fails as `CORRUPT_FILE`, not `ENCRYPTED_FILE` | wrong error message to the user | in the `xls` branch, check for the `EncryptedPackage` stream (olefile) and raise `ENCRYPTED_FILE` — **write a test first; this is unverified** |
| G3 | Formula cells in `.xlsx` that were never opened in Excel have no cached value → read as empty | silent missing totals | open once with `data_only=False` to detect formulas without cached values and add `FORMULA_NO_CACHED_VALUE` warning |
| G4 | Merged cells appear as a value in the first cell and blanks elsewhere | header/row misparse | forward-fill merged ranges (openpyxl `merged_cells`) for header rows only |
| G5 | Tesseract multithreading oversubscribes CPUs under Celery concurrency | slower, not faster | set `OMP_THREAD_LIMIT=1` in the worker environment |
| G6 | No table-structure recognition for scanned invoices | line items may be read column-misaligned | `psm 6`/`4` experiments; if line-item accuracy is poor in eval, add a layout step or use cloud OCR for tables |
| G7 | OCR language fixed to `eng` | non-English invoices fail silently | add languages via `OCR_LANGS=eng+deu` and install packs in the Dockerfile |
| G8 | `fitz` import deprecated | warnings only | already switched to `import pymupdf` |
| G9 | The Day 1 tests ran on whatever versions the dev sandbox had (Python 3.13, pandas 3.0, numpy 2.5, OpenCV 5.0), **not** on the versions pinned in `requirements.txt` (pandas 2.2, numpy<2, OpenCV 4.10) or the Docker image's Python 3.11. The pinned set is untested | the container may behave differently or fail to resolve | on your machine run `docker compose build` then `docker compose run --rm api pytest`; fix pins until green; commit a lock file |
