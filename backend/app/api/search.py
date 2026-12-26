"""Search endpoint (keyword / semantic / hybrid)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.api.errors import ApiError
from app.config import get_settings
from app.search.params import SearchParams
from app.search.service import run_search

router = APIRouter(tags=["search"])


@router.get("/search")
def search(
    q: str | None = Query(None, max_length=500),
    mode: str = Query("hybrid", pattern="^(keyword|semantic|hybrid)$"),
    supplier: str | None = None,
    customer: str | None = None,
    invoice_number: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    min_total: str | None = Query(None, pattern=r"^-?[0-9]+(\.[0-9]+)?$"),
    max_total: str | None = Query(None, pattern=r"^-?[0-9]+(\.[0-9]+)?$"),
    currency: str | None = Query(None, min_length=3, max_length=3),
    review_status: str | None = None,
    document_status: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
):
    if review_status and review_status not in {"ok", "needs_review", "corrected", "approved"}:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown review_status.",
                       {"fields": {"review_status": "invalid"}})
    if document_status and document_status not in {"uploaded", "queued", "processing", "processed",
                                                   "needs_review", "failed", "reviewed"}:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown document_status.",
                       {"fields": {"document_status": "invalid"}})

    def monetary(value: str | None, name: str) -> Decimal | None:
        if value is None:
            return None
        try:
            return Decimal(value)
        except InvalidOperation:
            raise ApiError(422, "VALIDATION_ERROR", f"{name} must be a decimal string.")

    params = SearchParams(
        q=(q or "").strip() or None,
        supplier=supplier, customer=customer, invoice_number=invoice_number,
        date_from=date_from, date_to=date_to,
        min_total=monetary(min_total, "min_total"), max_total=monetary(max_total, "max_total"),
        currency=currency, review_status=review_status, document_status=document_status,
    )
    return run_search(session, get_settings(), params, mode, limit, offset)
