"""Evaluation harness: run the real ingestion/extraction/validation functions over
a labeled dataset and write measured metrics.

    python -m eval.run_eval --split test --out docs/eval-report.md

Runs without a database: it calls the same pure pipeline functions the worker uses
(``ingest_file`` -> ``extract_document`` -> ``validate_draft``). This keeps the
harness reproducible on a laptop while still exercising real parsing/OCR/extraction.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from app.config import Settings
from app.extraction.llm import LLMService, get_provider
from app.extraction.models import FIELD_NAMES
from app.extraction.service import extract_document
from app.ingestion import IngestionError, ingest_file
from app.validation.rules import validate_draft

from eval.gen.generate import generate_dataset
from eval.metrics import MetricsAccumulator, wilson_interval
from eval.report import render_report

DATA_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".xlsx", ".xls", ".csv"}


def _git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL,
                                       text=True).strip()
    except Exception:
        return "uncommitted"


def _dataset_files(directory: Path) -> list[tuple[Path, Path]]:
    pairs = []
    for path in sorted(directory.iterdir()):
        if path.suffix.lower() not in DATA_SUFFIXES:
            continue
        truth = path.with_suffix(".json")
        if truth.exists():
            pairs.append((path, truth))
    return pairs


def _checksum(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.iterdir()):
        if path.is_file():
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def _draft_to_dict(draft) -> dict:
    data = {name: draft.text(name) for name in FIELD_NAMES}
    data["_fields"] = {name: f.to_dict() for name, f in draft.fields.items()}
    data["line_items"] = [
        {"description": item.description, "quantity": item.quantity,
         "unit_price": item.unit_price, "amount": item.amount}
        for item in draft.line_items
    ]
    return data


def run(dataset: Path, split: str, out_path: Path, model: str | None,
        concurrency: int, review_confidence: float, settings: Settings | None = None) -> dict:
    settings = settings or Settings()
    if model:
        settings.llm_model = model
    provider = get_provider(settings)
    llm = LLMService(provider, settings)

    dataset.mkdir(parents=True, exist_ok=True)
    pairs = _dataset_files(dataset)
    if not pairs:
        generate_dataset(dataset, count=8, seed=7, degraded=True)
        pairs = _dataset_files(dataset)

    accumulator = MetricsAccumulator()
    successes = failures = 0
    by_error: dict[str, int] = {}
    segmentation_found = segmentation_expected = 0
    per_document: list[dict] = []

    for data_path, truth_path in pairs:
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        gt_invoices = truth.get("invoices") or []
        segmentation_expected += len(gt_invoices)
        started = time.perf_counter()
        row = {"id": data_path.stem, "file": data_path.name, "error": None}
        try:
            ingested = ingest_file(data_path, settings=settings)
            result = extract_document(ingested.pages, ingested.kind, llm, settings)
            drafts = result.invoices
            segmentation_found += len(drafts)
            for index, gt in enumerate(gt_invoices):
                draft = drafts[index] if index < len(drafts) else None
                predicted = _draft_to_dict(draft) if draft else {}
                findings = validate_draft(draft, review_confidence=review_confidence) if draft else []
                truth = dict(gt.get("fields") or {})
                truth["line_items"] = gt.get("line_items") or []
                accumulator.add_invoice(predicted, truth, findings, document_id=data_path.stem)
            # Extra predictions beyond ground truth count as false positives.
            for extra in drafts[len(gt_invoices):]:
                accumulator.add_invoice(_draft_to_dict(extra), {}, [], document_id=data_path.stem)
            if len(drafts) == len(gt_invoices):
                successes += 1
            else:
                failures += 1
                code = "SEGMENTATION_MISS" if len(drafts) < len(gt_invoices) else "EXTRA_INVOICE"
                by_error[code] = by_error.get(code, 0) + 1
            row.update(invoices=len(drafts), pages=ingested.page_count)
        except IngestionError as e:
            failures += 1
            by_error[e.code] = by_error.get(e.code, 0) + 1
            row["error"] = e.code
        except Exception as e:                      # harness must not stop on one file
            failures += 1
            by_error["HARNESS_ERROR"] = by_error.get("HARNESS_ERROR", 0) + 1
            row["error"] = f"{type(e).__name__}: {e}"
        duration = time.perf_counter() - started
        accumulator.add_latency(duration)
        row["seconds"] = round(duration, 3)
        per_document.append(row)

    metrics = accumulator.finalize()
    total = len(pairs)
    lo, hi = wilson_interval(successes, total)
    documents = {
        "total": total, "successes": successes, "failures": failures,
        "success_rate": round(successes / total, 4) if total else None,
        "failure_rate": round(failures / total, 4) if total else None,
        "success_ci95": [round(lo, 4), round(hi, 4)],
        "by_error_code": by_error,
        "segmentation": {
            "found": segmentation_found, "expected": segmentation_expected,
            "accuracy": round(segmentation_found / segmentation_expected, 4)
            if segmentation_expected else None,
        },
    }
    metadata = {
        "git_commit": _git_commit(),
        "model": provider.model,
        "prompt_version": settings.prompt_version,
        "embedding_model": (settings.embedding_model
                            if settings.embedding_provider == "sentence" else "hashing-ngram-v1"),
        "split": split,
        "dataset_size": len(pairs),
        "dataset_checksum": _checksum(dataset),
        "cpu_count": os.cpu_count(),
        "concurrency": concurrency,
        "review_confidence": review_confidence,
        "escalate_below": settings.escalate_below,
        "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_report(metadata, metrics, documents), encoding="utf-8")

    results_dir = Path("eval/results")
    results_dir.mkdir(parents=True, exist_ok=True)
    run_id = time.strftime("%Y%m%d-%H%M%S")
    payload = {"metadata": metadata, "metrics": metrics, "documents": documents,
               "per_document": per_document}
    (results_dir / f"{run_id}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the evaluation harness")
    parser.add_argument("--split", default="test", choices=["dev", "test"])
    parser.add_argument("--dataset", default=None)
    parser.add_argument("--out", default="docs/eval-report.md")
    parser.add_argument("--model", default=None)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--review-confidence", type=float, default=None)
    args = parser.parse_args()

    settings = Settings()
    dataset = Path(args.dataset or f"eval/dataset/{args.split}")
    payload = run(dataset, args.split, Path(args.out), args.model, args.concurrency,
                  args.review_confidence if args.review_confidence is not None
                  else settings.review_confidence, settings)
    print(f"wrote {args.out}")
    print(json.dumps(payload["metrics"]["overall_accuracy"], indent=2))


if __name__ == "__main__":
    main()
