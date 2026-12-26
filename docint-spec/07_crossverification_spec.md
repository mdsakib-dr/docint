# 07 — Cross-Verification Specification (PDF↔PDF, PDF↔Excel)

The scenario lists this explicitly ("pdf–pdf cross verification, pdf–excel cross verification"); the
numbered tasks do not, so it is easy to miss. Build it on Day 4 after extraction is stable.

## 1. What it answers

*Given two sets of invoices that should describe the same transactions, which match, which differ
and in which fields, and which exist on only one side?*

Typical uses: supplier PDF invoices vs the company's Excel purchase ledger; an invoice PDF vs a
re-sent copy; month-end statement PDF vs individual invoices.

## 2. Inputs

`POST /reconciliations` with `left` and `right`, each a list of `document_ids` (or invoice ids).
Spreadsheet documents contribute `spreadsheet_row` invoices (already produced by extraction), so
the **matcher only ever compares invoices to invoices** — PDF↔Excel needs no special code path
beyond that.

## 3. Matching algorithm

Run in order; an invoice is matched at most once.

1. **Exact number**: same `norm_number` and same `norm_supplier` → `exact_number`.
2. **Normalized number**: same `norm_number`, supplier similarity ≥ 0.6 (pg_trgm / `rapidfuzz`) →
   `normalized_number`. Handles `INV-001` vs `001` vs `Inv 001`.
3. **Fuzzy composite** for the remainder: score =
   `0.4·supplier_sim + 0.3·amount_closeness + 0.2·date_closeness + 0.1·number_sim`, where
   `amount_closeness = 1 − min(1, |ΔG| / max(G, G'))` and `date_closeness = 1 − min(1, |Δdays| / 7)`.
   Accept the best pairing if score ≥ 0.75 **and** it beats the runner-up by ≥ 0.1, else
   `ambiguous` (listed for a human to resolve). Use a greedy assignment over scores sorted
   descending; Hungarian assignment is a stretch goal.
4. Leftovers → `missing_in_right` / `missing_in_left`.

Many-to-one cases (one statement line = several invoices) are **out of scope**; report as unmatched.

## 4. Field comparison

For every matched pair compare: `invoice_number`, `invoice_date`, `supplier_name`, `customer_name`,
`subtotal`, `tax`, `total`, `currency`, line-item count, and line-item totals.

| Field type | Equal when |
|---|---|
| amounts | `|a − b| ≤ tol(1)` in the same currency; different currencies → always a diff, never converted |
| dates | identical calendar date |
| names | `norm_supplier` equal, or similarity ≥ 0.9 (reported as a soft match) |
| numbers | `norm_number` equal |
| line items | same count and each line matched by amount then description similarity ≥ 0.8; unmatched lines listed |

A diff is `{"field":"total","left":"1100.00","right":"1010.00","delta":"90.00"}`. `match_status` is
`matched` when no diffs, `mismatch` when any.

## 5. Output

`reconciliation_runs.summary` = counts per status plus `amount_at_risk` (Σ |Δ total| over
mismatches, per currency). Items are paged and filterable by status in the UI. Each item can be
**resolved** with a note (`resolved_by`, `resolved_at`).

Include an explicit statement in the UI/report: *a match means the two records agree, not that
either is correct.* Also run validation on each side, because two records can agree and both be
wrong.

## 6. Tests

| Test | Asserts |
|---|---|
| identical sets | all `matched` |
| one amount changed | `mismatch` with the right diff and delta |
| number formatted differently | matched by `normalized_number` |
| missing on each side | correct `missing_*` |
| ambiguous | two near-identical candidates → `ambiguous`, not a silent pick |
| PDF vs Excel | PDF invoice vs a spreadsheet row with the same data |
| currency difference | reported, not converted |
| determinism | same input twice → identical result |
| scale | 5 000 × 5 000 invoices finish in reasonable time: block on `norm_number` and supplier before scoring, never an all-pairs loop |

## 7. Evaluation

Build a labeled pair set from the synthetic generator (`11` §3): for N invoices create a "ledger"
copy, then perturb a known subset (changed amounts, dropped rows, reformatted numbers). Report
precision/recall of **mismatch detection** and of **match assignment**.
