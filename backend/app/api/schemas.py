"""Pydantic request bodies for the API."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LineItemPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str | None = None
    quantity: str | None = None
    unit_price: str | None = None
    amount: str | None = None


class InvoicePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_number: str | None = None
    invoice_date: str | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: str | None = None
    tax: str | None = None
    total: str | None = None
    currency: str | None = None
    discount: str | None = None
    shipping: str | None = None
    document_type: Literal["invoice", "credit_note", "receipt", "other"] | None = None
    line_items: list[LineItemPatch] | None = None
    corrected_by: str = "user"


class ReprocessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_stage: Literal["extract_text", "segment", "extract", "validate"] | None = None
    force: bool = False


class ReconScope(BaseModel):
    document_ids: list[str] = Field(default_factory=list)
    invoice_ids: list[str] = Field(default_factory=list)


class ReconciliationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["pdf_pdf", "pdf_excel"]
    left: ReconScope
    right: ReconScope


class AcknowledgeRequest(BaseModel):
    note: str | None = None


class AgentQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)
