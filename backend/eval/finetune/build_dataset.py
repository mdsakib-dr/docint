"""Turn a labeled docint dataset into JSONL chat examples for LoRA fine-tuning.

    python -m eval.finetune.build_dataset \
        --dataset eval/dataset/train --out eval/dataset/train.jsonl

Each example: system prompt (extract_v1) + user document text -> assistant JSON
matching ``invoice_extraction.schema.json`` with verbatim evidence quotes taken
from the document text, so the evidence check continues to work at inference.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from app.config import Settings
from app.extraction.llm import load_prompt
from app.extraction.models import FIELD_NAMES
from app.extraction.segment import render_segment_text
from app.ingestion import IngestionError, ingest_file

DATA_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}
LABEL_HINTS = {
    "invoice_number": ("invoice", "inv", "bill", "receipt"),
    "invoice_date": ("date", "dated"),
    "supplier_name": ("supplier", "vendor", "from", "seller"),
    "customer_name": ("customer", "bill to", "client", "buyer"),
    "subtotal": ("subtotal", "sub total", "net"),
    "tax": ("tax", "vat", "gst"),
    "total": ("total", "amount due", "balance"),
    "discount": ("discount",),
    "shipping": ("shipping", "freight"),
    "currency": ("usd", "eur", "gbp", "cad", "jpy", "currency"),
}


def _compact(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def _line_locations(text: str) -> list[tuple[int, str]]:
    """All (page_no, line) pairs in a ``=== PAGE n ===`` document."""
    parts = re.split(r"=== PAGE (\d+) ===", text)
    if len(parts) == 1:
        return [(1, ln.strip()) for ln in text.splitlines() if ln.strip()]
    out = []
    for i in range(1, len(parts) - 1, 2):
        page = int(parts[i])
        for ln in parts[i + 1].splitlines():
            if ln.strip():
                out.append((page, ln.strip()))
    return out or [(1, text.strip())]


def find_evidence(field: str, value: str, lines: list[tuple[int, str]]) -> tuple[int | None, str | None]:
    compact_value = _compact(value)
    hints = LABEL_HINTS.get(field, (field.replace("_", " "),))
    best: tuple[int, int, int | None, str | None] = (0, 0, None, None)
    for page, line in lines:
        low = line.lower()
        compact_line = _compact(line)
        haystack = compact_line if field in ("subtotal", "tax", "total", "discount", "shipping",
                                             "invoice_number", "currency") else low
        needle = compact_value if haystack is compact_line else str(value).lower()
        if not needle or needle not in haystack:
            continue
        score = 1 + sum(1 for hint in hints if hint in low)
        if score > best[0]:
            best = (score, score, page, line[:300])
    return best[2], best[3]


def _field(name: str, value, lines, confidence: float = 0.9) -> dict:
    if value in (None, ""):
        return {"value": None, "confidence": 0.0, "page": None, "evidence": None}
    value = str(value)
    page, evidence = find_evidence(name, value, lines)
    return {"value": value, "confidence": confidence if evidence else 0.0,
            "page": page, "evidence": evidence}


def _line_item(item: dict, lines) -> dict:
    description = item.get("description")
    amount = item.get("amount")
    page, evidence = (None, None)
    for candidate in (amount, description):
        if candidate:
            page, evidence = find_evidence("line_items", str(candidate), lines)
            if evidence:
                break
    return {
        "description": description,
        "quantity": str(item["quantity"]) if item.get("quantity") is not None else None,
        "unit_price": str(item["unit_price"]) if item.get("unit_price") is not None else None,
        "amount": str(amount) if amount is not None else None,
        "page": page,
        "evidence": evidence,
    }


def build_example(data_path: Path, truth_path: Path, settings: Settings, system: str) -> dict | None:
    truth = json.loads(truth_path.read_text(encoding="utf-8"))
    invoices = truth.get("invoices") or []
    if len(invoices) != 1:
        return None                        # multi-invoice files need segmentation-aware targets
    try:
        ingested = ingest_file(data_path, settings=settings)
    except IngestionError:
        return None
    pages = {int(p.page_no): (p.text or "") for p in ingested.pages if not p.failed}
    if not pages:
        return None
    document_text = render_segment_text(pages, sorted(pages))
    lines = _line_locations(document_text)

    gt = invoices[0]
    truth_fields = gt.get("fields") or {}
    fields = {name: _field(name, truth_fields.get(name), lines) for name in FIELD_NAMES}
    target = {
        "document_type": truth.get("document_type") or "invoice",
        "fields": fields,
        "line_items": [_line_item(item, lines) for item in (gt.get("line_items") or [])],
        "notes": [],
    }
    return {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"<document>\n{document_text}\n</document>"},
            {"role": "assistant", "content": json.dumps(target, separators=(",", ":"))},
        ],
        "meta": {"source": data_path.name},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build fine-tuning JSONL from a labeled dataset")
    parser.add_argument("--dataset", default="eval/dataset/train")
    parser.add_argument("--out", default="eval/dataset/train.jsonl")
    parser.add_argument("--ocr-dpi", type=int, default=150)
    parser.add_argument("--prompt-version", default="extract_v1.md",
                        help="prompt file under app/prompts used as the system message")
    args = parser.parse_args()

    prompt_path = Path(__file__).resolve().parents[2] / "app" / "prompts" / args.prompt_version
    if not prompt_path.exists():
        raise SystemExit(f"prompt not found: {prompt_path}")
    settings = Settings(ocr_dpi=args.ocr_dpi, prompt_version=args.prompt_version)
    system = prompt_path.read_text(encoding="utf-8")
    directory = Path(args.dataset)
    examples, skipped = [], 0
    for data_path in sorted(directory.iterdir()):
        if data_path.suffix.lower() not in DATA_SUFFIXES:
            continue
        truth_path = data_path.with_suffix(".json")
        if not truth_path.exists():
            continue
        example = build_example(data_path, truth_path, settings, system)
        if example is None:
            skipped += 1
            continue
        examples.append(example)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for example in examples:
            fh.write(json.dumps(example, ensure_ascii=False) + "\n")
    print(f"wrote {len(examples)} examples to {out} (skipped {skipped})")


if __name__ == "__main__":
    main()
