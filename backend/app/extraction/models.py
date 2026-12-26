"""In-memory extraction models.

These are the neutral shape produced by every extractor (LLM or spreadsheet
mapping) and consumed by evidence checking, persistence and validation. Keeping
them separate from SQLAlchemy rows makes the pure functions easy to test.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

FIELD_NAMES = (
    "invoice_number", "invoice_date", "supplier_name", "customer_name",
    "subtotal", "tax", "total", "currency", "discount", "shipping",
)
AMOUNT_FIELDS = {"subtotal", "tax", "total", "discount", "shipping"}
REQUIRED_FIELDS = ("invoice_number", "invoice_date", "supplier_name", "total")


@dataclass
class ExtractedField:
    """One field with its provenance. ``value`` is always a string or None."""

    value: str | None = None
    confidence: float = 0.0
    page: int | None = None
    evidence: str | None = None
    evidence_ok: bool | None = None
    source: str = "llm"                 # llm | sheet_mapping | user
    reason: str | None = None
    rejected_value: str | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "value": self.value,
            "confidence": self.confidence,
            "page": self.page,
            "evidence": self.evidence,
            "evidence_ok": self.evidence_ok,
            "source": self.source,
        }
        if self.reason:
            d["reason"] = self.reason
        if self.rejected_value is not None:
            d["rejected_value"] = self.rejected_value
        if self.warnings:
            d["warnings"] = list(self.warnings)
        return d

    @classmethod
    def empty(cls, source: str = "llm", reason: str = "not_found") -> "ExtractedField":
        return cls(None, 0.0, None, None, None, source, reason)


@dataclass
class LineItemDraft:
    description: str | None = None
    quantity: str | None = None
    unit_price: str | None = None
    amount: str | None = None
    page: int | None = None
    evidence: str | None = None
    tax_rate: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "description": self.description,
            "quantity": self.quantity,
            "unit_price": self.unit_price,
            "amount": self.amount,
            "page": self.page,
            "evidence": self.evidence,
            "tax_rate": self.tax_rate,
        }


@dataclass
class InvoiceDraft:
    document_type: str = "invoice"
    fields: dict[str, ExtractedField] = field(default_factory=dict)
    line_items: list[LineItemDraft] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    page_start: int | None = None
    page_end: int | None = None
    source_kind: str = "document"
    source_ref: dict[str, Any] | None = None
    extraction_model: str | None = None
    prompt_version: str | None = None
    skipped_pages: list[int] = field(default_factory=list)
    failed_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        for name in FIELD_NAMES:
            self.fields.setdefault(name, ExtractedField.empty())

    # ---- typed accessors used by validation --------------------------------
    def _value(self, name: str) -> str | None:
        f = self.fields.get(name)
        return f.value if f and f.value not in (None, "") else None

    def decimal(self, name: str) -> Decimal | None:
        v = self._value(name)
        if v is None:
            return None
        try:
            return Decimal(v)
        except Exception:
            return None

    def as_date(self, name: str) -> date | None:
        v = self._value(name)
        if not v:
            return None
        try:
            return date.fromisoformat(v[:10])
        except ValueError:
            return None

    def text(self, name: str) -> str | None:
        return self._value(name)

    def min_confidence(self) -> float:
        """Lowest confidence among non-null required fields; 0 if one is null."""
        lowest = 1.0
        for name in REQUIRED_FIELDS:
            f = self.fields[name]
            if f.value in (None, ""):
                return 0.0
            lowest = min(lowest, f.confidence)
        return round(lowest, 4)

    def evidence_rejected_fields(self) -> list[str]:
        return [n for n, f in self.fields.items() if f.warnings and "EVIDENCE_REJECTED" in f.warnings]
