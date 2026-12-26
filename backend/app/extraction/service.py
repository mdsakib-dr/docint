"""Extraction orchestration: page text -> validated-shape invoice drafts.

Two paths (spec 05 §2):
* spreadsheets -> deterministic column mapping (LLM only for unknown headers)
* PDF/images   -> segmentation + one LLM call per segment + evidence check
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.config import Settings
from app.extraction.evidence import apply_evidence_check
from app.extraction.llm import LLMError, LLMService
from app.extraction.models import AMOUNT_FIELDS, FIELD_NAMES, ExtractedField, InvoiceDraft, LineItemDraft
from app.extraction.normalize import parse_amount, parse_date, to_iso
from app.extraction.segment import Segment, segment_pages
from app.extraction.sheet_mapper import map_workbook
from app.validation import currency as currency_mod


@dataclass
class ExtractionResult:
    invoices: list[InvoiceDraft] = field(default_factory=list)
    skipped_pages: list[int] = field(default_factory=list)
    failed_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def truncate_by_page(text: str, max_chars: int) -> tuple[str, bool]:
    """Truncate at a ``=== PAGE n ===`` boundary, never mid-page."""
    if len(text) <= max_chars:
        return text, False
    marker = text.rfind("\n\n=== PAGE ", 0, max_chars)
    if marker > 0:
        return text[:marker].rstrip(), True
    return "", True


def _canonical(name: str, raw_value: Any, text: str) -> tuple[str | None, list[str]]:
    if raw_value is None:
        return None, []
    value = str(raw_value).strip()
    if not value:
        return None, []
    if name in AMOUNT_FIELDS:
        amount, warnings = parse_amount(value)
        return (format(amount, "f") if amount is not None else None), warnings
    if name == "invoice_date":
        parsed, warnings = parse_date(value)
        return to_iso(parsed), warnings
    if name == "currency":
        if currency_mod.is_iso(value):
            return value.upper(), []
        for symbol in (*currency_mod.SYMBOL_TO_CODE, *currency_mod.AMBIGUOUS_SYMBOLS):
            if symbol in value:
                code = currency_mod.resolve_symbol(symbol, text)
                return code, ([] if code else ["CURRENCY_AMBIGUOUS"])
        return None, ["CURRENCY_UNKNOWN"]
    return value[:300], []


def _draft_from_raw(raw: dict[str, Any], segment: Segment, pages: dict[int, Any],
                    model: str, prompt_version: str) -> InvoiceDraft:
    draft = InvoiceDraft(
        document_type=raw.get("document_type") or "invoice",
        page_start=segment.page_start,
        page_end=segment.page_end,
        extraction_model=model,
        prompt_version=prompt_version,
        notes=list(raw.get("notes") or []),
        warnings=list(segment.warnings),
    )
    for name in FIELD_NAMES:
        rf = (raw.get("fields") or {}).get(name) or {}
        value, warnings = _canonical(name, rf.get("value"), segment.text)
        draft.fields[name] = ExtractedField(
            value=value,
            confidence=float(rf.get("confidence") or 0.0),
            page=rf.get("page"),
            evidence=rf.get("evidence"),
            source="llm",
            reason=None if value is not None else "not_found",
            warnings=warnings,
        )
    for item in raw.get("line_items") or []:
        qty, _ = _canonical("subtotal", item.get("quantity"), segment.text)
        unit, _ = _canonical("subtotal", item.get("unit_price"), segment.text)
        amount, _ = _canonical("subtotal", item.get("amount"), segment.text)
        draft.line_items.append(LineItemDraft(
            description=(item.get("description") or None),
            quantity=qty,
            unit_price=unit,
            amount=amount,
            page=item.get("page"),
            evidence=item.get("evidence"),
        ))
    return draft


def _empty_failed_draft(segment: Segment, model: str, code: str) -> InvoiceDraft:
    draft = InvoiceDraft(page_start=segment.page_start, page_end=segment.page_end,
                         extraction_model=model, warnings=["EXTRACTION_FAILED"])
    draft.notes.append(f"extraction failed: {code}")
    return draft


def _score(draft: InvoiceDraft) -> tuple[int, float]:
    """Rank escalated versions: fewer consistency errors first, then confidence."""
    try:
        from app.validation.rules import validate_draft
        consistency = {"LINES_NE_SUBTOTAL", "SUBTOTAL_TAX_NE_TOTAL", "LINES_TAX_NE_TOTAL"}
        errors = sum(1 for f in validate_draft(draft)
                     if f.severity == "error" and f.rule in consistency)
    except Exception:
        errors = 0
    return errors, -draft.min_confidence()


def _extract_segment(segment: Segment, pages: dict[int, Any], llm: LLMService,
                     settings: Settings) -> InvoiceDraft:
    text, truncated = truncate_by_page(segment.text, settings.max_llm_input_chars)
    if truncated:
        segment.warnings.append("INPUT_TRUNCATED")
        text = text + "\n\n[...document truncated...]"

    try:
        raw = llm.extract_invoice(text)
    except LLMError as e:
        return _empty_failed_draft(segment, llm.provider.model, e.code)

    draft = _draft_from_raw(raw, segment, pages, llm.provider.model, settings.prompt_version)

    # One escalation call for low-confidence / arithmetically inconsistent results.
    escalate_model = settings.llm_model_escalate
    if (escalate_model and llm.provider.name == "openai_compat"
            and escalate_model.startswith("claude-")):
        escalate_model = ""       # don't send an Anthropic model name to a non-Anthropic endpoint
    if escalate_model and llm.provider.name != "heuristic" and not truncated:
        error_count, neg_conf = _score(draft)
        if -neg_conf < settings.escalate_below or error_count > 0:
            try:
                raw2 = llm.extract_invoice(text, model=escalate_model)
                draft2 = _draft_from_raw(raw2, segment, pages, escalate_model,
                                         settings.prompt_version)
                if _score(draft2) < _score(draft):
                    draft = draft2
            except LLMError:
                pass

    apply_evidence_check(draft, pages)
    failed = [no for no in segment.pages if getattr(pages.get(no), "method", "") == "failed"]
    draft.failed_pages = failed
    if failed:
        draft.warnings.append("PARTIAL_PAGES_FAILED")
    return draft


def extract_document(pages: list, kind: str, llm: LLMService,
                     settings: Settings) -> ExtractionResult:
    """Turn ingested pages into invoice drafts (ready for persistence + validation)."""
    failed_pages = [int(p.page_no) for p in pages if getattr(p, "method", "") == "failed"]

    if kind in ("spreadsheet", "csv"):
        drafts = map_workbook(pages, llm=llm)
        for draft in drafts:
            draft.prompt_version = settings.prompt_version
            draft.extraction_model = llm.provider.model
        return ExtractionResult(drafts, [], failed_pages)

    seg_result = segment_pages(pages, settings.max_segment_pages)
    page_map = {int(p.page_no): p for p in pages}
    drafts: list[InvoiceDraft] = []
    for segment in seg_result.segments:
        segment_pages_map = {no: page_map[no] for no in segment.pages if no in page_map}
        drafts.append(_extract_segment(segment, segment_pages_map, llm, settings))
    return ExtractionResult(drafts, seg_result.skipped_pages, failed_pages, seg_result.warnings)
