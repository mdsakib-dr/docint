"""Structured search parameters shared by keyword/semantic/hybrid retrievers."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass
class SearchParams:
    q: str | None = None
    supplier: str | None = None
    customer: str | None = None
    invoice_number: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    min_total: Decimal | None = None
    max_total: Decimal | None = None
    currency: str | None = None
    review_status: str | None = None
    document_status: str | None = None

    @property
    def has_filters(self) -> bool:
        return any([self.supplier, self.customer, self.invoice_number, self.date_from,
                    self.date_to, self.min_total, self.max_total, self.currency,
                    self.review_status, self.document_status])

    @property
    def matched_by_filter(self) -> list[str]:
        return ["filter"] if self.has_filters else []
