"""Evaluation metrics (spec 11 §5). Pure functions, counted not estimated."""
from __future__ import annotations

import math
from decimal import Decimal
from statistics import median

from app.extraction.normalize import norm_number, norm_supplier
from app.validation import currency as currency_mod

AMOUNT_FIELDS = {"subtotal", "tax", "total", "discount", "shipping"}
REQUIRED_FIELDS = ("invoice_number", "invoice_date", "supplier_name", "total")


def _sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    try:
        from rapidfuzz import fuzz
        return fuzz.ratio(a, b) / 100.0
    except ImportError:
        from difflib import SequenceMatcher
        return SequenceMatcher(None, a, b).ratio()


def _dec(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def field_equal(name: str, predicted, truth) -> bool:
    if predicted in (None, "") and truth in (None, ""):
        return True
    if predicted in (None, "") or truth in (None, ""):
        return False
    if name in AMOUNT_FIELDS:
        return _dec(predicted) == _dec(truth)
    if name == "invoice_number":
        return norm_number(str(predicted)) == norm_number(str(truth))
    if name in ("supplier_name", "customer_name"):
        return norm_supplier(str(predicted)) == norm_supplier(str(truth))
    if name == "currency":
        return str(predicted).upper() == str(truth).upper()
    if name == "invoice_date":
        return str(predicted)[:10] == str(truth)[:10]
    return str(predicted).strip() == str(truth).strip()


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total == 0:
        return (0.0, 0.0)
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def _bucket(confidence: float) -> str:
    if confidence < 0.5:
        return "<0.5"
    if confidence < 0.75:
        return "0.5-0.75"
    if confidence < 0.9:
        return "0.75-0.9"
    return ">=0.9"


class MetricsAccumulator:
    def __init__(self):
        self.field_correct: dict[str, int] = {}
        self.field_total: dict[str, int] = {}
        self.fuzzy_name_correct = 0
        self.fuzzy_name_total = 0
        self.hallucinations = 0
        self.null_truth_fields = 0
        self.abstentions = 0
        self.nonnull_truth_fields = 0
        self.docs_exact = 0
        self.invoices = 0
        self.line_tp = self.line_fp = self.line_fn = 0
        self.review_positive = self.review_flagged_positive = self.review_flagged = 0
        self.calibration: dict[str, list[int]] = {}
        self.latencies: list[float] = []
        self.failures: list[dict] = []

    def add_invoice(self, predicted: dict, truth: dict, findings: list | None = None,
                    document_id: str | None = None) -> None:
        self.invoices += 1
        findings = findings or []
        wrong = False

        for name in set(truth) | set(predicted):
            if name == "line_items" or name.startswith("_"):
                continue
            pred_value = predicted.get(name)
            true_value = truth.get(name)
            if true_value not in (None, ""):
                self.field_total[name] = self.field_total.get(name, 0) + 1
                self.nonnull_truth_fields += 1
                if field_equal(name, pred_value, true_value):
                    self.field_correct[name] = self.field_correct.get(name, 0) + 1
                else:
                    wrong = True
                    if pred_value in (None, ""):
                        self.abstentions += 1
                if name in ("supplier_name", "customer_name"):
                    self.fuzzy_name_total += 1
                    if _sim(norm_supplier(str(pred_value or "")), norm_supplier(str(true_value))) >= 0.9:
                        self.fuzzy_name_correct += 1
            else:
                self.null_truth_fields += 1
                if pred_value not in (None, ""):
                    self.hallucinations += 1
                    wrong = True

        # Confidence calibration uses every non-null prediction.
        fields = predicted.get("_fields") or {}
        for name, meta in fields.items():
            value = meta.get("value") if isinstance(meta, dict) else None
            confidence = float(meta.get("confidence") or 0.0) if isinstance(meta, dict) else 0.0
            if value in (None, ""):
                continue
            truth_value = truth.get(name)
            bucket = self.calibration.setdefault(_bucket(confidence), [0, 0])
            bucket[1] += 1
            if field_equal(name, value, truth_value):
                bucket[0] += 1

        if all(field_equal(n, predicted.get(n), truth.get(n)) for n in REQUIRED_FIELDS):
            self.docs_exact += 1

        tp, fp, fn = _line_scores(predicted.get("line_items") or [], truth.get("line_items") or [])
        self.line_tp += tp
        self.line_fp += fp
        self.line_fn += fn
        if fp or fn:
            wrong = True

        flagged = any(str(_sev(f)) in ("error", "warning") and not _acked(f) for f in findings)
        self.review_flagged += 1 if flagged else 0
        if wrong:
            self.review_positive += 1
            if flagged:
                self.review_flagged_positive += 1
            if len(self.failures) < 20:
                self.failures.append({
                    "document_id": document_id,
                    "predicted": {k: predicted.get(k) for k in truth if k != "line_items"},
                    "expected": {k: truth.get(k) for k in truth if k != "line_items"},
                    "findings": [getattr(f, "rule", f.get("rule") if isinstance(f, dict) else str(f))
                                 for f in findings],
                })

    def add_latency(self, seconds: float) -> None:
        self.latencies.append(seconds)

    def finalize(self) -> dict:
        per_field = {}
        for name, total in self.field_total.items():
            correct = self.field_correct.get(name, 0)
            lo, hi = wilson_interval(correct, total)
            per_field[name] = {
                "correct": correct, "total": total,
                "accuracy": round(correct / total, 4) if total else None,
                "ci95": [round(lo, 4), round(hi, 4)],
            }
        total_correct = sum(self.field_correct.values())
        total_fields = sum(self.field_total.values())
        line_precision = self.line_tp / (self.line_tp + self.line_fp) if (self.line_tp + self.line_fp) else None
        line_recall = self.line_tp / (self.line_tp + self.line_fn) if (self.line_tp + self.line_fn) else None
        line_f1 = (2 * line_precision * line_recall / (line_precision + line_recall)
                   if line_precision is not None and line_recall is not None and (line_precision + line_recall) else None)
        latencies = sorted(self.latencies)

        return {
            "invoices": self.invoices,
            "overall_accuracy": {
                "correct": total_correct, "total": total_fields,
                "accuracy": round(total_correct / total_fields, 4) if total_fields else None,
                **dict(zip(("ci95_low", "ci95_high"),
                           (round(v, 4) for v in wilson_interval(total_correct, total_fields)))),
            },
            "per_field": per_field,
            "fuzzy_name_accuracy": (round(self.fuzzy_name_correct / self.fuzzy_name_total, 4)
                                    if self.fuzzy_name_total else None),
            "hallucination": {
                "count": self.hallucinations, "null_truth_fields": self.null_truth_fields,
                "rate": round(self.hallucinations / self.null_truth_fields, 4)
                if self.null_truth_fields else None,
            },
            "abstention": {
                "count": self.abstentions, "nonnull_truth_fields": self.nonnull_truth_fields,
                "rate": round(self.abstentions / self.nonnull_truth_fields, 4)
                if self.nonnull_truth_fields else None,
            },
            "document_exact_match": {
                "count": self.docs_exact, "total": self.invoices,
                "rate": round(self.docs_exact / self.invoices, 4) if self.invoices else None,
            },
            "line_items": {
                "tp": self.line_tp, "fp": self.line_fp, "fn": self.line_fn,
                "precision": round(line_precision, 4) if line_precision is not None else None,
                "recall": round(line_recall, 4) if line_recall is not None else None,
                "f1": round(line_f1, 4) if line_f1 is not None else None,
            },
            "review_flag": {
                "positives": self.review_positive,
                "flagged_positives": self.review_flagged_positive,
                "flagged": self.review_flagged,
                "recall": round(self.review_flagged_positive / self.review_positive, 4)
                if self.review_positive else None,
                "precision": round(self.review_flagged_positive / self.review_flagged, 4)
                if self.review_flagged else None,
                "review_rate": round(self.review_flagged / self.invoices, 4) if self.invoices else None,
            },
            "calibration": {
                bucket: {"correct": c, "total": t, "accuracy": round(c / t, 4) if t else None}
                for bucket, (c, t) in self.calibration.items()
            },
            "latency_seconds": {
                "count": len(latencies),
                "p50": round(median(latencies), 3) if latencies else None,
                "p95": round(latencies[min(len(latencies) - 1, int(0.95 * len(latencies)))], 3)
                if latencies else None,
                "max": round(latencies[-1], 3) if latencies else None,
            },
            "failures": self.failures[:10],
        }


def _line_scores(predicted: list, truth: list) -> tuple[int, int, int]:
    used: set[int] = set()
    tp = 0
    for line in predicted:
        amount = line.get("amount") if isinstance(line, dict) else getattr(line, "amount", None)
        description = (line.get("description") if isinstance(line, dict)
                       else getattr(line, "description", "")) or ""
        matched = False
        for index, other in enumerate(truth):
            if index in used:
                continue
            truth_amount = other.get("amount")
            truth_desc = other.get("description") or ""
            if _dec(amount) == _dec(truth_amount) and _sim(description, truth_desc) >= 0.8:
                used.add(index)
                matched = True
                break
        if matched:
            tp += 1
    return tp, len(predicted) - tp, len(truth) - tp


def _sev(finding) -> str:
    return finding.get("severity", "") if isinstance(finding, dict) else getattr(finding, "severity", "")


def _acked(finding) -> bool:
    return bool(finding.get("acknowledged_at")) if isinstance(finding, dict) else bool(
        getattr(finding, "acknowledged_at", None))
