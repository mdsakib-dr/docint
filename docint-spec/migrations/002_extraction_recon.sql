-- 002_extraction_recon.sql — additions specified in 03_data_model.md
-- Apply after 001_init.sql. Contains no pgvector objects (those are in 001).

BEGIN;

-- ---------------------------------------------------------------------------
-- documents: group files uploaded together
-- ---------------------------------------------------------------------------
ALTER TABLE documents ADD COLUMN batch_id UUID;
CREATE INDEX ix_documents_batch ON documents (batch_id);

-- ---------------------------------------------------------------------------
-- invoices: provenance, optional amounts, normalized keys for duplicate detection
-- ---------------------------------------------------------------------------
ALTER TABLE invoices
    ADD COLUMN document_type  TEXT NOT NULL DEFAULT 'invoice'
        CHECK (document_type IN ('invoice','credit_note','receipt','other')),
    ADD COLUMN source_kind    TEXT NOT NULL DEFAULT 'document'
        CHECK (source_kind IN ('document','spreadsheet_row')),
    ADD COLUMN source_ref     JSONB,                 -- {"sheet":"Invoices","row":14} for spreadsheet rows
    ADD COLUMN discount       NUMERIC(18,4),
    ADD COLUMN shipping       NUMERIC(18,4),
    ADD COLUMN norm_supplier  TEXT,                  -- computed in app: lowercase, no punctuation/legal suffix
    ADD COLUMN norm_number    TEXT,                  -- computed in app: uppercase, alphanumerics only
    ADD COLUMN extraction_model TEXT,
    ADD COLUMN prompt_version TEXT,
    ADD COLUMN min_confidence REAL,                  -- lowest field confidence, for sorting the review queue
    ADD COLUMN superseded_at  TIMESTAMPTZ;           -- set when a forced reprocess replaces this row

CREATE INDEX ix_invoices_dupkey ON invoices (norm_supplier, norm_number)
    WHERE superseded_at IS NULL;
CREATE INDEX ix_invoices_review_queue ON invoices (review_status, min_confidence)
    WHERE superseded_at IS NULL;

-- ---------------------------------------------------------------------------
-- line_items: row-level provenance
-- ---------------------------------------------------------------------------
ALTER TABLE line_items
    ADD COLUMN page_no  INTEGER,
    ADD COLUMN evidence TEXT;

-- ---------------------------------------------------------------------------
-- validation_errors: let a reviewer acknowledge a warning with a note
-- ---------------------------------------------------------------------------
ALTER TABLE validation_errors
    ADD COLUMN acknowledged_at TIMESTAMPTZ,
    ADD COLUMN acknowledged_by TEXT,
    ADD COLUMN note            TEXT,
    ADD COLUMN context         JSONB NOT NULL DEFAULT '{}';   -- e.g. {"expected":"1100.00","actual":"1110.00"}

-- ---------------------------------------------------------------------------
-- llm_calls: cost / latency / reliability tracking, read by the eval harness
-- ---------------------------------------------------------------------------
CREATE TABLE llm_calls (
    id            BIGSERIAL PRIMARY KEY,
    document_id   UUID REFERENCES documents(id) ON DELETE CASCADE,
    invoice_id    UUID REFERENCES invoices(id) ON DELETE SET NULL,
    purpose       TEXT NOT NULL CHECK (purpose IN ('extract','header_map','segment','query_parse')),
    model         TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    input_tokens  INTEGER,
    output_tokens INTEGER,
    latency_ms    INTEGER,
    outcome       TEXT NOT NULL CHECK (outcome IN ('ok','schema_invalid','timeout','rate_limited','error')),
    attempt       INTEGER NOT NULL DEFAULT 1,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_llm_calls_document ON llm_calls (document_id);
CREATE INDEX ix_llm_calls_created ON llm_calls (created_at);

-- ---------------------------------------------------------------------------
-- reconciliation (PDF<->PDF, PDF<->Excel)
-- ---------------------------------------------------------------------------
CREATE TABLE reconciliation_runs (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kind        TEXT NOT NULL CHECK (kind IN ('pdf_pdf','pdf_excel')),
    left_scope  JSONB NOT NULL,            -- {"document_ids":[...]}
    right_scope JSONB NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed')),
    summary     JSONB NOT NULL DEFAULT '{}',   -- counts per match_status
    error       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ
);

CREATE TABLE reconciliation_items (
    id           BIGSERIAL PRIMARY KEY,
    run_id       UUID NOT NULL REFERENCES reconciliation_runs(id) ON DELETE CASCADE,
    left_invoice_id  UUID REFERENCES invoices(id) ON DELETE SET NULL,
    right_invoice_id UUID REFERENCES invoices(id) ON DELETE SET NULL,
    match_status TEXT NOT NULL CHECK (match_status IN
                   ('matched','mismatch','missing_in_right','missing_in_left','ambiguous')),
    match_method TEXT CHECK (match_method IN ('exact_number','normalized_number','fuzzy_composite')),
    score        REAL,
    diffs        JSONB NOT NULL DEFAULT '[]',  -- [{"field":"total","left":"1100.00","right":"1010.00","delta":"90.00"}]
    resolved_at  TIMESTAMPTZ,
    resolved_by  TEXT,
    note         TEXT
);
CREATE INDEX ix_recon_items_run ON reconciliation_items (run_id, match_status);

COMMIT;
