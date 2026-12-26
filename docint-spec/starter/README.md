# Document Intelligence System

AI-powered pipeline that ingests invoices, receipts, scans and spreadsheets, extracts structured
data, validates it, and makes it searchable. **Status: Day 1 of 5 — ingestion pipelines, database
schema and infrastructure are done.** Extraction, validation, API and UI follow (see Roadmap).

## Quick start

```bash
cp .env.example .env
docker compose up --build        # postgres(+pgvector), redis, api, worker
curl localhost:8000/health       # -> {"status":"ok","supported_extensions":[...]}
```

Run the ingestion pipeline directly on any file (no database needed):

```bash
cd backend
pip install -r requirements.txt   # needs the tesseract binary: apt install tesseract-ocr
python -m app.ingestion.cli invoice.pdf scan.png register.xlsx data.csv [--text] [--json]
pytest                            # 34 tests
```

## Stack and why

| Concern | Choice | Reason |
|---|---|---|
| API / workers | Python 3.11, FastAPI, Celery + Redis | OCR, pandas and LLM SDKs are Python-native; one runtime instead of Node + Python |
| PDF text | PyMuPDF | Fast text-layer extraction, page rendering for OCR, repairs damaged PDFs |
| OCR | Tesseract + OpenCV preprocessing | Free, runs in the container, per-word confidence |
| Spreadsheets | pandas + openpyxl / xlrd, stdlib `csv` + chardet | Multi-sheet, legacy `.xls`, encoding/delimiter detection |
| Database | PostgreSQL 16 + pgvector + pg_trgm | One store for metadata, JSONB results, full-text, fuzzy and semantic search |

## Ingestion design (`backend/app/ingestion/`)

`ingest_file(path)` is the single entry point. Every file becomes a list of `PageResult`
(a PDF page, an image frame, or a spreadsheet sheet) with `text`, `method`, OCR confidence,
a structured `table` for sheets, and per-page `warnings`.

- **Type detection by content, not extension** (`sniff.py`). A PNG renamed `.jpg` is processed
  with a warning; random bytes named `.pdf` are `CORRUPT_FILE`.
- **PDF** (`pdf.py`): text layer per page; OCR only when a page has no/sparse/garbled text or is
  an image with thin text. Mixed documents work page by page. Pages stream one at a time and
  `start_page`/`end_page` allow chunking and resuming from a checkpoint (1000-page files).
- **Images** (`image.py`, `ocr.py`): JPG/PNG/multi-frame TIFF. EXIF rotation, deskew
  (projection profile), upscaling of tiny images, and a second denoise + adaptive-threshold OCR
  pass when confidence is low. Truncated images are recovered with a warning.
- **Spreadsheets** (`spreadsheet.py`): all sheets of XLSX/XLS (hidden/empty sheets flagged),
  title rows above the header kept as `preface`, native types preserved. CSV/TSV: BOM/UTF-16/
  cp1252 detection, delimiter detection, ragged rows reported. CSV values stay strings so
  invoice numbers like `00123` survive.
- **Failure model**: a bad page or sheet never aborts the file (`method="failed"` + warning).
  The file only fails when nothing usable remains, with a stable error code:

| Code | Meaning | Retry helps? |
|---|---|---|
| `EMPTY_FILE`, `CORRUPT_FILE`, `ENCRYPTED_FILE`, `UNSUPPORTED_TYPE` | Problem is the file | No |
| `FILE_TOO_LARGE`, `TOO_MANY_PAGES`, `IMAGE_TOO_LARGE` | Limits in `.env` | No (raise limit) |
| `NO_CONTENT` | Blank / unreadable document | No |
| `OCR_UNAVAILABLE`, `OCR_FAILED`, `PARSE_FAILED`, `FILE_NOT_FOUND` | Engine/environment | Yes |

## Measured so far (synthetic documents, this sandbox, single process)

| Measurement | Result |
|---|---|
| 1000-page digital PDF, text layer | 0.8 s (~1300 pages/s) |
| Scanned PDF at 300 DPI, OCR | 0.50 s/page, mean confidence 94.8 (20 pages) → ~8 min per 1000 scanned pages per process |
| Test suite | 34 passed in ~6 s |

These are clean synthetic pages, **not** the labeled evaluation. Real accuracy / success-rate
figures come from the Day 5 evaluation on a labeled dataset.

## What was and wasn't verified

- Verified: all 34 tests; schema SQL applied on PostgreSQL 16 and the ORM models round-tripped
  (inserts, full-text search, trigram matching, cascade deletes).
- Not verified here: `docker compose up` (no Docker in the dev sandbox) and the pgvector parts of
  the migration (`vector(384)` column, HNSW index) because pgvector was not installable locally.
  Both run in the `pgvector/pgvector:pg16` image — please confirm on first `compose up`.

## Roadmap

| Day | Scope | Status |
|---|---|---|
| 1 | Repo, Compose, schema, ingestion for PDF/image/XLSX/XLS/CSV | Done |
| 2 | LLM extraction (evidence-checked, no invented values), validation rules | |
| 3 | REST API, Celery jobs + checkpointing, reprocessing, keyword + semantic search | |
| 4 | Next.js UI, PDF↔PDF and PDF↔Excel cross-verification | |
| 5 | Evaluation on labeled data, README finalization, diagrams, walkthrough video | |

See `docs/architecture.md` for diagrams and `docs/AI_USAGE.md` for AI-assistance disclosure.
