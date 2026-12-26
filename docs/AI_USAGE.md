# AI-assisted development disclosure

## Tools

- An AI coding assistant (opencode running the `deepseek-flash` model) was used to scaffold, write
  and refactor code, tests, the Next.js UI and documentation in this repository.
- The specification pack in `docint-spec/` was provided as the source of truth.

## What the AI generated

- The FastAPI application, SQLAlchemy models, Celery tasks and resumable pipeline.
- Normalization, segmentation, evidence checking, LLM provider abstraction, spreadsheet mapping.
- Deterministic validation rules, duplicate detection, review routing.
- Reconciliation matcher/field diff, keyword/semantic/hybrid search, embedding indexer.
- The Next.js UI (upload, documents, review, search, reconciliation).
- Unit/integration/API tests, synthetic dataset generator and evaluation harness.
- Docker Compose, Dockerfiles, README and architecture documentation.

## Decisions made by the human operator

- Interpretation of the requirement pack, stack choices, the 5-day cut line, and the decision to
  keep an offline deterministic extractor/embedder so the project runs without network access.
- Thresholds (`REVIEW_CONFIDENCE`, `ESCALATE_BELOW`, `MIN_SEMANTIC_SCORE`) are starting values to
  tune on a development split.
- Evaluation design and the honest reporting rules (numbers only from the harness).

## How AI output was verified

- Every module was executed, not just read: `pytest` (110 tests in the original Docker run) runs
  in the pinned Docker image with real PostgreSQL/pgvector, including OCR tests with the Tesseract
  binary. After the open-weight provider, agent, framework adapter and Bangla additions the local
  run is `106 passed, 30 skipped` (DB/API/OCR tests skip without Postgres/Tesseract); the new
  unit tests cover provider fallback/retries, agent loops, framework conversion and Bangla
  normalization.
- New optional adapters (`app/search/frameworks.py`) were verified with stubbed framework
  modules so the core test suite stays dependency-light.
- `eval.bangla_demo` was run for the text path (8/8 fields); the Tesseract `ben` OCR path was
  not available in this environment.
- `docker-compose.prod.yml` and `docs/DEPLOY.md` were written but not run against a live Oracle
  instance here.
- PostgreSQL migrations were applied to a real PG16 + pgvector instance; ORM inserts, generated
  `tsvector`, trigram/full-text/vector queries and cascade deletes were exercised.
- The end-to-end flow was run through the API: upload → background processing → extraction →
  validation → correction/PATCH → approve → search → reconciliation.
- `npm run build` and `npm run lint` succeed for the Next.js app; 18 Vitest/Testing-Library
  component/client tests and one Playwright browser flow run against the live stack.
- Evaluation numbers in `docs/eval-report.md` come from `eval/run_eval.py`, not from this file.

## Defects found by running the code (fixed)

1. **Generated column insert failure** — mapping `document_pages.text_tsv` as a normal ORM column
   made SQLAlchemy try to INSERT `NULL` into a Postgres `GENERATED ALWAYS` column
   (`cannot insert a non-DEFAULT value into column "text_tsv"`). Fixed by declaring it with
   `Computed(...)` so SQLAlchemy treats it as read-only.
2. **False segmentation fallback** — the invoice-number anchor regex allowed `\s*` across newlines,
   so a bare `INVOICE` heading matched and swallowed the next word, returning no anchor. Restricted
   whitespace to spaces/tabs and search all matches for one containing a digit.
3. **Heuristic line-item fabrication** — a first version turned metadata lines
   (`Invoice No: INV-2024-0042`) into line items. It now excludes header/metadata labels and only
   accepts table-like rows with at least one decimal amount.
4. **Tax label matched the document title** — `"TAX INVOICE"` was treated as the tax line, leaving
   the real `Tax:` amount empty. The extractor now evaluates all labelled candidates and keeps the
   first that actually parses.
5. **Evaluation harness reading the wrong shape** — ground truth is nested under `invoices[].fields`;
   the harness compared the wrapper object, producing 0% accuracy. Flattened before metrics.
6. **Semantic search always empty with the offline embedder** — a single-term query has naturally
   low cosine similarity against a long summary; the floor (`0.05`) was tuned for the hashing
   embedder, and invoice hits now supersede their page chunks.
7. **Reconciliation number normalization** — `INV-001` vs `001` did not match while `L-1` vs `R-1`
   wrongly did. Added a trailing-digit compatibility rule that only collapses prefixes when one side
   is purely numeric or one ends with the other.
