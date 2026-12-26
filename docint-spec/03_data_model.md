# 03 — Data Model

Source of truth is SQL: `migrations/001_init.sql` (built, ORM round-tripped) then
`migrations/002_extraction_recon.sql` (specified here, applied on top of 001 and tested). The
SQLAlchemy models in `starter/backend/app/db/models.py` mirror 001 only; **extend them with the 002
columns and tables** when starting Day 2.

## 1. Entity overview

```mermaid
erDiagram
    documents ||--o{ document_pages : has
    documents ||--o{ invoices : contains
    documents ||--o{ processing_history : logs
    documents ||--o{ llm_calls : "cost of"
    documents ||--o{ embeddings : indexed_by
    invoices ||--o{ line_items : has
    invoices ||--o{ validation_errors : flagged_by
    invoices ||--o{ corrections : edited_by
    invoices ||--o{ embeddings : indexed_by
    reconciliation_runs ||--o{ reconciliation_items : produces
    invoices ||--o{ reconciliation_items : "left/right"
```

## 2. Table purposes

| Table | One row per | Key columns | Notes |
|---|---|---|---|
| `documents` | uploaded file | `sha256`, `kind`, `status`, `page_count`, `error_code`, `attempts`, `batch_id` | `pages_done` is derived from `document_pages` on read; the column is a cached value only |
| `document_pages` | PDF page / image frame / sheet | `method` (`text_layer`/`ocr`/`table`/`failed`), `ocr_confidence`, `table_json`, `warnings`, `text_tsv` | `UNIQUE(document_id, page_no)` enables idempotent upsert |
| `invoices` | extracted invoice (or credit note/receipt) | typed amount columns + `fields` JSONB | One document can hold many; spreadsheets produce one per data row (`source_kind='spreadsheet_row'`) |
| `line_items` | invoice line | `quantity`, `unit_price`, `amount`, `page_no`, `evidence` | |
| `validation_errors` | rule violation | `rule`, `severity`, `field`, `context`, `acknowledged_*` | Regenerated on every validation run; acknowledgements survive by `(rule, field)` match |
| `corrections` | user edit | `field`, `old_value`, `new_value`, `corrected_by` | Append-only audit trail |
| `processing_history` | stage attempt | `stage`, `status`, `duration_ms`, `error_code`, `detail` | The timeline shown in the UI and used for latency metrics |
| `llm_calls` | LLM request | tokens, latency, `outcome`, `prompt_version` | Cost and reliability metrics |
| `embeddings` | searchable chunk | `vector(384)`, `invoice_id`, `page_no` | HNSW cosine index (001) |
| `reconciliation_runs` / `_items` | comparison / pair result | `match_status`, `diffs` | See `07` |

## 3. The `fields` JSONB contract

Typed columns hold the **current** value (what search, validation and the UI use). `fields` holds
the **provenance** of what the model produced:

```json
{
  "invoice_number": {"value": "INV-2024-0042", "confidence": 0.97, "page": 1,
                     "evidence": "Invoice No: INV-2024-0042", "evidence_ok": true,
                     "source": "llm"},
  "total":          {"value": "1100.00", "confidence": 0.95, "page": 1,
                     "evidence": "Total: 1100.00 USD", "evidence_ok": true, "source": "llm"},
  "tax":            {"value": null, "confidence": 0.0, "page": null, "evidence": null,
                     "evidence_ok": null, "source": "llm", "reason": "not_found"}
}
```

`source` is one of `llm`, `sheet_mapping`, `user`. When a user corrects a field, the typed column
changes, `fields[x].source` becomes `user`, `confidence` becomes `1.0`, and a `corrections` row is
written. The original model output stays in `corrections.old_value`.

## 4. Invariants (enforce in code and test)

1. `invoices.total` etc. are `NUMERIC(18,4)`; never convert through `float`.
2. `currency` is a 3-letter ISO 4217 code or `NULL`. Symbols (`$`, `€`) are **not** stored; an
   ambiguous symbol such as `$` yields `NULL` plus a `CURRENCY_AMBIGUOUS` warning unless the text
   disambiguates it.
3. Every non-null extracted field has `evidence_ok = true`; otherwise it is stored as `NULL` and
   the rejected value is kept in `fields[x].rejected_value` for debugging.
4. `invoices.version` increments by exactly 1 on each successful `PATCH`; `PATCH` requires the
   current version (`If-Match`) to avoid lost updates between two reviewers.
5. `norm_supplier` / `norm_number` are recomputed whenever supplier or number changes.
6. Deleting a document cascades to everything derived from it, **including** corrections. The API
   therefore asks for confirmation (`DELETE ... ?confirm=true`).
7. Queries for "current" invoices always filter `superseded_at IS NULL`.

## 5. Normalization functions (shared by validation, dedup, reconciliation, search)

| Function | Rule | Example |
|---|---|---|
| `norm_number(s)` | uppercase, remove everything except `A-Z0-9`, strip leading zeros **only if the whole value is numeric** | `inv-2024/0042` → `INV20240042`; `000123` → `123` |
| `norm_supplier(s)` | NFKC, lowercase, `&`→`and`, drop punctuation, drop trailing legal suffix (`ltd`, `limited`, `inc`, `llc`, `gmbh`, `sa`, `pty`, `co`, `corp`, `corporation`), collapse spaces | `Acme Trading Ltd.` → `acme trading` |
| `parse_amount(s, locale_hint)` | strip currency symbols/codes/spaces; detect decimal separator from the **last** separator and digit count; parentheses mean negative; reject if ambiguous (`1,234` could be 1.234 or 1234) and no locale hint → `AMOUNT_AMBIGUOUS` | `1.234,50` → `1234.50`; `(45.00)` → `-45.00` |
| `parse_date(s, day_first_hint)` | ISO first; otherwise try the hinted order; reject ambiguous `03/04/2024` without a hint → `DATE_AMBIGUOUS` | `15 Mar 2024` → `2024-03-15` |

Ambiguity is **not** resolved by guessing. It becomes a warning that routes the invoice to review.

## 6. Indexing summary

| Query | Index |
|---|---|
| Document list by status / recency | `ix_documents_status`, `ix_documents_uploaded_at` |
| Duplicate file by hash | `ix_documents_sha256` |
| Full-text over page text | GIN on `text_tsv` |
| Fuzzy text / substring | GIN `gin_trgm_ops` on `document_pages.text`, `invoices.supplier_name` |
| Duplicate invoice detection | partial `ix_invoices_dupkey (norm_supplier, norm_number)` |
| Review queue ordered by lowest confidence | partial `ix_invoices_review_queue` |
| Semantic search | HNSW on `embeddings.embedding` |

## 7. Migration process

Docker Compose mounts `backend/migrations` into `/docker-entrypoint-initdb.d`; Postgres runs the
files **only on first initialization of an empty volume**. After that, schema changes need either a
fresh volume (`docker compose down -v`) or a migration tool. Recommended: adopt Alembic from Day 2
with `001`/`002` as the baseline revision, and keep this folder only for first-boot. Do not rely on
the entrypoint mechanism for changes after Day 1.
