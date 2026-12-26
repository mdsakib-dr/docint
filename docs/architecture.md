# Architecture

Rendered diagrams: [`images/architecture.svg`](images/architecture.svg) and [`images/db-schema.svg`](images/db-schema.svg).

## 1. Components

```mermaid
flowchart LR
    subgraph Client
        UI[Next.js App Router UI]
    end
    subgraph Backend
        API[FastAPI /api/v1]
        WI[Celery worker<br/>ingest queue]
        WL[Celery worker<br/>llm queue]
    end
    subgraph Stores
        PG[(PostgreSQL 16<br/>pgvector + pg_trgm)]
        RD[(Redis<br/>broker/results)]
        FS[(Upload volume)]
    end
    LLM[[Anthropic API<br/>tool-use JSON schema]]
    EMB[[Embedding model<br/>hashing or sentence-transformers]]
    HINT[[Offline heuristic<br/>extractor]]

    UI -->|REST + polling| API
    API --> PG
    API --> FS
    API -->|enqueue| RD
    RD --> WI
    RD --> WL
    WI --> FS
    WI --> PG
    WL --> PG
    WL --> LLM
    WL --> HINT
    WL --> EMB
```

Two queues separate CPU-bound ingestion (text layer, OCR, spreadsheets) from network-bound LLM and
embedding work. The Compose file runs one worker consuming `ingest,llm`; split it into two services
to scale independently.

## 2. Upload and processing pipeline

```mermaid
flowchart TD
    A[POST /documents] --> B[stream to disk + SHA-256 + size cap]
    B --> C[sniff real type from magic bytes]
    C -->|unsupported/corrupt/empty| R[per-file rejected; batch continues]
    C -->|duplicate SHA| D[return duplicate_of; no job]
    C --> E[insert documents(status=queued)]
    E --> F[enqueue process_document]
    F --> G[plan: set kind/mime/page count]
    G --> H[extract_text: chunked + resumable page upserts]
    H --> I[segment: group page text into invoices]
    I --> J[extract: one LLM call per segment + evidence check]
    J --> K[validate: rules + duplicates + review routing]
    K --> L[embed: invoice summaries + page chunks]
    L --> M[finalize: document status + processed_at]
    G -. fatal typed error .-> X[documents.status=failed + error_code]
```

Stage boundaries are deliberately separate: each writes a `processing_history` row with duration and
error code, and can be retried. Page upserts use `UNIQUE(document_id, page_no)`; a forced reprocess
sets `invoices.superseded_at` instead of deleting rows.

## 3. Document state machine

```mermaid
stateDiagram-v2
    [*] --> uploaded
    uploaded --> queued: enqueued
    queued --> processing: worker picks up
    processing --> processed: all invoices clean
    processing --> needs_review: any invoice flagged
    processing --> failed: fatal error
    failed --> queued: reprocess
    needs_review --> reviewed: every invoice approved/corrected
    processed --> reviewed: optional approve
    needs_review --> queued: forced reprocess
```

A document with a few failed pages is **not** `failed`; it completes with a review flag. Progress is
an estimate derived from `pages_done / page_count` and per-invoice completion.

## 4. Extraction and the evidence rule

```mermaid
flowchart LR
    P[Page text with === PAGE n ===] --> S[Segment]
    S --> L[LLM tool call<br/>record_invoice]
    L --> V[jsonschema validation]
    V --> E{Evidence found<br/>and value in quote?}
    E -->|yes| C[confidence = min(model, evidence)<br/>× ocr_factor × ambiguity_factor]
    E -->|no| N[value=null + rejected_value<br/>EVIDENCE_REJECTED]
    C --> DB[(invoices + line_items)]
    N --> DB
    DB --> R[Deterministic validation]
```

The LLM extracts; it never validates. Every non-null value needs a verbatim quote on the named page,
and the value must occur inside that quote after normalization (amounts compared as `Decimal`, dates
parsed, names normalized). Derived/calculated values are never auto-filled.

## 5. Validation and review routing

`validate(invoice)` is a pure `Invoice -> list[Finding]` function. Findings have a stable `rule`,
`severity` (`info|warning|error`), optional `field`, and a `context` with `expected/actual/delta` for
arithmetic. Validation is re-run synchronously after every `PATCH`, so the UI immediately sees the
new state. Acknowledged warnings survive re-validation by `(rule, field)`.

## 6. Data model (ER)