8. **`skipped_pages` was computed then thrown away** — the result endpoint hard-coded `[]`. The
   segmentation stage now stores the skipped page numbers on its `processing_history` row; the API
   returns the latest successful segmentation result without a schema migration.
9. **Review queue was not risk-ordered** — filter-only search ordered by upload time. A
   `review_status=needs_review` query now orders by `min_confidence` (nulls first), matching the
   frontend's stated behaviour.
10. **Frontend test script could not pass** — `npm test` pointed at Vitest but the repository had
    no test files. Added component/client tests and made `next lint` non-interactive with an ESLint
    config; later browser verification found and fixed a selector ambiguity in the Playwright flow.
11. **Agent tool shadowed the reconciliation diff function** — the new `compare_invoices` tool
    function had the same name as the imported `reconcile.diff.compare_invoices`, so calling the
    matcher would recurse into the tool. Fixed by importing the diff function as `diff_invoices`.
12. **Bangla label replacement rewrote part of a supplier/customer word** — replacing `কর`
    (tax) matched inside `করপোরেশন` (corporation). Label substitution now sorts longest-first and
    requires Bangla letter boundaries, verified by `tests/unit/test_bangla.py`.
13. **Provider escalation sent an Anthropic model name to open-weight endpoints** — the default
    `LLM_MODEL_ESCALATE` (Claude) leaked into Groq/Ollama requests. `extraction/service.py` now
    drops Claude escalation names when the active provider is `openai_compat`.
14. **Prod frontend API URL was runtime-only** — `NEXT_PUBLIC_API_URL` is inlined by Next.js at
    build time. The frontend Dockerfile now accepts it as a build arg and
    `docker-compose.prod.yml` passes it.

## Runtime AI use

- Provider: Anthropic Claude when `ANTHROPIC_API_KEY` is set; prompts are loaded from
  `backend/app/prompts/` (`extract_v1.md`, `header_map_v1.md`, `agent_v1.md`) and the prompt
  version is recorded on every invoice. `temperature=0`, forced tool use, JSON-schema validation
  and one corrective retry.
- Open-weight / OpenAI-compatible provider (`LLM_PROVIDER=openai_compat|groq|ollama`): talks to
  any `/v1/chat/completions` endpoint (Groq, Ollama, vLLM, llama.cpp, a LoRA adapter server).
  Requests `response_format=json_schema` and falls back to `json_object` + schema-in-prompt when
  a server rejects JSON schema. The same evidence check, schema validation and deterministic
  rules apply to every provider.
- Read-only tool-calling agent (`POST /api/v1/agent/query`, `backend/app/agents/`, prompt
  `agent_v1.md`): bounded to 5 model turns; tools are `search_invoices`, `get_invoice`,
  `get_review_queue`, `get_stats`, `compare_invoices`; arguments are validated, tool errors are
  returned to the model as data, and every tool call is returned in `tool_trace`. No
  LLM-generated SQL and no write tools.
- Without a key/base URL the offline `heuristic-v1` extractor is used; it only returns text
  literally present in the source. The committed evaluation report is labelled `heuristic-v1`.
- Bangla preprocessing (`backend/app/ingestion/bn_normalize.py`) converts Bengali digits, taka
  signs and common Bangla invoice labels before extraction; the demo
  (`python -m eval.bangla_demo`) reports 8/8 exact fields on a synthetic Bangla invoice text.
  The optional OCR path needs `tesseract-ocr-ben` and was not measured on real scans here.
- Fine-tuning (`backend/eval/finetune/`) is a scaffold: dataset builder, LoRA/QLoRA trainer,
  OpenAI-compatible adapter server and runbook (`docs/LORA_RUNBOOK.md`). A local CPU attempt
  (no GPU on this machine) built the dataset and loaded a small model successfully but one
  training step on ~1,100-token sequences did not complete in several minutes, so the run was
  stopped and no fine-tuned numbers are claimed. Run `docs/LORA_RUNBOOK.md` on a free Colab T4 /
  Kaggle GPU and commit the resulting reports as-is.
- Data handling: with a key or external base URL configured, document text is sent to that
  provider for extraction; with Ollama on the VM it stays local. The offline mode sends nothing.
  Document text is not written to application logs.

## Limits of verification

- The committed evaluation was produced with the heuristic provider (no API key in the build
  environment) on a synthetic dataset; a real Claude run must be measured separately.
- OCR tests require the Tesseract binary and were run inside the Docker image; a local run without
  Tesseract skips those tests.
- Real-world scans, handwriting and non-Latin scripts are not evaluated.
- pgvector-specific behaviour was tested against the `pgvector/pgvector:pg16` image.
