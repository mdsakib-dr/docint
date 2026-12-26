# 01 — Requirements and Traceability

## 1. Scenario in one paragraph

Thousands of finance documents arrive daily (invoices, receipts, scanned PDFs, images, Excel, CSV;
single PDFs can reach ~1000 pages). People key the data by hand and cross-check PDF↔PDF and
PDF↔Excel. The system must automate extraction, validate it, route doubtful records to a human,
and make everything searchable through an API and a web UI.

## 2. Requirement list

IDs are used in tests (`# covers: R-ING-3`) and in the final report.

### Task 1 — Document processing
| ID | Requirement | Module | Status |
|---|---|---|---|
| R-ING-1 | Accept multiple files per upload: PDF, JPG, PNG, TIFF, XLSX, XLS, CSV | `api/upload`, `ingestion/sniff` | sniff built |
| R-ING-2 | Digital PDFs: extract the text layer | `ingestion/pdf` | built |
| R-ING-3 | Scanned PDFs and images: OCR | `ingestion/ocr`, `pdf`, `image` | built |
| R-ING-4 | Spreadsheets: parse structured data, all sheets | `ingestion/spreadsheet` | built |
| R-ING-5 | Multi-page PDFs (to ~1000 pages) without restart-from-zero on failure | `ingestion/pdf`, `worker/chunks` | page range built; job chunking Day 3 |
| R-ING-6 | Poor image quality (skew, noise, low resolution) | `ingestion/ocr` | built |
| R-ING-7 | Corrupted / empty / encrypted / wrong-type files fail cleanly with a typed code | `ingestion/*` | built |

### Task 2 — AI information extraction
| ID | Requirement | Module |
|---|---|---|
| R-EXT-1 | Extract invoice number, date, supplier, customer, subtotal, tax, total, currency, line items | `extraction/` |
| R-EXT-2 | Return structured JSON | `schemas/invoice_extraction.schema.json` |
| R-EXT-3 | Missing/uncertain information is `null` + low confidence, never invented | evidence check, `05` §5 |
| R-EXT-4 | Handle several invoices inside one PDF / one spreadsheet | segmentation, `05` §3 |

### Task 3 — Validation
| ID | Requirement | Module |
|---|---|---|
| R-VAL-1 | Missing required fields | `validation/rules` (`06`) |
| R-VAL-2 | Incorrect numeric values (format, sign, impossible) | same |
| R-VAL-3 | Duplicate invoices | same, `06` §4 |
| R-VAL-4 | Subtotal / tax / line items / total consistency | same |
| R-VAL-5 | Flag records needing manual review | review policy, `06` §6 |
| R-VAL-6 | PDF↔PDF and PDF↔Excel cross verification (from the scenario text) | `reconcile/` (`07`) |

### Task 4 — Backend API
| ID | Requirement |
|---|---|
| R-API-1 | Document upload (multi-file) |
| R-API-2 | Processing status |
| R-API-3 | Extracted results |
| R-API-4 | Document search |
| R-API-5 | Manual corrections (audited) |
| R-API-6 | Failed-job reprocessing |
| R-API-7 | Background processing for OCR and LLM work |

### Task 5 — Database and search
| ID | Requirement |
|---|---|
| R-DB-1 | Store metadata, extracted text, structured results, validation errors, processing history |
| R-DB-2 | Keyword-based filtering |
| R-DB-3 | Semantic search |

### Task 6 — Frontend
| ID | Requirement |
|---|---|
| R-UI-1 | Upload multiple documents |
| R-UI-2 | Monitor processing progress |
| R-UI-3 | Inspect extracted information |
| R-UI-4 | Review validation errors |
| R-UI-5 | Correct values |
| R-UI-6 | Search previously processed documents |

### Task 7 — Testing and evaluation
| ID | Requirement |
|---|---|
| R-TST-1 | Automated tests for: processing, OCR, spreadsheet parsing, extraction, validation, API, failures |
| R-TST-2 | Labeled dataset evaluation reporting **actual** extraction accuracy, processing time, document success rate, failure rate |

## 3. Deliverables checklist

| # | Deliverable | Where it comes from | Done when |
|---|---|---|---|
| 1 | Git repository with source | `starter/` grows into the repo | commits per day, no secrets |
| 2 | README + setup instructions | `README.md` | a new machine reaches a working UI with `cp .env.example .env && docker compose up` |
| 3 | Architecture diagram + DB schema | `02`, `03` (Mermaid) exported to PNG into `docs/` | rendered images committed |
| 4 | Working backend API + frontend | Days 3–4 | demo script (`12` §6) runs end to end |
| 5 | PDF, image, Excel, CSV pipelines | Day 1 | built |
| 6 | Automated tests + test results | `11` | `pytest` report committed (`docs/test-results.txt`) |
| 7 | Evaluation report with measured metrics | `eval/` output | generated file, includes commit hash and model name |
| 8 | Recorded walkthrough | `12` §6 script | ≤ 8 min screen recording |
| 9 | AI prompts + disclosure | `13` | prompts copied from the code's `prompts/` folder, not retyped |

## 4. Unknowns and assumptions

| Item | Assumption used | Effect if wrong |
|---|---|---|
| Text cut off after "The candidate should ensure…" | None | Add requirement rows above |
| Languages | English only (`OCR_LANGS=eng`) | Add Tesseract language packs and test fixtures |
| Authentication | None; optional single API key header | Add auth in the API layer; schema unchanged |
| Volume | "thousands per day" ≈ 0.05–0.5 docs/s | Worker count scales linearly; see `02` §7 |
| Data sensitivity | Documents are sent to a third-party LLM API | If not acceptable, swap `LLM_PROVIDER` for a self-hosted model; extraction interface is provider-neutral |
| Currency conversion | Not required; amounts compared in their own currency | — |
| Credit notes | Treated as `document_type=credit_note`, negative amounts allowed | — |
| Tax model | Single total tax amount, optional per-line `tax_rate` | Multi-rate invoices still validate via line sums |

## 5. Out of scope (state this in the README)

Handwriting recognition, non-Latin scripts, currency conversion, ERP integration, multi-tenant
auth, real-time collaboration, fraud detection beyond duplicates.
