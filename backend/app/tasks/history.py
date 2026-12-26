"""Processing-history helper: one row per stage attempt with duration + error."""
from __future__ import annotations

import time
from contextlib import contextmanager

from sqlalchemy.orm import Session

from app.db.models import Document, ProcessingHistory


@contextmanager
def stage(session: Session, document: Document, name: str, detail: dict | None = None):
    """Record start/finish of a pipeline stage on the session."""
    row = ProcessingHistory(
        document_id=document.id,
        attempt=max(document.attempts, 1),
        stage=name,
        status="started",
        detail=detail or {},
    )
    session.add(row)
    session.flush()
    started = time.perf_counter()
    try:
        yield row
    except Exception as e:
        row.status = "failed"
        row.error_code = getattr(e, "code", type(e).__name__)
        row.duration_ms = int((time.perf_counter() - started) * 1000)
        session.flush()
        raise
    else:
        row.status = "succeeded"
        row.duration_ms = int((time.perf_counter() - started) * 1000)
        session.flush()
