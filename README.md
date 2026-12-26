# Document Intelligence System

Upload finance documents (PDF, scanned images, Excel, CSV), extract structured invoices with an
LLM, validate them deterministically, route doubtful records to a human reviewer, and search
everything — keyword, fuzzy and semantic — through a REST API and a Next.js UI.

Built from the specification pack in `docint-spec/` (requirements → architecture → data model →
API contract → evaluation plan).

## Quick start

```bash
cp .env.example .env
docker compose up --build
```

| Service | URL |
|---|---|
| UI | http://localhost:3000 |
| API | http://localhost:8000/api/v1 |
| API docs (Swagger) | http://localhost:8000/docs |
| Health | http://localhost:8000/health |

First boot initialises PostgreSQL from `backend/migrations/001_init.sql` + `002_extraction_recon.sql`
(pgvector + pg_trgm). No LLM key is required: without `ANTHROPIC_API_KEY` the system uses a
deterministic offline extractor (see below), so the whole flow works air-gapped.

### Local backend (without Docker)

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
# needs a PostgreSQL with pgvector + the two migrations applied, and Tesseract for OCR
export DATABASE_URL=postgresql+psycopg://docint:docint@localhost:5432/docint
export UPLOAD_DIR=/tmp/docint-uploads TASK_ALWAYS_EAGER=true LLM_PROVIDER=heuristic
uvicorn app.main:app --reload        # API
celery -A app.worker.celery_app worker -Q ingest,llm --concurrency=2   # or run a worker
```

Run tests:

```bash
# inside Docker (includes OCR tests; needs the postgres service)
docker compose run --rm -T \
  -e DATABASE_URL=postgresql+psycopg://docint:docint@postgres:5432/docint_test \
  -e TASK_ALWAYS_EAGER=true -e LLM_PROVIDER=heuristic \
  api pytest -q

# or locally (OCR tests skip without tesseract; DB/API tests skip unless
# DATABASE_URL points at a database whose name contains "test", or DOCINT_TEST_DB=1)
cd backend && pytest -q

# frontend unit/component tests (Vitest + Testing Library)
cd frontend && npm test

# one browser flow; needs `docker compose up` plus `npx playwright install chromium`
npx playwright test
```

The recorded result of the backend suite is in [`docs/test-results.txt`](docs/test-results.txt)
(110 passed). The frontend has 18 component/client tests and a Playwright upload → review →
search flow (`frontend/e2e/`).

## Feature map (assignment tasks)

| Task | What is implemented |
|---|---|
| 1. Document processing | Multi-file upload; content-based type sniffing; digital-PDF text layer; scanned PDF/image OCR with deskew/denoise/retry; XLSX/XLS/CSV all sheets, header detection, encodings/delimiters; per-page failures never abort a file; typed error codes. |
| 2. AI extraction | Segment→LLM per invoice; schema-constrained output; evidence check rejects any value not literally in the source; spreadsheet deterministic column mapping (LLM only for unknown headers); multi-invoice PDFs and multi-row spreadsheets. |
| 3. Validation | ~30 deterministic rules (completeness, sanity, arithmetic, provenance), duplicate detection, review routing, PDF↔PDF / PDF↔Excel cross-verification. |
| 4. Backend API | 22 operations: upload, status, results, pages/images, history, reprocess, corrections with optimistic locking, approve/acknowledge, search, reconciliation, stats, health. |
| 5. Database & search | PostgreSQL metadata/pages/invoices/findings/history/LLM calls; keyword filters + Postgres full-text + trigram fuzzy; pgvector semantic; hybrid reciprocal-rank fusion. |
| 6. Frontend | Upload with per-file progress, document list with polling, three-pane review screen (source / invoices / fields+findings), inline scalar **and line-item** editing, keyboard shortcuts (`j/k`, `e`, `a`), review queue ordered by lowest confidence, shareable search URLs, reconciliation. |
| 7. Testing & evaluation | 110 backend tests, 18 frontend component/client tests and one Playwright flow; reproducible synthetic dataset generator; evaluation harness with accuracy, hallucination, abstention, line-item, review, calibration, latency and failure metrics. |

## Open-weight models, agents and other additions

- **Open-weight provider:** `LLM_PROVIDER=openai_compat|groq|ollama` + `LLM_BASE_URL` /
  `LLM_API_KEY` talks to Groq, Ollama, vLLM, llama.cpp or a fine-tuned adapter server.
- **Tool-calling agent:** `POST /api/v1/agent/query` (read-only search, invoice lookup, review
  queue, stats, cross-verification; max 5 steps, full `tool_trace`).
- **LlamaIndex / LangChain adapters:** `backend/app/search/frameworks.py`,
  `requirements-rag.txt`, see [`docs/RAG_FRAMEWORKS.md`](docs/RAG_FRAMEWORKS.md).
- **LoRA/QLoRA scaffold:** `backend/eval/finetune/` (dataset builder, trainer, adapter server),
  see [`docs/FINETUNING.md`](docs/FINETUNING.md) and
  [`docs/LORA_RUNBOOK.md`](docs/LORA_RUNBOOK.md).
- **Bangla document preprocessing:** `backend/app/ingestion/bn_normalize.py`, demo
  `python -m eval.bangla_demo`, see [`docs/BANGLA_DEMO.md`](docs/BANGLA_DEMO.md).
- **Production deployment:** `docker-compose.prod.yml`, `.env.prod.example`,
  [`docs/DEPLOY.md`](docs/DEPLOY.md) (Oracle Cloud Always Free + Ollama).

## Architecture

```
Next.js UI ──REST/polling──> FastAPI ──> PostgreSQL (pgvector + pg_trgm)
                                  │        ▲
                                  └─> Redis broker ──> Celery worker(s)
                                                │
                                          LLM API / offline extractor
