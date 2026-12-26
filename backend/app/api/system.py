"""System endpoints: health/readiness and dashboard stats."""
from __future__ import annotations

import statistics

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.api.errors import ApiError
from app.config import get_settings
from app.db.models import Document, Invoice
from app.ingestion import SUPPORTED_EXTENSIONS

router = APIRouter(tags=["system"])


@router.get("/health")
def health():
    settings = get_settings()
    return {
        "status": "ok",
        "supported_extensions": SUPPORTED_EXTENSIONS,
        "max_upload_mb": settings.max_upload_mb,
    }


@router.get("/health/ready")
def ready(session: Session = Depends(get_session)):
    try:
        session.execute(text("SELECT 1"))
    except Exception as e:
        raise ApiError(503, "DB_UNAVAILABLE", f"Database is not reachable: {e}")
    try:
        import redis
        redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=1).ping()
    except Exception as e:
        raise ApiError(503, "REDIS_UNAVAILABLE", f"Redis is not reachable: {e}")
    return {"status": "ready"}


@router.get("/stats")
def stats(session: Session = Depends(get_session)):
    by_status = dict(session.execute(
        select(Document.status, func.count()).group_by(Document.status)
    ).all())
    needing_review = int(session.scalar(
        select(func.count()).select_from(Invoice).where(
            Invoice.superseded_at.is_(None), Invoice.review_status == "needs_review")
    ) or 0)
    durations = [
        (doc.processed_at - doc.uploaded_at).total_seconds()
        for doc in session.scalars(
            select(Document).where(Document.processed_at.is_not(None))
        ).all()
        if doc.processed_at and doc.uploaded_at
    ]
    return {
        "documents_by_status": {str(k): int(v) for k, v in by_status.items()},
        "invoices_needing_review": needing_review,
        "median_processing_seconds": round(statistics.median(durations), 2) if durations else None,
    }
