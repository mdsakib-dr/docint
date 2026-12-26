# Architecture

## Processing flow

```mermaid
flowchart TD
    U[Upload: PDF / JPG / PNG / TIFF / XLSX / XLS / CSV] --> H[SHA-256 hash + size checks]
    H --> S[Sniff real type from content]
    S -->|corrupt / unsupported / empty| E[Typed error code -> documents.error_code]
    S --> Q[(Redis queue)]
    Q --> W[Celery worker]
    W --> P{kind}
    P -->|PDF| PDF[Per page: text layer?]
    PDF -->|yes| T[PyMuPDF text]
    PDF -->|no / sparse| O[Render 300 DPI -> preprocess -> Tesseract]
    P -->|Image / TIFF| IMG[Frames -> deskew/denoise -> Tesseract]
    P -->|XLSX / XLS / CSV| X[Per sheet: header detection -> table + text]
    T --> R[(document_pages)]
    O --> R
    IMG --> R
    X --> R
    R --> L[Day 2: LLM extraction, evidence check]
    L --> V[Day 2: deterministic validation]
    V --> D[(invoices, line_items, validation_errors)]
    D --> EM[Day 3: embeddings -> pgvector]
    D --> UI[Day 3-4: REST API + Next.js UI]
```

Components implemented in Day 1 are the sniff, PDF/image/spreadsheet branches and `document_pages`.

## Database schema

```mermaid
erDiagram
    documents ||--o{ document_pages : has
    documents ||--o{ invoices : contains
    documents ||--o{ processing_history : logs
    documents ||--o{ embeddings : indexed_by
    invoices ||--o{ line_items : has
    invoices ||--o{ validation_errors : flagged_by
    invoices ||--o{ corrections : edited_by
    invoices ||--o{ embeddings : indexed_by

    documents {
        uuid id PK
        text filename
        char sha256
        file_kind kind
        document_status status
        int page_count
        int pages_done "checkpoint"
        text error_code
        int attempts
    }
    document_pages {
        bigint id PK
        uuid document_id FK
        int page_no
        text label "sheet name"
        text text
        text method "text_layer|ocr|table"
        real ocr_confidence
        jsonb table_json
        jsonb warnings
        tsvector text_tsv "generated"
    }
    invoices {
        uuid id PK
        uuid document_id FK
        text invoice_number
        date invoice_date
        text supplier_name
        text customer_name
        numeric subtotal
        numeric tax
        numeric total
        char currency
        jsonb fields "value, confidence, evidence"
        review_status review_status
        int version
    }
    line_items {
        bigint id PK
        uuid invoice_id FK
        text description
        numeric quantity
        numeric unit_price
        numeric amount
    }
    validation_errors {
        bigint id PK
        uuid invoice_id FK
        text rule
        severity severity
        text message
    }
    corrections {
        bigint id PK
        uuid invoice_id FK
        text field
        text old_value
        text new_value
        text corrected_by
    }
    processing_history {
        bigint id PK
        uuid document_id FK
        int attempt
        text stage
        stage_status status
        int duration_ms
        text error_code
    }
    embeddings {
        bigint id PK
        uuid document_id FK
        uuid invoice_id FK
        text chunk_text
        vector embedding "384 dims, HNSW"
    }
```

Source of truth: `backend/migrations/001_init.sql` (applied automatically on first Postgres start).
`backend/app/db/models.py` mirrors it.

## Design decisions

- **Money is `NUMERIC`**, never float; validation will use `Decimal` with a currency-aware tolerance.
- **`invoices.fields` keeps `{value, confidence, source_page, evidence}`** per field so extracted
  values can be traced to source text; typed columns hold the current (possibly corrected) values.
- **`corrections` is append-only** and `invoices.version` increments, giving a full audit trail.
- **`processing_history` has one row per stage per attempt**, which makes reprocessing safe and
  failures diagnosable. `documents.pages_done` is the checkpoint for resuming long PDFs.
- **Keyword search**: generated `tsvector` (GIN) + `pg_trgm` for fuzzy supplier/number matching.
  **Semantic search**: pgvector HNSW index; embedding dimension (384) must match the model chosen on Day 3.
