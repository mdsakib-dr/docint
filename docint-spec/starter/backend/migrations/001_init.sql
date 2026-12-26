-- Document Intelligence System: initial schema (PostgreSQL 16 + pgvector)
-- Runs automatically on first container start via /docker-entrypoint-initdb.d

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ---------------------------------------------------------------------------
-- Enums
-- ---------------------------------------------------------------------------
CREATE TYPE document_status AS ENUM (
    'uploaded', 'queued', 'processing', 'processed',
    'needs_review', 'failed', 'reviewed'
);
CREATE TYPE file_kind AS ENUM ('pdf', 'image', 'spreadsheet', 'csv', 'unknown');
CREATE TYPE review_status AS ENUM ('ok', 'needs_review', 'corrected', 'approved');
CREATE TYPE severity AS ENUM ('info', 'warning', 'error');
CREATE TYPE stage_status AS ENUM ('started', 'succeeded', 'failed', 'skipped');

-- ---------------------------------------------------------------------------
-- documents: one row per uploaded file
-- ---------------------------------------------------------------------------
CREATE TABLE documents (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    filename      TEXT        NOT NULL,
    storage_path  TEXT        NOT NULL,
    sha256        CHAR(64)    NOT NULL,
    size_bytes    BIGINT      NOT NULL,
    mime_type     TEXT,
    kind          file_kind   NOT NULL DEFAULT 'unknown',
    status        document_status NOT NULL DEFAULT 'uploaded',
    page_count    INTEGER,
    pages_done    INTEGER     NOT NULL DEFAULT 0,   -- progress / checkpoint
    error_code    TEXT,
    error_message TEXT,
    attempts      INTEGER     NOT NULL DEFAULT 0,
    uploaded_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at  TIMESTAMPTZ
);
CREATE INDEX ix_documents_sha256 ON documents (sha256);
CREATE INDEX ix_documents_status ON documents (status);
CREATE INDEX ix_documents_uploaded_at ON documents (uploaded_at DESC);

-- ---------------------------------------------------------------------------
-- document_pages: per page (PDF page / image frame / spreadsheet sheet)
-- ---------------------------------------------------------------------------
CREATE TABLE document_pages (
    id             BIGSERIAL PRIMARY KEY,
    document_id    UUID    NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no        INTEGER NOT NULL,              -- 1-based
    label          TEXT,                          -- sheet name for spreadsheets
    text           TEXT    NOT NULL DEFAULT '',
    method         TEXT    NOT NULL,              -- text_layer | ocr | table
    ocr_confidence REAL,                          -- 0..100, NULL if not OCR
    table_json     JSONB,                         -- normalized rows for sheets
    warnings       JSONB   NOT NULL DEFAULT '[]',
    text_tsv       TSVECTOR GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
    UNIQUE (document_id, page_no)
);
CREATE INDEX ix_pages_tsv ON document_pages USING GIN (text_tsv);
CREATE INDEX ix_pages_text_trgm ON document_pages USING GIN (text gin_trgm_ops);

-- ---------------------------------------------------------------------------
-- invoices: structured extraction result (Day 2 fills these)
-- ---------------------------------------------------------------------------
CREATE TABLE invoices (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id    UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_start     INTEGER,
    page_end       INTEGER,
    invoice_number TEXT,
    invoice_date   DATE,
    supplier_name  TEXT,
    customer_name  TEXT,
    subtotal       NUMERIC(18,4),
    tax            NUMERIC(18,4),
    total          NUMERIC(18,4),
    currency       CHAR(3),
    fields         JSONB NOT NULL DEFAULT '{}',   -- full {value,confidence,source_page,evidence}
    review_status  review_status NOT NULL DEFAULT 'ok',
    version        INTEGER NOT NULL DEFAULT 1,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_invoices_document ON invoices (document_id);
CREATE INDEX ix_invoices_number ON invoices (invoice_number);
CREATE INDEX ix_invoices_supplier_trgm ON invoices USING GIN (supplier_name gin_trgm_ops);
CREATE INDEX ix_invoices_date ON invoices (invoice_date);
CREATE INDEX ix_invoices_dedup ON invoices (lower(supplier_name), invoice_number);

CREATE TABLE line_items (
    id          BIGSERIAL PRIMARY KEY,
    invoice_id  UUID NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL,
    description TEXT,
    quantity    NUMERIC(18,4),
    unit_price  NUMERIC(18,4),
    amount      NUMERIC(18,4),
    tax_rate    NUMERIC(7,4)
);
CREATE INDEX ix_line_items_invoice ON line_items (invoice_id);

-- ---------------------------------------------------------------------------
-- validation, corrections, history
-- ---------------------------------------------------------------------------
CREATE TABLE validation_errors (
    id         BIGSERIAL PRIMARY KEY,
    invoice_id UUID NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    rule       TEXT NOT NULL,                     -- e.g. TOTAL_MISMATCH
    field      TEXT,
    severity   severity NOT NULL DEFAULT 'error',
    message    TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_validation_invoice ON validation_errors (invoice_id);

CREATE TABLE corrections (
    id         BIGSERIAL PRIMARY KEY,
    invoice_id UUID NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    field      TEXT NOT NULL,
    old_value  TEXT,
    new_value  TEXT,
    corrected_by TEXT NOT NULL DEFAULT 'user',
    corrected_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_corrections_invoice ON corrections (invoice_id);

CREATE TABLE processing_history (
    id          BIGSERIAL PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    attempt     INTEGER NOT NULL DEFAULT 1,
    stage       TEXT NOT NULL,                    -- sniff | extract_text | ocr | llm | validate | embed
    status      stage_status NOT NULL,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    duration_ms INTEGER,
    error_code  TEXT,
    detail      JSONB NOT NULL DEFAULT '{}'
);
CREATE INDEX ix_history_document ON processing_history (document_id, started_at);

-- ---------------------------------------------------------------------------
-- embeddings for semantic search (dimension set for Day 3; adjust with model)
-- ---------------------------------------------------------------------------
CREATE TABLE embeddings (
    id          BIGSERIAL PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    invoice_id  UUID REFERENCES invoices(id) ON DELETE CASCADE,
    page_no     INTEGER,
    chunk_text  TEXT NOT NULL,
    embedding   vector(384) NOT NULL
);
CREATE INDEX ix_embeddings_hnsw ON embeddings USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ix_embeddings_document ON embeddings (document_id);
