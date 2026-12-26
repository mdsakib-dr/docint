# Evaluation report

Generated: 2026-11-15T13:44:14
- Git commit: `uncommitted`
- Model: `heuristic-v1`
- Prompt version: `extract_v1.md`
- Embedding model: `hashing-ngram-v1`
- Split: `test`  |  Dataset: 11 documents (checksum `16bebb674926043e`)
- Hardware: 8 CPUs  |  Worker concurrency: 2
- Thresholds: review confidence 0.75, escalation below 0.6

This is one run; LLM outputs are not perfectly reproducible (temperature 0).

## Headline numbers

| Metric | Result |
|---|---|
| Field exact-match accuracy | 89.2% (107/120, 95% CI 82.3%–93.6%) |
| Document exact match | 80.0% (12/15) |
| Document success rate | 100.0% (11/11) |
| Failure rate | 0.0% (0/11) |
| Hallucination rate | 0.0% (0/30) |
| Abstention / missed value rate | 9.2% (11/120) |
| Line-item F1 | 57.8% |
| Review-flag recall | 100.0% |
| Review-flag precision | 100.0% |
| Review rate | 53.3% |

## Accuracy per field

| Field | Correct / total | Accuracy |
|---|---|---|
| currency | 15/15 | 100.0% |
| customer_name | 10/15 | 66.7% |
| invoice_date | 15/15 | 100.0% |
| invoice_number | 15/15 | 100.0% |
| subtotal | 13/15 | 86.7% |
| supplier_name | 15/15 | 100.0% |
| tax | 12/15 | 80.0% |
| total | 12/15 | 80.0% |
| Supplier/customer (fuzzy ≥0.9) | — | 83.3% |

## Confidence calibration

| Bucket | Accuracy | Count |
|---|---|---|
| >=0.9 | 97.6% | 84 |
| 0.75-0.9 | 100.0% | 25 |

## Latency

p50 0.009 s · p95 1.645 s · max 1.645 s (n=11 documents)

## Failure breakdown

| Error code | Count |
|---|---|
| none | 0 |

## Worst documents (honest failure section)

### doc_0000_scan
- Predicted: `{'invoice_number': 'INV-2024-0007', 'invoice_date': '2024-01-08', 'supplier_name': 'Initech LLC', 'customer_name': 'Contoso Ltd', 'subtotal': None, 'tax': None, 'total': None, 'currency': 'GBP', 'discount': None, 'shipping': None}`
- Expected:  `{'invoice_number': 'INV-2024-0007', 'invoice_date': '2024-01-08', 'supplier_name': 'Initech LLC', 'customer_name': 'Contoso Ltd', 'subtotal': '499.99', 'tax': '50.00', 'total': '549.99', 'currency': 'GBP', 'discount': None, 'shipping': None}`
- Findings: MISSING_TOTAL, MISSING_SUBTOTAL, MISSING_TAX, NO_LINE_ITEMS

### doc_0003
- Predicted: `{'invoice_number': 'INV-2024-0010', 'invoice_date': '2024-01-11', 'supplier_name': 'Initech LLC', 'customer_name': 'Wayne Enterprises', 'subtotal': '302', 'tax': '30', 'total': '332', 'currency': 'JPY', 'discount': None, 'shipping': None}`
- Expected:  `{'invoice_number': 'INV-2024-0010', 'invoice_date': '2024-01-11', 'supplier_name': 'Initech LLC', 'customer_name': 'Wayne Enterprises', 'subtotal': '302.00', 'tax': '30.20', 'total': '332.20', 'currency': 'JPY', 'discount': None, 'shipping': None}`
- Findings: NO_LINE_ITEMS

### doc_0004_scan
- Predicted: `{'invoice_number': 'INV-2024-0011', 'invoice_date': '2024-01-12', 'supplier_name': 'Initech LLC', 'customer_name': 'Stark GmbH', 'subtotal': None, 'tax': None, 'total': None, 'currency': 'CAD', 'discount': None, 'shipping': None}`
- Expected:  `{'invoice_number': 'INV-2024-0011', 'invoice_date': '2024-01-12', 'supplier_name': 'Initech LLC', 'customer_name': 'Stark GmbH', 'subtotal': '1627.50', 'tax': '162.75', 'total': '1790.25', 'currency': 'CAD', 'discount': None, 'shipping': None}`
- Findings: MISSING_TOTAL, MISSING_SUBTOTAL, MISSING_TAX

