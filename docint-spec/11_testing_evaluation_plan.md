# 11 — Testing and Evaluation Plan

Two different things, both required (R-TST-1, R-TST-2):

- **Tests** prove the code does what it says and fails safely. Pass/fail.
- **Evaluation** measures how good the system is on labeled documents. Numbers.

## 1. Test pyramid

| Layer | Tool | Scope | LLM | DB |
|---|---|---|---|---|
| Unit | pytest | normalizers, parsers, rules, matcher, segmentation, evidence check | none | none |
| Component | pytest | ingestion on real files (Day 1: 34 tests), extraction with stub LLM | stub | none |
| Integration | pytest + Postgres | task pipeline end-to-end, search SQL, duplicate detection | stub | real (compose service / testcontainers) |
| API | pytest + TestClient | every endpoint incl. failures; Celery eager | stub | real |
| Frontend | Vitest + Playwright | components, one E2E flow | stub backend or full stack | — |
| Live smoke | pytest `-m live` | one real LLM call, one real broker round trip | **real** | real |

CI rule: everything except `-m live` runs without network or API keys.

## 2. Coverage matrix (every required test area)

| Area demanded by the assignment | Test file(s) | State |
|---|---|---|
| Document processing | `test_pdf.py`, `test_pipeline_chunks.py` | PDF built; chunks Day 3 |
| OCR | `test_image_ocr.py` | built |
| Spreadsheet parsing | `test_spreadsheet.py` | built |
| AI extraction | `test_extraction_*.py` (`05` §8) | Day 2 |
| Validation | `test_validation_rules.py`, `test_duplicates.py`, `test_review_routing.py` | Day 2 |
| API endpoints | `api/test_*.py` (`08` §10) | Day 3 |
| Failure scenarios | `test_failures.py` (ingestion built), LLM failure modes, worker crash/resume, DB down, upload abuse | partly built |
| Search | `test_search_*.py` (`09` §6) | Day 3 |
| Reconciliation | `test_reconcile.py` (`07` §6) | Day 4 |

## 3. Failure-scenario catalog (deliberately break things)

| Scenario | Expected behavior |
|---|---|
| Corrupt/empty/encrypted/wrong-type file | typed code, document `failed`, other files in batch unaffected |
| Tesseract missing | scanned pages fail with `OCR_UNAVAILABLE`; digital pages in the same file succeed |
| 1 bad page in 400 | document completes, `PARTIAL_PAGES_FAILED` on affected invoice, status `needs_review` |
| Worker killed mid-document | task redelivered; processing resumes; no duplicate rows (assert row counts) |
| LLM timeout / 429 / 5xx | retries with backoff, then `EXTRACTION_FAILED` on that invoice only |
| LLM returns invalid JSON | one corrective retry, then `EXTRACTION_FAILED` |
| LLM returns a fabricated value | rejected by evidence check, field null, flagged |
| Prompt injection text in document | extraction unaffected |
| Redis down at upload | upload returns 503 and leaves no `queued` orphan (or the orphan is swept by a periodic job) |
| Postgres down | `/health/ready` 503; workers retry |
| Duplicate upload race (two identical files at once) | exactly one processed (unique-ish check inside a transaction / advisory lock) |
| Zip bomb XLSX / huge image | rejected cleanly (gap G1 in `04`) |

## 4. Labeled dataset

Target **~100 documents**, split **30 dev / 70 test** (or 40/60). Tune prompts, thresholds and
weights on **dev only**; report on **test only**, once per prompt version.

| Source | Count | Ground truth | Notes |
|---|---|---|---|
| Synthetic generator (reportlab/HTML→PDF) with 6–8 layouts, varied fonts/tables/currencies/decimal formats | ~40 | exact, produced with the document | Rendered twice: clean digital PDF and degraded scan (rotation, noise, blur, JPEG) → measures the OCR penalty directly |
| Public datasets (e.g. SROIE receipts, CORD, public invoice sets on Kaggle/HF) | ~30 | provided annotations, mapped to our fields | **Check each license before use and cite it.** Public sets rarely have every field (no invoice number on receipts): evaluate only the fields that exist |
| Spreadsheets/CSV: synthetic registers with synonym headers, multiple sheets, preface rows, semicolon/cp1252 CSV | ~15 | exact | |
| Multi-invoice PDFs (5–40 invoices) incl. one ~200-page file | ~5 | exact counts + boundaries | measures segmentation; 1000-page timing run uses a generated file |
| Adversarial/negative: blank scan, corrupt file, injection text, missing fields, non-invoice pages | ~10 | expected status/code | |

