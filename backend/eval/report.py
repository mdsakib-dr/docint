"""Render the evaluation report as Markdown (spec 11 §6-7)."""
from __future__ import annotations

from datetime import datetime


def _pct(value) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def render_report(meta: dict, metrics: dict, documents: dict) -> str:
    lines = [
        "# Evaluation report",
        "",
        f"Generated: {datetime.now().isoformat(timespec='seconds')}",
        f"- Git commit: `{meta.get('git_commit')}`",
        f"- Model: `{meta.get('model')}`",
        f"- Prompt version: `{meta.get('prompt_version')}`",
        f"- Embedding model: `{meta.get('embedding_model')}`",
        f"- Split: `{meta.get('split')}`  |  Dataset: {meta.get('dataset_size')} documents "
        f"(checksum `{meta.get('dataset_checksum')}`)",
        f"- Hardware: {meta.get('cpu_count')} CPUs  |  Worker concurrency: {meta.get('concurrency')}",
        f"- Thresholds: review confidence {meta.get('review_confidence')}, "
        f"escalation below {meta.get('escalate_below')}",
        "",
        "This is one run; LLM outputs are not perfectly reproducible (temperature 0).",
        "",
        "## Headline numbers",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Field exact-match accuracy | {_pct(metrics['overall_accuracy']['accuracy'])} "
        f"({metrics['overall_accuracy']['correct']}/{metrics['overall_accuracy']['total']}, "
        f"95% CI {_pct(metrics['overall_accuracy'].get('ci95_low'))}–"
        f"{_pct(metrics['overall_accuracy'].get('ci95_high'))}) |",
        f"| Document exact match | {_pct(metrics['document_exact_match']['rate'])} "
        f"({metrics['document_exact_match']['count']}/{metrics['document_exact_match']['total']}) |",
        f"| Document success rate | {_pct(documents['success_rate'])} "
        f"({documents['successes']}/{documents['total']}) |",
        f"| Failure rate | {_pct(documents['failure_rate'])} "
        f"({documents['failures']}/{documents['total']}) |",
        f"| Hallucination rate | {_pct(metrics['hallucination']['rate'])} "
        f"({metrics['hallucination']['count']}/{metrics['hallucination']['null_truth_fields']}) |",
        f"| Abstention / missed value rate | {_pct(metrics['abstention']['rate'])} "
        f"({metrics['abstention']['count']}/{metrics['abstention']['nonnull_truth_fields']}) |",
        f"| Line-item F1 | {_pct(metrics['line_items']['f1'])} |",
        f"| Review-flag recall | {_pct(metrics['review_flag']['recall'])} |",
        f"| Review-flag precision | {_pct(metrics['review_flag']['precision'])} |",
        f"| Review rate | {_pct(metrics['review_flag']['review_rate'])} |",
        "",
        "## Accuracy per field",
        "",
        "| Field | Correct / total | Accuracy |",
        "|---|---|---|",
    ]
    for name, row in sorted(metrics["per_field"].items()):
        lines.append(f"| {name} | {row['correct']}/{row['total']} | {_pct(row['accuracy'])} |")
    lines.append(f"| Supplier/customer (fuzzy ≥0.9) | — | {_pct(metrics['fuzzy_name_accuracy'])} |")

    lines += ["", "## Confidence calibration", "", "| Bucket | Accuracy | Count |", "|---|---|---|"]
    for bucket, row in metrics["calibration"].items():
        lines.append(f"| {bucket} | {_pct(row['accuracy'])} | {row['total']} |")

    latency = metrics["latency_seconds"]
    lines += [
        "", "## Latency", "",
        f"p50 {latency['p50']} s · p95 {latency['p95']} s · max {latency['max']} s "
        f"(n={latency['count']} documents)",
        "", "## Failure breakdown", "",
        "| Error code | Count |", "|---|---|",
    ]
    for code, count in sorted(documents["by_error_code"].items()):
        lines.append(f"| {code} | {count} |")
    if not documents["by_error_code"]:
        lines.append("| none | 0 |")

    lines += ["", "## Worst documents (honest failure section)", ""]
    if not metrics["failures"]:
        lines.append("No incorrect fields were observed in this run.")
    for failure in metrics["failures"][:10]:
        lines.append(f"### {failure['document_id']}")
        lines.append(f"- Predicted: `{failure['predicted']}`")
        lines.append(f"- Expected:  `{failure['expected']}`")
        lines.append(f"- Findings: {', '.join(failure['findings']) or 'none'}")
        lines.append("")

    lines += [
        "## Known limits / not evaluated",
        "- Handwriting, non-Latin scripts, multi-currency conversion and very large tables are out of scope.",
        "- The synthetic dataset is cleaner than real scans; the OCR penalty is only measured where degraded files are included.",
        "- Semantic search quality is not part of this report.",
        "",
        "> A match/accuracy figure means the extracted value equals ground truth after normalization; "
        "it does not prove the source document itself is correct.",
    ]
    return "\n".join(lines)