```mermaid
erDiagram
    documents ||--o{ document_pages : has
    documents ||--o{ invoices : contains
    documents ||--o{ processing_history : logs
    documents ||--o{ llm_calls : costs
    documents ||--o{ embeddings : indexed_by
    invoices ||--o{ line_items : has
    invoices ||--o{ validation_errors : flagged_by
    invoices ||--o{ corrections : audited_by
    invoices ||--o{ embeddings : summarized_by
    reconciliation_runs ||--o{ reconciliation_items : produces
    invoices ||--o{ reconciliation_items : left_right

    documents {
        uuid id PK
        text filename
        char sha256
        file_kind kind
        document_status status
        int page_count
        int pages_done
        text error_code
        int attempts
        uuid batch_id
    }
    document_pages {
        bigint id PK
        uuid document_id FK
        int page_no
        text text
        text method
        real ocr_confidence
        jsonb table_json
        tsvector text_tsv
    }
    invoices {
        uuid id PK
        uuid document_id FK
        text invoice_number
        date invoice_date
        numeric subtotal_tax_total
        char currency
        jsonb fields
        text norm_supplier
        text norm_number
        review_status review_status
        real min_confidence
        int version
        timestamptz superseded_at
    }
    line_items {
        bigint id PK
        uuid invoice_id FK
        numeric quantity_unit_price_amount
        int page_no
        text evidence
    }
    validation_errors {
        bigint id PK
        uuid invoice_id FK
        text rule
        severity severity
        jsonb context
        timestamptz acknowledged_at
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
    llm_calls {
        bigint id PK
        uuid document_id FK
        text model
        text prompt_version
        int input_tokens
        int output_tokens
        text outcome
    }
    embeddings {
        bigint id PK
        uuid document_id FK
        uuid invoice_id FK
        int page_no
        text chunk_text
        vector embedding
    }
    reconciliation_runs {
        uuid id PK
        text kind
        text status
        jsonb summary
    }
    reconciliation_items {
        bigint id PK
        uuid run_id FK
        uuid left_invoice_id FK
        uuid right_invoice_id FK
        text match_status
        jsonb diffs
    }
```

Money columns are `NUMERIC(18,4)`; embeddings are `vector(384)` with an HNSW cosine index; page text
has a generated `tsvector` and a trigram index.

## 7. Search

* **Keyword**: SQL filters + `text_tsv @@ websearch_to_tsquery('simple', q)` ranked by
  `ts_rank_cd`, with a trigram fuzzy fallback when full-text returns too few hits.
* **Semantic**: pgvector cosine distance; structured filters are applied in the same query.
* **Hybrid**: reciprocal rank fusion `Σ 1/(60 + rank)`, which needs no score calibration.

Snippets are HTML-escaped by the API; only the `<mark>` tags produced by `ts_headline` are allowed
through, so OCR content cannot inject markup into the UI.

## 8. Scaling and reliability

* PDFs are read one page at a time; `PDF_CHUNK_PAGES` controls chunk size. Resuming skips pages
  already stored. Memory stays bounded for ~1000-page files.
* `task_acks_late=True` + `worker_prefetch_multiplier=1` redeliver a task if a worker dies.
* Retryable ingestion codes (`OCR_UNAVAILABLE`, `OCR_FAILED`, `PARSE_FAILED`, `FILE_NOT_FOUND`)
  and retryable LLM codes (`LLM_TIMEOUT`, `LLM_RATE_LIMIT`, `LLM_5XX`) back off; permanent errors
  fail immediately.
* Duplicate detection takes a Postgres advisory lock on `hashtext(supplier|number)` to serialize
  racing uploads.
* `OMP_THREAD_LIMIT=1` prevents Tesseract from oversubscribing CPU under Celery concurrency.

## 9. Security

| Risk | Control |
|---|---|
| Prompt injection in documents | Document text is delimited data; schema-constrained output; evidence check; deterministic validation |
| Malicious uploads | Content-based type sniffing, size/page caps, decompression guards, UUID storage paths |
| Sensitive data | Third-party LLM use is opt-in via API key and documented; offline mode sends nothing; logs contain IDs/stage names, not text |
| Secrets | `.env` git-ignored; `.env.example` has empty keys |
| SQL injection | SQLAlchemy bound parameters; `websearch_to_tsquery` accepts user text safely |
| Unauthorized access | Optional `X-API-Key` on all non-health endpoints; CORS restricted to the UI origin |