Store as `eval/dataset/{dev,test}/<id>.<ext>` with `<id>.json` ground truth using the extraction
field names. Commit the generator and its seed so the dataset is reproducible; commit the files too
unless license or size prevents it (then commit a download script and checksums).

**Injected-error set for validation:** from clean labeled invoices create variants with one known
defect (total ±, tax dropped, duplicate, missing supplier, line sum off). Label each variant
"should be flagged". This measures review-flag precision/recall without needing real errors.

## 5. Metric definitions (write these into the report so numbers are interpretable)

Let a field be **correct** when its extracted value, after normalization, equals ground truth.

| Metric | Definition |
|---|---|
| Field exact-match accuracy (per field and overall) | correct ÷ fields where ground truth is non-null. Amounts: equal as Decimal. Dates: equal ISO date. Invoice number: equal `norm_number`. Currency: equal code. Names: equal `norm_supplier` (strict) **and** report fuzzy (similarity ≥ 0.9) separately |
| Hallucination rate | non-null extracted value where ground truth is null, ÷ all null-ground-truth fields. Also: non-null values **not** found in the source text (should be 0 by construction — if it is not, the evidence check is broken) |
| Abstention rate / missed-value rate | extracted null where ground truth is non-null, ÷ non-null ground truth |
| Line-item precision / recall / F1 | match predicted to true lines by amount, then description similarity ≥ 0.8; count matched ÷ predicted (precision) and ÷ true (recall) |
| Document-level exact match | every required field correct (strict) |
| Segmentation accuracy | invoices found vs labeled; boundary error count |
| Document success rate | documents ending in `processed`/`needs_review`/`reviewed` ÷ all documents |
| Failure rate | documents ending `failed` ÷ all; **break down by `error_code`**; report separately for the adversarial subset (expected failures) and the normal subset (unexpected failures) |
| Review-flag precision / recall | positive = invoice with ≥ 1 wrong field (or injected defect). recall = flagged positives ÷ positives; precision = flagged positives ÷ flagged. Also report **review rate** (flagged ÷ all) since flagging everything gives recall 1.0 |
| Confidence calibration | accuracy per confidence bucket (≥0.9, 0.75–0.9, 0.5–0.75, <0.5) |
| Latency | per document and per page, **p50/p95/max**, split by file kind and by scanned vs digital; stage breakdown from `processing_history` |
| Throughput | pages/min and documents/min at worker concurrency N (state N and the hardware) |
| LLM cost | mean input/output tokens per invoice from `llm_calls`; escalation rate; schema-invalid rate |
| Search | recall@5, recall@10, MRR for keyword / semantic / hybrid; number of queries |
| Cross-verification | precision/recall of mismatch detection; match-assignment accuracy |

Report **counts alongside percentages** (e.g. "total: 62/70") and a 95 % confidence interval
(Wilson) for rates on small samples. With ~70 test documents an accuracy of 90 % is roughly ±7
points; saying "93.4 %" without the interval over-claims.

## 6. Evaluation harness (`backend/eval/`)

```
python -m eval.run_eval --split test --out docs/eval-report.md [--model $LLM_MODEL] [--concurrency 2]
```

Steps: ingest each file through the **real pipeline** (not a shortcut) with timing; compare outputs
to ground truth; compute every metric above; write the Markdown report **and** a machine-readable
`eval/results/<run_id>.json` (per-document rows so any number can be audited).

The report header must contain: date, git commit, model id, prompt version, embedding model,
thresholds, hardware (CPU count), worker concurrency, dataset version/checksum, split. It must also
contain a **failures section**: the worst 10 documents with the extracted vs expected values, and a
short honest analysis of why (OCR error, layout, model error). A report that only shows good
numbers will be read as untrustworthy.

Determinism: temperature 0; record the model id; LLM outputs are not perfectly reproducible, so the
report states it was one run (or report the mean of 3 runs with min/max).

## 7. Reporting rules

1. Numbers come from the harness output. Never typed or estimated by hand.
2. Dev numbers and test numbers are labeled and not mixed.
3. State the dataset size and composition next to every headline figure.
4. Show the **OCR penalty**: accuracy on digital vs degraded-scan versions of the same invoices.
5. List known weaknesses and what was **not** evaluated (handwriting, non-English, very large tables).
