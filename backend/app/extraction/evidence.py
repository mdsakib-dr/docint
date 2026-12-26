"""Anti-hallucination evidence check.

Rule (spec 05 §5): a non-null field is only accepted when its evidence quote
appears in the page text AND the value appears inside that quote. Final
confidence is ``min(model_conf, evidence_score) * ocr_factor * ambiguity_factor``.
Anything that fails becomes ``null`` with the model's value kept for debugging.
"""
from __future__ import annotations

import re
from decimal import Decimal

from app.extraction.models import AMOUNT_FIELDS, FIELD_NAMES, InvoiceDraft
from app.extraction.normalize import (
    norm_number,
    norm_supplier,
    normalize_evidence_text,
    parse_amount,
    parse_date,
)

_NUMBER_TOKEN = re.compile(r"-?\d[\d\s.,]*\d|-?\d")
_DATE_TOKEN = re.compile(r"\d{1,4}[./-]\d{1,2}[./-]\d{1,4}|\d{1,2}\s+[A-Za-z]+\s+\d{2,4}")
_OCR_CONF_FLOOR = 0.5
_AMBIGUITY_WARNINGS = {"AMOUNT_AMBIGUOUS", "DATE_AMBIGUOUS", "CURRENCY_AMBIGUOUS"}


def _locs(evidence: str, texts: dict[int, str]) -> tuple[int | None, float]:
    """Return (page, evidence_score) for the first page containing the evidence."""
    for page, text in texts.items():
        if text and evidence in text:
            return page, 1.0
    norm_evidence = normalize_evidence_text(evidence)
    if not norm_evidence:
        return None, 0.0
    for page, text in texts.items():
        if norm_evidence in normalize_evidence_text(text):
            return page, 0.8
    return None, 0.0


def _amount_in_evidence(value: str, evidence: str) -> bool:
    try:
        target = Decimal(value)
    except Exception:
        return False
    for token in _NUMBER_TOKEN.findall(evidence):
        parsed, _ = parse_amount(token)
        if parsed is not None and parsed == target:
            return True
    # Allow the number to be written with a different decimal convention.
    return _amount_in_evidence_loose(target, evidence)


def _amount_in_evidence_loose(target: Decimal, evidence: str) -> bool:
    digits = str(target).replace("-", "").replace(".", "")
    compact = re.sub(r"\D", "", evidence)
    return bool(digits) and digits in compact


def _date_in_evidence(value: str, evidence: str) -> bool:
    try:
        target = parse_date(value)[0]
    except Exception:
        return False
    if target is None:
        return False
    for token in _DATE_TOKEN.findall(evidence):
        for hint in (None, True, False):
            parsed, _ = parse_date(token, hint)
            if parsed == target:
                return True
    return False


def _value_in_evidence(name: str, value: str, evidence: str, document_type: str) -> bool:
    if name in AMOUNT_FIELDS:
        return _amount_in_evidence(value, evidence)
    if name == "invoice_date":
        return _date_in_evidence(value, evidence)
    if name == "currency":
        return value.upper() in evidence.upper()
    if name == "invoice_number":
        return norm_number(value) in norm_number(evidence)
    if name in ("supplier_name", "customer_name"):
        return norm_supplier(value) in norm_supplier(evidence) or value.lower() in evidence.lower()
    return normalize_evidence_text(value) in normalize_evidence_text(evidence)


def _ocr_factor(page_no: int | None, pages: dict[int, object]) -> float:
    page = pages.get(page_no) if page_no is not None else None
    conf = getattr(page, "ocr_confidence", None)
    method = getattr(page, "method", None)
    if method == "ocr" and conf is not None:
        return max(_OCR_CONF_FLOOR, conf / 100.0)
    return 1.0


def _ambiguity_factor(warnings: list[str]) -> float:
    return 0.7 if _AMBIGUITY_WARNINGS.intersection(warnings) else 1.0


def apply_evidence_check(draft: InvoiceDraft, pages: dict[int, object]) -> InvoiceDraft:
    """Mutate ``draft`` in place, rejecting unsupported values (returns it too)."""
    texts = {no: getattr(p, "text", "") or "" for no, p in pages.items()}

    for name in FIELD_NAMES:
        f = draft.fields[name]
        if f.source != "llm" or f.value in (None, ""):
            continue

        evidence = (f.evidence or "").strip()
        if not evidence:
            _reject(f, "evidence_not_found")
            continue

        page_no, score = _locs(evidence, texts)
        if score == 0.0:
            _reject(f, "evidence_not_found")
            continue

        # Prefer the model's stated page when it genuinely contains the quote.
        if f.page not in texts or (texts.get(f.page) and evidence not in texts[f.page]):
            f.page = page_no

        if not _value_in_evidence(name, f.value, evidence, draft.document_type):
            _reject(f, "value_not_in_evidence")
            continue

        f.evidence_ok = True
        factor = _ocr_factor(f.page, pages) * _ambiguity_factor(f.warnings)
        f.confidence = round(min(float(f.confidence or 0.0), score) * factor, 4)

    # Line items: keep the line, but only retain numbers whose evidence is real.
    for item in draft.line_items:
        if not item.evidence:
            continue
        page_no, score = _locs(item.evidence, texts)
        if score == 0.0:
            item.evidence = None
            continue
        if item.page not in texts:
            item.page = page_no
    return draft


def _reject(field, reason: str) -> None:
    field.rejected_value = field.value
    field.value = None
    field.confidence = 0.0
    field.evidence_ok = False
    field.reason = reason
    if "EVIDENCE_REJECTED" not in field.warnings:
        field.warnings.append("EVIDENCE_REJECTED")
