# 08 — Backend API Specification

Machine-readable contract: `schemas/openapi.yaml` (22 operations; generate the FastAPI route
stubs and the frontend TypeScript client from it, e.g. `openapi-typescript`). This file explains
behavior the schema cannot express.

Base path `/api/v1`. JSON everywhere except uploads (multipart) and page images (PNG).

## 1. Conventions

| Topic | Rule |
|---|---|
| IDs | UUID v4 |
| Amounts | decimal **strings**, never JSON numbers |
| Dates | `YYYY-MM-DD`; timestamps ISO-8601 UTC |
| Errors | `{"error":{"code","message","details"}}` with a stable `code` the UI can switch on; HTTP status follows the cause (400 bad input, 404, 409 state conflict, 412 version conflict, 413 too large, 422 validation, 503 dependency down) |
| Pagination | `limit` + `offset`; responses include `total` |
| Auth | none by default; if `API_KEY` env is set, require `X-API-Key` on everything except `/health*` |
| CORS | allow the frontend origin only (`CORS_ORIGINS`) |
| Idempotency | `POST /documents` is idempotent by file hash (see §2). Reprocess is idempotent while a job is already queued (returns the current status) |

## 2. Upload — `POST /documents`

Multipart field `files` (repeatable). For **each** file, independently:

1. Stream to disk under `UPLOAD_DIR/<uuid>/original` while computing SHA-256 and counting bytes;
   abort over `MAX_UPLOAD_MB` (`FILE_TOO_LARGE`). The client's filename is stored as metadata only.
2. Cheap synchronous checks only: non-empty, extension in the supported list, and
   `sniff_file` (reads 4 KB). Rejections: `EMPTY_FILE`, `UNSUPPORTED_TYPE`, `CORRUPT_FILE`.
3. If a document with the same SHA-256 exists and `allow_duplicate_file` is false →
   `outcome: duplicate`, `duplicate_of: <id>`, no new job.
4. Otherwise insert `documents(status=queued)`, enqueue `process_document(id)`.

Response `202`: `{batch_id, items:[{filename, outcome: accepted|duplicate|rejected, document_id, duplicate_of, error}]}`.
One bad file never fails the batch. **Never run OCR or an LLM call inside this request.**

Limits to configure: total request size at the reverse proxy; max files per request (e.g. 50).

## 3. Status — `GET /documents/{id}/status`

Cheap (one indexed read + one count); the UI polls it every 2 s for active documents only.
`progress` is an estimate (`02` §4). `retryable` tells the UI whether to show **Reprocess**
(derived from `error_code` ∈ `RETRYABLE_CODES`). `stage` is the latest `processing_history` stage.

## 4. Result — `GET /documents/{id}/result`

`409 NOT_FINISHED` while `queued`/`processing`. Otherwise returns the document, current invoices
(`superseded_at IS NULL`), each with `fields` provenance, `line_items`, `findings`; plus
`skipped_pages` and `failed_pages`. For a 1000-page document with hundreds of invoices, support
`?limit&offset` over invoices (add it when you build this; keep the response bounded).

## 5. Corrections — `PATCH /invoices/{id}`

- Requires `If-Match: <version>`; mismatch → `412 VERSION_CONFLICT` with the current invoice in
  `details` so the UI can show a diff.
- Only the keys in the body change. `null` is a legitimate value meaning "this value does not exist".
- Validate input **before** writing: amounts match `^-?\d+(\.\d+)?$`, date is a real date,
  currency is ISO 4217 → else `422` listing each bad field.
- In one transaction: update typed columns, write one `corrections` row per changed field
  (old/new as text), set `fields[x].source='user'`, `confidence=1.0`, recompute `norm_*`,
  `version += 1`, **re-run validation**, set `review_status` per `06` §6, update document status.
- Return the full updated invoice including the fresh findings. The UI should replace its state with
  this response, not patch it locally.
- Line items: when `line_items` is present it replaces the set; one `corrections` row per field
  with `field = "line_items"` and JSON old/new.
- `approve` fails with `409 UNRESOLVED_ERRORS` while any `error`-severity finding exists (fix the
  data or explain it: errors can only be cleared by correcting the data; only warnings can be
  acknowledged).

## 6. Reprocessing — `POST /documents/{id}/reprocess`

| Document state | Behavior |
|---|---|
| `failed` | re-queue from `from_stage` (default: the failed stage, else `extract_text`); `attempts += 1`; resume skips pages already stored |
| `queued` / `processing` | `409 ALREADY_RUNNING` (or return current status) |
| any other | `409 NOT_FAILED` unless `force=true`; with force, existing invoices are **superseded**, not deleted |
| non-retryable code (e.g. `CORRUPT_FILE`) | allowed (the user may have fixed the environment or wants to confirm) but the response includes `warning: "NON_RETRYABLE_ERROR"` |

## 7. Page images — `GET /documents/{id}/pages/{n}/image`

Renders the page with PyMuPDF (PDF) or Pillow (image frame) to PNG at `width`, cached on disk
(`UPLOAD_DIR/<id>/render/<n>_<width>.png`). Spreadsheets have no image; the UI shows the table
from `pages`. This powers the side-by-side review view.

## 8. Search — see `09_search_spec.md`

## 9. Background jobs

The API process only enqueues. Task names: `process_document`, `extract_text_chunk`, `segment`,
`extract_invoice`, `validate_invoice`, `embed_document`, `finalize_document`, `run_reconciliation`.
Each task: opens its own DB session, writes `processing_history` start/finish, is idempotent, and
never raises past the task boundary without setting document/job state.

## 10. API tests (pytest + FastAPI TestClient, real Postgres)

| Test | Asserts |
|---|---|
| upload 3 mixed files | 202, 3 accepted, 3 queued |
| upload one corrupt + two good | corrupt rejected, others accepted, batch not failed |
| same file twice | second is `duplicate` with `duplicate_of` |
| oversize | `FILE_TOO_LARGE`, nothing stored |
| status during/after job | progress monotonic non-decreasing, ends `processed`/`needs_review` |
| result before done | 409 `NOT_FINISHED` |
| PATCH happy path | value changed, correction row written, version+1, findings refreshed |
| PATCH stale version | 412 with current invoice |
| PATCH invalid amount | 422 naming the field, nothing written |
| approve with error finding | 409 |
| reprocess failed doc | queued, attempts+1, ends processed |
| reprocess processed doc without force | 409 |
| search filters | each filter narrows correctly; SQL-metacharacters in `q` are harmless |
| 404 / unknown id / malformed UUID | correct codes |
Run Celery in eager mode (`task_always_eager=True`) for API tests; test real broker behavior in one
smoke test under `docker compose`.
