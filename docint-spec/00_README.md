# Document Intelligence System — Specification Pack

Everything needed to build the project from a clean repo: requirements, system design, data model,
module specs, API contract, evaluation plan, day-by-day build plan, and the prompts.

> **Open item.** The assignment text you pasted ended mid-sentence at *"The candidate should
> ensure…"*. Any requirement in that sentence is missing from this pack. Paste it and add it to
> `01_requirements.md` (section 4, "Unknowns").

## Read in this order

| # | File | What it settles |
|---|---|---|
| 01 | `01_requirements.md` | Every assignment requirement → requirement ID → module → test → deliverable |
| 02 | `02_system_design.md` | Architecture, components, job pipeline, state machine, scaling for 1000-page PDFs, security |
| 03 | `03_data_model.md` | Tables, enums, indexes, invariants, how corrections/reprocessing interact |
| 04 | `04_ingestion_spec.md` | PDF / image / spreadsheet pipelines (Day 1, built) + known gaps |
| 05 | `05_extraction_spec.md` | Invoice schema, segmentation, evidence rule, confidence, LLM call design |
| 06 | `06_validation_spec.md` | Every validation rule with ID, tolerance, severity; review-routing policy |
| 07 | `07_crossverification_spec.md` | PDF↔PDF and PDF↔Excel reconciliation |
| 08 | `08_api_spec.md` | REST contract in prose (machine-readable: `schemas/openapi.yaml`) |
| 09 | `09_search_spec.md` | Keyword filters, full-text, fuzzy, semantic, hybrid ranking |
| 10 | `10_frontend_spec.md` | Screens, components, states, polling |
| 11 | `11_testing_evaluation_plan.md` | Test matrix, labeled dataset, metric definitions, eval harness |
| 12 | `12_build_plan.md` | Days 1–5 tasks, definition of done, cut line, risks |
| 13 | `13_prompts_and_ai_disclosure.md` | LLM prompts (versioned) + AI-assisted-development disclosure template |

Machine-readable files:

- `schemas/invoice_extraction.schema.json` — the LLM output contract (checked as Draft 2020-12; a good sample passes, 5 malformed samples are rejected; fully inlined so it also works as an LLM tool `input_schema`)
- `schemas/openapi.yaml` — REST API, 22 operations (passes `openapi-spec-validator` as OpenAPI 3.1)
- `migrations/001_init.sql` — Day 1 schema (applied and tested)
- `migrations/002_extraction_recon.sql` — additions specified here (applied on top of 001 and tested)
- `starter/` — the Day 1 repository: Docker Compose, ingestion pipelines, 34 passing tests

## Status of this pack

| Part | Status |
|---|---|
| Day 1 code in `starter/` | Built. 34 tests pass. Schema applied to PostgreSQL 16 and ORM round-tripped, except the pgvector column/index, which could not be installed in the dev sandbox |
| Everything else (Days 2–5) | **Design only. Nothing in it has been built or run.** Numbers inside the specs (thresholds, tolerances, targets) are starting values to tune against your labeled data, not measurements |

## Ground rules that apply everywhere

1. **Never invent a value.** A field is either backed by quoted source text or it is `null`.
2. **Money is `Decimal`/`NUMERIC`.** Never float.
3. **Validation is deterministic code.** The LLM extracts; it does not judge correctness.
4. **Every number in the final report comes from the eval script** (`11_testing_evaluation_plan.md`).
5. **Document content is untrusted input** to the LLM (prompt-injection defense, `02` §9).
