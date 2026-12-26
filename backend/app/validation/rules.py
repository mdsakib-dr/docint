"""Deterministic validation rules (spec 06).

The LLM extracts; this module judges. ``validate_draft`` is a pure function
``Invoice -> list[Finding]`` so every rule is trivially unit-testable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.extraction.models import AMOUNT_FIELDS, FIELD_NAMES, ExtractedField, InvoiceDraft, LineItemDraft
from app.extraction.normalize import norm_number, norm_supplier
from app.validation import currency as currency_mod

ZERO = Decimal("0")
MAX_REASONABLE = Decimal("1000000000")


@dataclass
class Finding:
    rule: str
    field: str | None
    severity: str                    # info | warning | error
    message: str
    context: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def tol(n: int, dp: int) -> Decimal:
    unit = Decimal(1).scaleb(-dp)
    return max(unit, (unit / 2) * max(n, 1))


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def _fmt(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def _has_more_decimals(value: Decimal, dp: int) -> bool:
    try:
        return value != value.quantize(Decimal(1).scaleb(-dp))
    except Exception:
        return False


def _line_amount(item: LineItemDraft) -> Decimal | None:
    return _dec(item.amount)


def _line_total(lines: list[LineItemDraft]) -> Decimal:
    total = ZERO
    for item in lines:
        amount = _dec(item.amount)
        if amount is not None:
            total += amount
    return total


class _Invoice:
    """Read-only view over an InvoiceDraft or an ORM invoice."""

    def __init__(self, src: Any):
        self.src = src
        raw_fields = getattr(src, "fields", {}) or {}
        self.fields: dict[str, ExtractedField] = {}
        for name, value in raw_fields.items():
            if isinstance(value, ExtractedField):
                self.fields[name] = value
            elif isinstance(value, dict):
                self.fields[name] = ExtractedField(
                    value=value.get("value"),
                    confidence=float(value.get("confidence") or 0.0),
                    page=value.get("page"),
                    evidence=value.get("evidence"),
                    evidence_ok=value.get("evidence_ok"),
                    source=value.get("source") or "llm",
                    reason=value.get("reason"),
                    rejected_value=value.get("rejected_value"),
                    warnings=list(value.get("warnings") or []),
                )
        self.document_type = getattr(src, "document_type", "invoice") or "invoice"
        self.line_items = list(getattr(src, "line_items", []) or [])
        self.warnings = list(getattr(src, "warnings", []) or [])
        self.failed_pages = list(getattr(src, "failed_pages", []) or [])

    def value(self, name: str) -> str | None:
        # ORM rows: typed columns are the current value. Drafts: use provenance.
        v = getattr(self.src, name, None)
        if v is not None and not isinstance(v, dict):
            return str(v)
        f = self.fields.get(name)
        return f.value if f and f.value not in (None, "") else None

    def field(self, name: str) -> ExtractedField | None:
        f = self.fields.get(name)
        return f if isinstance(f, ExtractedField) else None

    def dec(self, name: str) -> Decimal | None:
        return _dec(self.value(name))

    def as_date(self, name: str) -> date | None:
        v = self.value(name)
        if not v:
            return None
        try:
            return date.fromisoformat(v[:10])
        except ValueError:
            return None

    def warnings_for(self, name: str) -> list[str]:
        f = self.field(name)
        return list(f.warnings) if f else []


# ---------------------------------------------------------------------------
# rule groups
# ---------------------------------------------------------------------------
def _completeness(inv: _Invoice) -> list[Finding]:
    out: list[Finding] = []
    v = inv.value

    if not v("invoice_number") and inv.document_type != "receipt":
        out.append(Finding("MISSING_INVOICE_NUMBER", "invoice_number", "error",
                           "Invoice number is missing."))
    if not v("invoice_date"):
        out.append(Finding("MISSING_DATE", "invoice_date", "error", "Invoice date is missing."))
    if not v("supplier_name"):
        out.append(Finding("MISSING_SUPPLIER", "supplier_name", "error", "Supplier name is missing."))
    if not v("customer_name"):
        out.append(Finding("MISSING_CUSTOMER", "customer_name", "warning",
                           "Customer name is missing (common on receipts)."))
    if not v("total"):
        out.append(Finding("MISSING_TOTAL", "total", "error", "Invoice total is missing."))
    if not v("currency"):
        out.append(Finding("MISSING_CURRENCY", "currency", "warning", "Currency is missing."))
    if not v("subtotal"):
        out.append(Finding("MISSING_SUBTOTAL", "subtotal", "info",
                           "Subtotal is missing, arithmetic cannot be fully checked."))
    if not v("tax"):
        out.append(Finding("MISSING_TAX", "tax", "info", "Tax is missing, arithmetic cannot be fully checked."))
    if not inv.line_items:
        out.append(Finding("NO_LINE_ITEMS", "line_items", "warning", "Invoice has no line items."))
    return out


def _sanity(inv: _Invoice, today: date) -> list[Finding]:
    out: list[Finding] = []
    v = inv.value
    dp = currency_mod.decimals(v("currency"))
    is_credit = inv.document_type == "credit_note"

    subtotal, tax, total = inv.dec("subtotal"), inv.dec("tax"), inv.dec("total")
    for name, amount in (("subtotal", subtotal), ("tax", tax), ("total", total)):
        if amount is not None and amount < 0 and not is_credit:
            out.append(Finding("NEGATIVE_AMOUNT", name, "error",
                               f"{name.title()} is negative on a non-credit-note.",
                               {"actual": _fmt(amount)}))
    if total is not None and total == 0:
        out.append(Finding("ZERO_TOTAL", "total", "warning", "Invoice total is zero."))
    for name in AMOUNT_FIELDS:
        amount = inv.dec(name)
        if amount is not None and _has_more_decimals(amount, dp):
            out.append(Finding("AMOUNT_PRECISION", name, "warning",
                               f"{name.title()} has more than {dp} decimal places for {v('currency') or 'the currency'}.",
                               {"actual": _fmt(amount), "expected_decimals": dp}))
    if total is not None and total > MAX_REASONABLE:
        out.append(Finding("AMOUNT_UNREASONABLE", "total", "warning", "Total is implausibly large.",
                           {"actual": _fmt(total)}))
    if subtotal is not None and tax is not None and tax > subtotal and not is_credit:
        out.append(Finding("AMOUNT_UNREASONABLE", "tax", "warning", "Tax is larger than the subtotal.",
                           {"tax": _fmt(tax), "subtotal": _fmt(subtotal)}))

    for name in AMOUNT_FIELDS:
        if "AMOUNT_AMBIGUOUS" in inv.warnings_for(name):
            out.append(Finding("AMOUNT_AMBIGUOUS", name, "warning",
                               f"{name.title()} has an ambiguous decimal separator."))

    inv_date = inv.as_date("invoice_date")
    if v("invoice_date") and inv_date is None:
        out.append(Finding("DATE_INVALID", "invoice_date", "error",
                           "Invoice date is not a real date.", {"actual": v("invoice_date")}))
    if inv_date is not None:
        if inv_date > today + timedelta(days=1):
            out.append(Finding("DATE_FUTURE", "invoice_date", "warning",
                               "Invoice date is in the future.", {"actual": inv_date.isoformat()}))
        if inv_date < today - timedelta(days=365 * 10):
            out.append(Finding("DATE_TOO_OLD", "invoice_date", "warning",
                               "Invoice date is more than 10 years old.", {"actual": inv_date.isoformat()}))
    if "DATE_AMBIGUOUS" in inv.warnings_for("invoice_date"):
        out.append(Finding("DATE_AMBIGUOUS", "invoice_date", "warning",
                           "Date format is ambiguous (dd/mm vs mm/dd)."))

    cur = v("currency")
    if cur and not currency_mod.is_iso(cur):
        out.append(Finding("CURRENCY_UNKNOWN", "currency", "error",
                           "Currency is not a valid ISO 4217 code.", {"actual": cur}))
    if "CURRENCY_AMBIGUOUS" in inv.warnings_for("currency"):
        out.append(Finding("CURRENCY_AMBIGUOUS", "currency", "warning",
                           "Currency symbol is ambiguous."))

    supplier, customer = v("supplier_name"), v("customer_name")
    if supplier and customer and norm_supplier(supplier) == norm_supplier(customer):
        out.append(Finding("SUPPLIER_EQ_CUSTOMER", "supplier_name", "warning",
                           "Supplier and customer are the same party (possible swap).",
                           {"supplier": supplier, "customer": customer}))

    number = v("invoice_number")
    if number is not None:
        alnum = norm_number(number)
        if len(alnum) < 2:
            out.append(Finding("NUMBER_FORMAT_SUSPECT", "invoice_number", "warning",
                               "Invoice number looks malformed.", {"actual": number}))

    for i, item in enumerate(inv.line_items):
        qty, unit, amount = _dec(item.quantity), _dec(item.unit_price), _dec(item.amount)
        if qty is not None and unit is not None and amount is not None:
            expected = qty * unit
            if abs(expected - amount) > tol(1, dp):
                out.append(Finding("LINE_ARITHMETIC", "line_items", "error",
                                   f"Line {i + 1}: qty x unit price does not equal the line amount.",
                                   {"expected": _fmt(expected), "actual": _fmt(amount),
                                    "delta": _fmt(amount - expected), "line": i + 1}))
        if qty is not None and qty < 0 and not is_credit:
            out.append(Finding("LINE_NEGATIVE_QTY", "line_items", "warning",
                               f"Line {i + 1} has a negative quantity.",
                               {"line": i + 1, "actual": _fmt(qty)}))
    return out


def _consistency(inv: _Invoice) -> list[Finding]:
    out: list[Finding] = []
    v = inv.value
    dp = currency_mod.decimals(v("currency"))
    subtotal, tax, total = inv.dec("subtotal"), inv.dec("tax"), inv.dec("total")
    discount = inv.dec("discount") or ZERO
    shipping = inv.dec("shipping") or ZERO
    lines = _line_total(inv.line_items)
    n = max(len(inv.line_items), 1)

    if subtotal is not None and inv.line_items:
        candidates = (lines, lines - discount, lines + shipping)
        if all(abs(c - subtotal) > tol(n, dp) for c in candidates):
            out.append(Finding("LINES_NE_SUBTOTAL", "subtotal", "error",
                               "Line items do not add up to the subtotal.",
                               {"expected": _fmt(subtotal), "actual": _fmt(lines),
                                "delta": _fmt(lines - subtotal)}))

    if subtotal is not None and tax is not None and total is not None:
        candidates = (subtotal + tax, subtotal - discount + tax + shipping)
        if all(abs(c - total) > tol(2, dp) for c in candidates):
            out.append(Finding("SUBTOTAL_TAX_NE_TOTAL", "total", "error",
                               "Subtotal + tax does not equal the total.",
                               {"expected": _fmt(subtotal + tax), "actual": _fmt(total),
                                "delta": _fmt(total - (subtotal + tax))}))
    elif subtotal is None and tax is not None and total is not None and inv.line_items:
        if abs(lines + tax - total) > tol(n, dp):
            out.append(Finding("LINES_TAX_NE_TOTAL", "total", "error",
                               "Line items + tax do not equal the total.",
                               {"expected": _fmt(lines + tax), "actual": _fmt(total),
                                "delta": _fmt(total - (lines + tax))}))

    if subtotal and subtotal > 0 and tax is not None and inv.document_type != "credit_note":
        rate = tax / subtotal
        if rate < 0 or rate > Decimal("0.35"):
            out.append(Finding("TAX_RATE_IMPLAUSIBLE", "tax", "warning",
                               "Effective tax rate is outside 0-35%.",
                               {"rate": format(rate, ".4f")}))

    rated = [(item, _dec(item.tax_rate)) for item in inv.line_items]
    if tax is not None and any(rate is not None for _, rate in rated):
        expected = ZERO
        for item, rate in rated:
            amount, r = _dec(item.amount), rate
            if amount is None or r is None:
                continue
            expected += amount * (r / 100 if r > 1 else r)
        if abs(expected - tax) > tol(max(len(rated), 1), dp):
            out.append(Finding("TAX_RATE_INCONSISTENT", "tax", "warning",
                               "Line tax rates do not add up to the document tax.",
                               {"expected": _fmt(expected), "actual": _fmt(tax),
                                "delta": _fmt(tax - expected)}))
    return out


def _quality(inv: _Invoice, review_confidence: float) -> list[Finding]:
    out: list[Finding] = []
    for name in FIELD_NAMES:
        f = inv.fields.get(name)
        if not isinstance(f, ExtractedField):
            continue
        if f.value not in (None, "") and f.confidence < review_confidence:
            out.append(Finding("LOW_CONFIDENCE_FIELD", name, "warning",
                               f"{name.replace('_', ' ').title()} was extracted with low confidence.",
                               {"confidence": f.confidence}))
        if "EVIDENCE_REJECTED" in f.warnings:
            out.append(Finding("EVIDENCE_REJECTED", name, "error",
                               f"{name.replace('_', ' ').title()} was rejected by the evidence check.",
                               {"rejected_value": f.rejected_value}))

    for warning in inv.warnings:
        if warning == "EXTRACTION_FAILED":
            out.append(Finding("EXTRACTION_FAILED", None, "error",
                               "Model extraction failed for this invoice."))
        elif warning == "PARTIAL_PAGES_FAILED" or inv.failed_pages:
            if warning == "PARTIAL_PAGES_FAILED":
                out.append(Finding("PARTIAL_PAGES_FAILED", None, "error",
                                   "Some pages of this invoice failed to process.",
                                   {"pages": inv.failed_pages}))
        elif warning in ("SEGMENT_TOO_LONG", "SEGMENTATION_FALLBACK", "INPUT_TRUNCATED"):
            out.append(Finding(warning, None, "warning",
                               warning.replace("_", " ").title() + "."))
    return out


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def validate_draft(draft: InvoiceDraft, *, today: date | None = None,
                   review_confidence: float = 0.75) -> list[Finding]:
    inv = _Invoice(draft)
    today = today or date.today()
    return (_completeness(inv) + _sanity(inv, today)
            + _consistency(inv) + _quality(inv, review_confidence))


def validate_invoice_row(invoice: Any, *, today: date | None = None,
                         review_confidence: float = 0.75) -> list[Finding]:
    """Validate an ORM invoice (typed columns + provenance fields)."""
    inv = _Invoice(invoice)
    today = today or date.today()
    return (_completeness(inv) + _sanity(inv, today)
            + _consistency(inv) + _quality(inv, review_confidence))