### register
- Predicted: `{'invoice_number': 'INV-2024-1007', 'invoice_date': '2024-04-17', 'supplier_name': 'Umbrella SA', 'customer_name': None, 'subtotal': '1028.49', 'tax': '102.85', 'total': '1131.34', 'currency': 'USD', 'discount': None, 'shipping': None}`
- Expected:  `{'invoice_number': 'INV-2024-1007', 'invoice_date': '2024-04-17', 'supplier_name': 'Umbrella SA', 'customer_name': 'Fabrikam Inc', 'subtotal': '1028.49', 'tax': '102.85', 'total': '1131.34', 'currency': 'USD', 'discount': None, 'shipping': None}`
- Findings: MISSING_CUSTOMER, NO_LINE_ITEMS

### register
- Predicted: `{'invoice_number': 'INV-2024-1008', 'invoice_date': '2024-04-18', 'supplier_name': 'Initech LLC', 'customer_name': None, 'subtotal': '100.00', 'tax': '10.00', 'total': '110.00', 'currency': 'JPY', 'discount': None, 'shipping': None}`
- Expected:  `{'invoice_number': 'INV-2024-1008', 'invoice_date': '2024-04-18', 'supplier_name': 'Initech LLC', 'customer_name': 'Wonka Industries', 'subtotal': '100.00', 'tax': '10.00', 'total': '110.00', 'currency': 'JPY', 'discount': None, 'shipping': None}`
- Findings: MISSING_CUSTOMER, NO_LINE_ITEMS

### register
- Predicted: `{'invoice_number': 'INV-2024-1009', 'invoice_date': '2024-04-19', 'supplier_name': 'Acme Trading Ltd', 'customer_name': None, 'subtotal': '748.50', 'tax': '74.85', 'total': '823.35', 'currency': 'EUR', 'discount': None, 'shipping': None}`
- Expected:  `{'invoice_number': 'INV-2024-1009', 'invoice_date': '2024-04-19', 'supplier_name': 'Acme Trading Ltd', 'customer_name': 'Wayne Enterprises', 'subtotal': '748.50', 'tax': '74.85', 'total': '823.35', 'currency': 'EUR', 'discount': None, 'shipping': None}`
- Findings: MISSING_CUSTOMER, NO_LINE_ITEMS

### register
- Predicted: `{'invoice_number': 'INV-2024-1010', 'invoice_date': '2024-04-20', 'supplier_name': 'Globex Corporation', 'customer_name': None, 'subtotal': '1000.00', 'tax': '100.00', 'total': '1100.00', 'currency': 'JPY', 'discount': None, 'shipping': None}`
- Expected:  `{'invoice_number': 'INV-2024-1010', 'invoice_date': '2024-04-20', 'supplier_name': 'Globex Corporation', 'customer_name': 'Wayne Enterprises', 'subtotal': '1000.00', 'tax': '100.00', 'total': '1100.00', 'currency': 'JPY', 'discount': None, 'shipping': None}`
- Findings: MISSING_CUSTOMER, NO_LINE_ITEMS

### register
- Predicted: `{'invoice_number': 'INV-2024-1011', 'invoice_date': '2024-04-21', 'supplier_name': 'Initech LLC', 'customer_name': None, 'subtotal': '3325.47', 'tax': '332.55', 'total': '3658.02', 'currency': 'GBP', 'discount': None, 'shipping': None}`
- Expected:  `{'invoice_number': 'INV-2024-1011', 'invoice_date': '2024-04-21', 'supplier_name': 'Initech LLC', 'customer_name': 'Fabrikam Inc', 'subtotal': '3325.47', 'tax': '332.55', 'total': '3658.02', 'currency': 'GBP', 'discount': None, 'shipping': None}`
- Findings: MISSING_CUSTOMER, NO_LINE_ITEMS

## Known limits / not evaluated
- Handwriting, non-Latin scripts, multi-currency conversion and very large tables are out of scope.
- The synthetic dataset is cleaner than real scans; the OCR penalty is only measured where degraded files are included.
- Semantic search quality is not part of this report.

> A match/accuracy figure means the extracted value equals ground truth after normalization; it does not prove the source document itself is correct.