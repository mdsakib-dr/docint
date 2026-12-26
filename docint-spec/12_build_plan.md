# 12 — Build Plan

Deadline: 5 days. **Day 1 is complete** (code in `starter/`). Hours below assume one engineer using
an AI assistant for scaffolding; treat them as ordering and relative size, not promises.

## 1. Cut line (decide now, not on Day 5)

| Priority | Items |
|---|---|
| **Must** (assignment text) | all 7 tasks; the 9 deliverables; evaluation with measured numbers |
| **Should** (named in the scenario) | PDF↔PDF and PDF↔Excel cross verification; 1000-page resilience demo |
| **Could** | SSE instead of polling, LLM query parsing, Hungarian matching, bbox highlighting, auth |
If Day 4 runs late: cut **Could**, then simplify reconciliation to exact+normalized number matching
(skip fuzzy composite). Never cut tests or the evaluation.

## 2. Day 1 — DONE (verify the first compose boot)

Built: repo, Compose, Postgres schema (001), ingestion for PDF/image/XLSX/XLS/CSV, 34 tests,
README/architecture/AI-usage stubs.
**First thing on your machine** (30 min): `docker compose up --build`; fix any dependency pin
conflict (gap G9); confirm the pgvector `vector(384)` column and HNSW index create; apply `002`.
Then close ingestion gaps G1, G2, G3, G5 (`04` §7).

## 3. Day 2 — Extraction and validation (no API yet; work from a script/CLI + tests)

| # | Task | Output | Test |
|---|---|---|---|
| 2.1 | Adopt Alembic with 001+002 as baseline; extend `models.py` | migrations tooling | schema applies from empty |
| 2.2 | `normalize.py`: `parse_amount/date`, `norm_number/supplier`, currency table | module | unit tests with the ambiguity cases (`03` §5) |
| 2.3 | `segment.py` | page text → segments | 200-page synthetic file |
| 2.4 | `evidence.py` | accept/reject + confidence | cases in `05` §5 |
| 2.5 | `llm.py` with stub + real provider, tool-use schema, retries, `llm_calls` logging | extraction call | failure modes (`05` §8) |
| 2.6 | `sheet_mapper.py` (deterministic + `header_map` fallback) | spreadsheet → invoices | synonym headers, multi-sheet join |
| 2.7 | `validation/` rules + duplicates + routing | `validate(invoice)` | one test per rule ID (`06` §7) |
| 2.8 | Synthetic dataset generator (start it now; it feeds Day 5) | `eval/gen/` | reproducible with seed |
**DoD:** CLI `python -m app.extraction.cli file.pdf` prints invoices + findings; all rule tests green.

## 4. Day 3 — API, jobs, search

| # | Task | Notes |
|---|---|---|
| 3.1 | FastAPI app from `openapi.yaml`: documents, status, result, pages, history | streaming upload with hash |
| 3.2 | Celery tasks: plan → chunk chord → segment → extract → validate → embed → finalize | idempotent upserts; `processing_history` per stage; two queues |
| 3.3 | Reprocess + resume | worker-kill test |
| 3.4 | Corrections: PATCH/approve/acknowledge/corrections list | audit trail, versioning |
| 3.5 | Embeddings + `/search` (keyword, semantic, hybrid) | `09` |
| 3.6 | API tests incl. failures (`08` §10) | |
| 3.7 | Structured logging, `/health/ready`, `/stats` | |
**DoD:** upload 3 files via `curl`, watch status reach `processed`, search finds them, PATCH a
total and see findings update. Kill a worker mid-1000-page job and confirm it resumes.

## 5. Day 4 — Frontend and cross verification

| # | Task |
|---|---|
| 4.1 | Generate TS client; layout; documents list with polling |
| 4.2 | Upload screen with per-file results |
| 4.3 | Document detail/review screen (the core) incl. evidence jump and corrections |
| 4.4 | Review queue + search screen |
| 4.5 | Reconciliation backend (`07`) + screen |
| 4.6 | Frontend tests + one Playwright flow |
**DoD:** the demo script (§6) runs end to end in the browser without touching the terminal.

## 6. Day 5 — Evaluation, hardening, documentation, video

| # | Task |
|---|---|
| 5.1 | Finish dataset (dev/test), label check, license notes |
| 5.2 | Tune on **dev** (prompt, confidence weights, review threshold) |
| 5.3 | Run the harness on **test**; generate `docs/eval-report.md`; read the failures section and write the analysis |
| 5.4 | 1000-page timing run (digital and scanned mix); record real numbers |
| 5.5 | Run full test suite; save `docs/test-results.txt` |
| 5.6 | README: setup, config table, architecture/ER images, limitations, honest metrics link |
| 5.7 | `docs/AI_USAGE.md`: prompts (copy from `app/prompts/`), what AI generated, what you verified, defects found |
| 5.8 | Record walkthrough; fresh-clone test of `docker compose up` on a clean checkout |

**Walkthrough script (≤ 8 min):** 1) architecture in 60 s (diagram); 2) upload a mixed batch: digital
PDF, scanned PDF, photo of a receipt, XLSX, CSV, a corrupt file; 3) watch progress; show the corrupt
file failing with a clear reason and Reprocess; 4) open an invoice that needs review: evidence jump,
arithmetic finding (Δ shown), correct the value, finding clears, approve; 5) a field the model could
not find shows "Not found" (no invention); 6) duplicate invoice flagged; 7) search: keyword, then a
semantic paraphrase; 8) reconcile PDF vs Excel with one mismatch; 9) show the eval report headline
numbers and the failures section; 10) show tests passing.

## 7. Risk register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| OCR accuracy on real scans is poor | medium | high | measure early (Day 2 with degraded fixtures); psm/preprocessing tuning; cloud OCR as fallback behind `OCR_ENGINE`; report the penalty honestly |
| LLM rate limits / cost on large files | medium | medium | segment first; skip non-invoice pages; small model + escalation; `llm` queue concurrency cap |
| No labeled data time | high | high | start the generator on Day 2; synthetic + a small public subset is enough; be explicit about composition |
| pgvector or compose issues on first boot | medium | low | do the compose boot first on Day 2 morning |
| Segmentation wrong on odd layouts | medium | medium | fallback windows + review flag; measure |
| Scope creep in UI | high | medium | cut line (§1); review screen first |
| Spec drift between code and docs | medium | medium | OpenAPI is the contract; regenerate client; update docs in the same commit as code |
| Final numbers disappoint | medium | low (if honest) | report them with the failure analysis; a candid report scores better than inflated claims |

## 8. Definition of done for the submission

- [ ] `git clone` → `cp .env.example .env` → `docker compose up --build` → UI usable (tested on a clean checkout)
- [ ] All 7 tasks demonstrable; cross verification works for PDF↔PDF and PDF↔Excel
- [ ] `pytest` green; `docs/test-results.txt` committed
- [ ] `docs/eval-report.md` generated by the harness, with commit hash, dataset description, intervals and failures section
- [ ] Architecture + ER diagrams rendered as images in `docs/images/`
- [ ] README: setup, config, API overview, limitations, privacy note (documents go to an LLM API)
- [ ] `docs/AI_USAGE.md`: prompts + AI-assistance disclosure
- [ ] Walkthrough video linked in README
- [ ] No secrets in git history (`git log -p | grep -i api_key` is empty)
