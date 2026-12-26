# 06 — Validation Specification

Validation is **deterministic Python** over the typed values. The LLM is never asked "is this
right?". Code: `app/validation/`. Input: one invoice (+ line items + context). Output: a list of
`validation_errors` rows and a `review_status`.

## 1. Severity

| Severity | Meaning | Effect |
|---|---|---|
| `error` | Data is wrong or unusable | invoice → `needs_review` |
| `warning` | Suspicious or ambiguous | invoice → `needs_review` unless acknowledged |
| `info` | Context for the reviewer | no effect |

## 2. Rule catalog

`Dec` = Decimal. `dp` = decimal places of the currency (2 for USD/EUR, 0 for JPY, 3 for KWD; table
in `validation/currency.py`; default 2). `tol(n)` = `max(10^-dp, 0.5·10^-dp·n)` where `n` is the
number of summed items — rounding noise grows with the number of lines.

### 2.1 Completeness (R-VAL-1)
| ID | Rule | Severity |
|---|---|---|
| `MISSING_INVOICE_NUMBER` | invoice_number null (not for receipts) | error |
| `MISSING_DATE` | invoice_date null | error |
| `MISSING_SUPPLIER` | supplier_name null | error |
| `MISSING_CUSTOMER` | customer_name null | warning (receipts often have none) |
| `MISSING_TOTAL` | total null | error |
| `MISSING_CURRENCY` | currency null | warning |
| `MISSING_SUBTOTAL` / `MISSING_TAX` | null | info (cannot verify arithmetic) |
| `NO_LINE_ITEMS` | zero line items on an invoice | warning |

### 2.2 Value sanity (R-VAL-2)
| ID | Rule | Severity |
|---|---|---|
| `NEGATIVE_AMOUNT` | subtotal/tax/total < 0 and type ≠ credit_note | error |
| `ZERO_TOTAL` | total = 0 | warning |
| `AMOUNT_PRECISION` | more than `dp` decimals | warning |
| `AMOUNT_UNREASONABLE` | total > 1 000 000 000 or tax > subtotal | warning |
| `AMOUNT_AMBIGUOUS` | parser could not decide the decimal separator | warning |
| `DATE_INVALID` | not a real calendar date | error |
| `DATE_FUTURE` | date > today + 1 day | warning |
| `DATE_TOO_OLD` | date < today − 10 years | warning |
| `DATE_AMBIGUOUS` | `dd/mm` vs `mm/dd` undecidable | warning |
| `CURRENCY_UNKNOWN` | not ISO 4217 | error |
| `CURRENCY_AMBIGUOUS` | symbol maps to several currencies | warning |
| `SUPPLIER_EQ_CUSTOMER` | normalized names equal | warning |
| `NUMBER_FORMAT_SUSPECT` | invoice number has < 2 chars or only punctuation | warning |
| `LINE_ARITHMETIC` | `|qty × unit_price − amount| > tol(1)` for a line | error |
| `LINE_NEGATIVE_QTY` | quantity < 0 on a non-credit-note | warning |

### 2.3 Consistency (R-VAL-4)
Let `S` = subtotal, `T` = tax, `G` = total, `L` = Σ line amounts, `D` = discount (default 0),
`H` = shipping (default 0). Rules run only when the inputs are non-null; missing inputs produce the
`MISSING_*` info instead of a false alarm.

| ID | Rule | Severity |
|---|---|---|
| `LINES_NE_SUBTOTAL` | `|L − S| > tol(n_lines)` — also try `L − D` and `L + H` before flagging, because many invoices put discount/shipping outside the subtotal | error |
| `SUBTOTAL_TAX_NE_TOTAL` | `|S + T − G| > tol(2)` — also try `S − D + T + H` | error |
| `LINES_TAX_NE_TOTAL` | when S is missing: `|L + T − G| > tol(n)` | error |
| `TAX_RATE_IMPLAUSIBLE` | `T/S` outside 0–35 % | warning |
| `TAX_RATE_INCONSISTENT` | line-level tax rates present and Σ(line amount × rate) differs from T by more than `tol(n)` | warning |
| `TOTAL_NOT_FOUND_IN_LINES` | total equals no combination the above tried | (covered by the errors above; do not duplicate) |

