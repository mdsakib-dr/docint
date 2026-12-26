"""Celery task entry points.

The pipeline itself lives in ``app.tasks.pipeline``; these tasks are thin
adapters that own retry policy. Retries happen only for retryable error codes.
"""
from __future__ import annotations

import uuid

from app.tasks.celery_app import celery_app
from app.tasks.pipeline import run_pipeline, _extract_text, _upsert_pages
from app.db.models import Document
from app.db.session import session_scope
from app.config import get_settings
from app.ingestion import IngestionError, ingest_file


@celery_app.task(bind=True, name="process_document", max_retries=3)
def process_document(self, document_id: str, from_stage: str | None = None) -> dict:
    outcome = run_pipeline(uuid.UUID(document_id), from_stage=from_stage)
    if outcome.status == "failed" and outcome.retryable and self.request.retries < 3:
        raise self.retry(countdown=min(60, 2 ** (self.request.retries + 1)))
    return {"status": outcome.status, "error_code": outcome.error_code}


@celery_app.task(name="extract_text_chunk")
def extract_text_chunk(document_id: str, start_page: int, end_page: int) -> dict:
    """Ingest one page range and upsert its pages (used for very large PDFs)."""
    settings = get_settings()
    with session_scope() as session:
        document = session.get(Document, uuid.UUID(document_id))
        if document is None:
            return {"ok": False, "error": "FILE_NOT_FOUND"}
        try:
            result = ingest_file(document.storage_path, original_name=document.filename,
                                 settings=settings, start_page=start_page, end_page=end_page)
            _upsert_pages(session, document, result)
            document.page_count = result.page_count
            return {"ok": True, "pages": len(result.pages)}
        except IngestionError as e:
            return {"ok": False, "error": e.code}


@celery_app.task(bind=True, name="run_reconciliation", max_retries=1)
def run_reconciliation_task(self, run_id: str) -> dict:
    from app.reconcile.service import run_reconciliation

    with session_scope() as session:
        run = run_reconciliation(session, uuid.UUID(run_id))
        return {"status": run.status, "summary": run.summary}