```

Detailed Mermaid diagrams (components, pipeline, state machine, ER) are in
[`docs/architecture.md`](docs/architecture.md).

### Processing pipeline

`plan → extract_text (resumable, chunked) → segment → extract → validate → embed → finalize`

Every stage writes a `processing_history` row with duration and error code. Page writes are
upserts, invoices from a forced reprocess are *superseded* (never silently deleted), and resumes
skip pages already stored — so a crash at page 700 of 1000 does not redo pages 1–699.

## Configuration

All settings are environment variables consumed by `backend/app/config.py` (see `.env.example`).

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | postgres://docint:docint@postgres:5432/docint | PostgreSQL + pgvector |
| `REDIS_URL` | redis://redis:6379/0 | Celery broker/result backend |
| `UPLOAD_DIR` | /data/uploads | Uploaded files + rendered page cache |
| `LLM_PROVIDER` | auto | `auto` (Anthropic if key, else OpenAI-compatible if base URL, else heuristic), `anthropic`, `openai_compat`, `groq`, `ollama`, `heuristic` |
| `ANTHROPIC_API_KEY` | — | Enables real Claude extraction |
| `LLM_BASE_URL` / `LLM_API_KEY` | — | OpenAI-compatible endpoint (Groq, Ollama, vLLM, llama.cpp, fine-tuned adapter) |
| `LLM_MODEL` / `LLM_MODEL_ESCALATE` | haiku / sonnet | Small model + escalation model |
| `EMBEDDING_PROVIDER` | hashing | `hashing` (offline, deterministic) or `sentence` |
| `REVIEW_CONFIDENCE` | 0.75 | Below this a field/invoice goes to review |
| `MAX_UPLOAD_MB`, `MAX_PDF_PAGES`, `PDF_CHUNK_PAGES` | 200 / 5000 / 25 | Ingestion limits |
| `API_KEY` | empty | If set, all endpoints except `/health*` require `X-API-Key` |
| `CORS_ORIGINS` | http://localhost:3000 | Allowed browser origin |
| `TASK_ALWAYS_EAGER` | false | Run Celery tasks inline (tests/single-process demo) |

### LLM extraction — real vs offline

* **Anthropic** (`LLM_PROVIDER=anthropic`, key set): tool-use with
  `schemas/invoice_extraction.schema.json`, forced tool choice, `temperature=0`, one corrective
  retry on schema violation, exponential backoff on timeout/429/5xx, and one escalation call to the
  larger model for low-confidence or inconsistent results. Prompts live in `backend/app/prompts/`
  and the prompt version is stored on every invoice.
* **Heuristic** (default without a key): deterministic regex extractor that only returns values
  literally present in the text. It makes the product demoable and testable offline, and it is
  clearly reported as `heuristic-v1` in the evaluation report.

Either way, **the LLM never decides correctness**: the evidence check and all validation rules are
Python code.

## API overview

Base path `/api/v1`. Errors are `{"error":{"code","message","details"}}`. Amounts are decimal
strings; IDs are UUIDs.

| Method & path | Purpose |
|---|---|
| `POST /documents` | Upload files (multipart `files`, optional `allow_duplicate_file`) |
| `GET /documents` | List/filter/paginate documents |
| `GET/DELETE /documents/{id}` | Metadata / delete (`?confirm=true`) |
| `GET /documents/{id}/status` | Cheap polling: stage, progress, retryable |
| `GET /documents/{id}/result` | Current invoices + findings + failed pages |
| `GET /documents/{id}/pages[/{n}/image]` | Extracted text / rendered PNG |
| `GET /documents/{id}/history` | Processing timeline |
| `POST /documents/{id}/reprocess` | Re-queue failure, or `force=true` to supersede |
| `GET/PATCH /invoices/{id}` | Read / correct (`If-Match` version, audited) |
| `POST /invoices/{id}/approve` | Approve when no error findings remain |
| `POST /invoices/{id}/findings/{fid}/acknowledge` | Acknowledge a warning with a note |
| `GET /invoices/{id}/corrections` | Correction audit trail |
| `GET /search` | `mode=keyword\|semantic\|hybrid` + structured filters |
| `POST/GET /reconciliations[/{id}]` | Run / list / inspect cross-verification |
| `POST /agent/query` | Read-only tool-calling agent (search, invoice lookup, review queue, stats, compare); needs an OpenAI-compatible tool-calling model |
| `GET /stats`, `/health`, `/health/ready` | Dashboard counts, liveness, readiness |

The machine-readable contract is `docint-spec/schemas/openapi.yaml`; the FastAPI app's own
`/openapi.json` is generated from the same routes.

## Data model

`documents → document_pages`, `documents → invoices → line_items / validation_errors / corrections`,
plus `processing_history`, `llm_calls`, `embeddings`, `reconciliation_runs/_items`. Money is
`NUMERIC(18,4)` and is never routed through `float`. The `invoices.fields` JSONB stores per-field
provenance (`value`, `confidence`, `page`, `evidence`, `evidence_ok`, `source`), while typed columns
hold the current value used by search/validation/UI. Corrections append to an immutable audit trail
and bump the invoice version.

## Validation and review

Rules are grouped as completeness, value sanity, consistency and provenance/quality (e.g.
`MISSING_TOTAL`, `LINES_NE_SUBTOTAL`, `SUBTOTAL_TAX_NE_TOTAL`, `AMOUNT_PRECISION`,
`TAX_RATE_IMPLAUSIBLE`, `DUPLICATE_INVOICE_EXACT`, `EVIDENCE_REJECTED`, `LOW_CONFIDENCE_FIELD`).
Errors cannot be dismissed; warnings can be acknowledged with a note. An invoice needs review when
it has any error, any unacknowledged warning, or `min_confidence` below the threshold. Consistency
findings store `expected / actual / delta` so the UI can explain the arithmetic.

## Search

* **Keyword**: structured SQL filters, Postgres full-text (`simple` config, `websearch_to_tsquery`),
  trigram fuzzy fallback, HTML-escaped snippets with `<mark>`.
* **Semantic**: pgvector cosine distance over invoice-summary and page-chunk embeddings.
* **Hybrid** (default): reciprocal rank fusion — no score calibration needed; results carry
  `matched_by` so the UI shows *why* something matched.

The default embedder is a deterministic 384-dimension hashing model so search works offline. Set
`EMBEDDING_PROVIDER=sentence` to use a local sentence-transformers model; the dimension must remain
384 (schema `vector(384)`).

## Cross-verification

`POST /reconciliations` compares two sets of invoices (a spreadsheet becomes one invoice per data
row, so PDF↔Excel needs no special path). Matching is exact number → normalized number → fuzzy
composite with an ambiguity margin; field comparison covers numbers, dates, names, currency and line
items. A different currency is always reported, never converted. Summary includes counts per status
and `amount_at_risk` per currency.

## Evaluation

`docs/eval-report.md` is generated by the harness; never hand-written:

```bash
cd backend
python -m eval.run_eval --split test --out docs/eval-report.md
# dataset generator (reproducible seed):
python -m eval.gen.generate --out eval/dataset/test --count 20 --seed 7 --degraded
```

The committed report was produced with the **offline heuristic extractor** (no API key in the build
environment): 89.2% field exact-match on 120 labeled fields across 11 documents, 0% hallucination,
100% document success, line-item F1 57.8%, with the failures section showing the OCR penalty on
degraded scans. It is a starting measurement, not a claim about a real Claude run. Re-run it with a
key configured to evaluate the LLM path; the report records model, prompt version, commit, dataset
checksum, hardware and thresholds.

## Limitations and out of scope

* No authentication by default (optional single API key); no multi-tenancy.
* English OCR only (`OCR_LANGS=eng`); handwriting and non-Latin scripts are out of scope.
* Currency conversion, ERP integration and fraud detection are out of scope.
* One Celery worker service consumes both `ingest` and `llm` queues in Compose; split them for
  production scale.
* Migrations are applied by the Postgres entrypoint on first boot. After Day 1, recreate the volume
  or adopt Alembic (the SQL files are written to be baseline-friendly).
* The Playwright flow needs a running API/UI and a locally installed Chromium; it is not part of
  `npm test` (which is hermetic and uses mocked API calls).
* Scanned-table line-item accuracy depends on OCR layout; the report measures and exposes it.

## Privacy and security

Document text is sent to a third-party LLM only when an Anthropic key is configured (disclose this
to users). The offline heuristic sends nothing. Document content is treated as untrusted input:
values must pass the evidence check, output is schema-constrained, validation is code, and prompts
mark document text as data. Uploads are type-checked by content, size/page capped, and stored under
random UUID paths (never the client filename). Secrets live in `.env` (git-ignored); logs contain
IDs/stage names, not document text.

## Repository layout

```
docint/
├─ docker-compose.yml  .env.example  README.md
├─ backend/
│  ├─ app/             config, main, worker
│  │  ├─ api/          documents, invoices, search, reconcile, system, errors
│  │  ├─ db/           SQLAlchemy models + session
│  │  ├─ ingestion/    PDF/image/OCR/spreadsheet/CSV + type sniffing
│  │  ├─ extraction/   segmentation, evidence, LLM providers, sheet mapping
│  │  ├─ validation/   rules, duplicates, currency, review routing
│  │  ├─ reconcile/    matcher, field diff
│  │  ├─ search/       embeddings, keyword, semantic, hybrid
│  │  ├─ tasks/        Celery tasks + resumable pipeline
│  │  └─ prompts/      versioned runtime prompts + JSON schema
│  ├─ migrations/      001_init.sql, 002_extraction_recon.sql
│  ├─ tests/           unit, integration, api + synthetic fixtures
│  └─ eval/            generator, harness, metrics, report, datasets/results
├─ frontend/           Next.js App Router + Tailwind; tests/ (Vitest), e2e/ (Playwright)
├─ docs/               architecture, AI usage, eval report, test results
└─ docint-spec/        the original specification pack
```

## Documentation

* [`docs/architecture.md`](docs/architecture.md) — component, pipeline, state and ER diagrams
* [`docs/eval-report.md`](docs/eval-report.md) — measured evaluation
* [`docs/test-results.txt`](docs/test-results.txt) — test run
* [`docs/AI_USAGE.md`](docs/AI_USAGE.md) — AI-assistance disclosure and defects found
* [`docs/FINETUNING.md`](docs/FINETUNING.md) — LoRA/QLoRA scaffold + before/after evaluation
* [`docs/LORA_RUNBOOK.md`](docs/LORA_RUNBOOK.md) — step-by-step Colab/Kaggle run + report
* [`docs/RAG_FRAMEWORKS.md`](docs/RAG_FRAMEWORKS.md) — LlamaIndex / LangChain retriever adapters
* [`docs/BANGLA_DEMO.md`](docs/BANGLA_DEMO.md) — Bangla OCR/normalization demo
* [`docs/DEPLOY.md`](docs/DEPLOY.md) — Oracle Cloud Always Free deployment (prod compose)
* `backend/app/agents/` — tool-calling agent (prompt `app/prompts/agent_v1.md`)
* `backend/app/prompts/` — runtime prompts and the extraction JSON schema