Every consistency error stores `context = {"expected": "...", "actual": "...", "delta": "..."}` so
the UI can show "lines sum to 1 000.00 but subtotal is 1 010.00 (Δ 10.00)".

A **suggestion** may be shown (e.g. "total would be 1 100.00 if tax is 100.00") but is never applied
automatically.

### 2.4 Provenance / quality
| ID | Rule | Severity |
|---|---|---|
| `EVIDENCE_REJECTED` | a field was nulled by the evidence check | error |
| `LOW_CONFIDENCE_FIELD` | any field confidence < `REVIEW_CONFIDENCE` (0.75) | warning |
| `LOW_OCR_PAGE` | source page mean OCR confidence < 60 | warning |
| `PARTIAL_PAGES_FAILED` | pages of the segment have `method='failed'` | error |
| `EXTRACTION_FAILED` | LLM stage gave up | error |
| `SEGMENT_TOO_LONG`, `SEGMENTATION_FALLBACK`, `INPUT_TRUNCATED` | see `05` | warning |

## 3. Execution order and idempotency

`validate(invoice)` is a pure function `Invoice → list[Finding]`. The task deletes the invoice's
existing **unacknowledged** findings and inserts the new ones in one transaction; acknowledged
findings with the same `(rule, field)` are kept. Validation runs: after extraction, after every
`PATCH` (synchronously, so the UI sees the result immediately), and after reprocessing.

## 4. Duplicate detection (R-VAL-3)

Run after the invoice is stored; compare against other **current** invoices
(`superseded_at IS NULL`, different `id`).

| ID | Condition | Severity |
|---|---|---|
| `DUPLICATE_FILE` | same `documents.sha256` (handled at upload; recorded here when `allow_duplicate_file=true`) | warning |
| `DUPLICATE_INVOICE_EXACT` | same `norm_supplier` **and** `norm_number` | error |
| `DUPLICATE_INVOICE_FUZZY` | `similarity(supplier) ≥ 0.8` (pg_trgm) **and** same date **and** `|total − total'| ≤ tol(1)` **and** different number | warning |
| `DUPLICATE_NUMBER_DIFFERENT_SUPPLIER` | same `norm_number`, different supplier | info |

Exclusions to avoid false positives: both rows from the same document and the same segment
(a reprocess artifact); credit notes referencing the original (`document_type != invoice`); empty
`norm_number` (cannot be exact-duplicate without a number). The finding's `context` lists the other
invoice ids so the UI can link them.

Same-batch race: two near-simultaneous uploads can each miss the other. Run duplicate detection
**again** in the `finalize` stage of each document, and use a Postgres advisory lock on
`hashtext(norm_supplier||norm_number)` while inserting to serialize the check.

## 5. Computing `min_confidence`

`min_confidence = min(confidence of non-null required fields, 0 if any required field is null)`.
Stored on the invoice and used to order the review queue (lowest first).

## 6. Review-routing policy (R-VAL-5)

```
needs_review  if  any finding with severity=error
              or  any unacknowledged finding with severity=warning
              or  min_confidence < REVIEW_CONFIDENCE
else          ok
```

Document status: `needs_review` if any current invoice is `needs_review`; otherwise `processed`.
When a user `PATCH`es an invoice, validation re-runs; if it is clean the invoice becomes
`corrected`, and the user can `approve` it. When every invoice is `corrected`/`approved`/`ok`, the
document becomes `reviewed`.

Tuning: choose `REVIEW_CONFIDENCE` from the dev split to hit the target trade-off (for example:
catch ≥ 95 % of invoices with a wrong field while keeping the review rate under 30 %). Report both
review precision and recall in the evaluation (`11` §5).

## 7. Tests

| Test | Asserts |
|---|---|
| one test per rule ID | minimal fixture triggers exactly that rule |
| no false positive | clean invoice with discount + shipping passes |
| rounding | 12 lines of 0.333 → no `LINES_NE_SUBTOTAL` at `tol(12)` |
| currency decimals | JPY 1 100 vs 1 100.5 → `AMOUNT_PRECISION` |
| duplicates | exact, fuzzy, credit-note exclusion, same-document exclusion |
| idempotence | validating twice yields identical findings; acknowledgement survives |
| routing | table-driven over (findings, confidence) → status |
| perturbation harness | take clean labeled invoices, break one thing (total +10, drop supplier, duplicate row); assert detection rate — this is the validation recall number for the report |
