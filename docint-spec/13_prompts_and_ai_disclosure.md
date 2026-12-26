# 13 — Prompts and AI-Assistance Disclosure

## 1. Prompts used by the system (runtime LLM)

Stored as files and loaded at runtime so the exact text is versioned, diffable and copied verbatim
into the submission:

| File | Purpose | Called when |
|---|---|---|
| `prompts/extract_v1.md` | extract one invoice from page text | every PDF/image segment |
| `prompts/header_map_v1.md` | map unknown spreadsheet headers to our fields | only for headers the synonym dictionary did not recognize |

Rules for changing a prompt: create `extract_v2.md` (never edit in place), bump
`PROMPT_VERSION`, re-run the dev split, compare, and only then run test. The version is stored in
`invoices.prompt_version` and printed in the eval report.

Request shape: system = the prompt file; user = the page text inside delimiters; tool =
`record_invoice` with `schemas/invoice_extraction.schema.json` as `input_schema`; forced tool
choice; `temperature=0`. Model id from `LLM_MODEL`; escalation model from `LLM_MODEL_ESCALATE`.

## 2. Design notes on the extraction prompt

- It names the failure it most wants to avoid (inventing values) and gives the model an explicit,
  cheap way out (`null` + a `notes` entry).
- It defines supplier vs customer, because that is the most common confusion.
- It tells the model that the document is **data**, which is one layer of defense against
  injection; the real defenses are the schema, the evidence check and deterministic validation.
- It asks for verbatim evidence, which is what makes the evidence check possible.
- It does **not** ask the model to verify arithmetic. Code does that.

## 3. AI-assisted development disclosure (template for `docs/AI_USAGE.md`)

Fill this in honestly as you build; reviewers value specifics.

```
## Tools
- Claude (Anthropic) via <Claude Code / claude.ai>, used as a coding assistant, <dates>.

## What the AI generated (examples — replace with yours)
- Initial repository scaffold, Docker Compose, SQL schema, ingestion modules, tests (Day 1)
- Specification documents in /docs/spec (this pack)
- <Day 2+ items>

## What I decided myself
- Requirements interpretation, stack (Python backend instead of NestJS), cut line, thresholds,
  dataset composition, evaluation design

## How I verified AI output
- Ran the test suite after every change; read every module before committing
- Applied the SQL to a real PostgreSQL instance; round-tripped ORM models
- Evaluation numbers come only from the harness output

## Defects found in AI-generated code (examples from Day 1)
1. ORM mapped Postgres enum columns as plain strings → first INSERT failed
   ("column kind is of type file_kind but expression is of type character varying").
   Fixed with native enum mappings.
2. A test helper drew text outside a small image → false failure; the pipeline was correct,
   the test was wrong.
3. <add your own>

## Runtime AI use
- Model: <LLM_MODEL>, purpose: invoice field extraction, spreadsheet header mapping
- Prompts: see /backend/app/prompts (copied below)
- Data handling: document text is sent to <provider>; not used for training per <provider's terms —
  verify and cite>; no document text is logged

## Limits of my verification
- <e.g. pgvector parts tested only under docker compose; evaluated on N documents, synthetic-heavy>
```

## 4. Prompts used to *build* the project (append as you go)

Keep the actual prompts you give your coding assistant (trimmed to the instruction itself), with
the date and the outcome. Day 1 example: *"Day 1: Repo, Docker Compose, schema, ingestion pipelines
for all file types"* → scaffold + 34 tests; two defects found and fixed (above).
