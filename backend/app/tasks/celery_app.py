"""Celery application (imported by the worker and by task modules)."""
from __future__ import annotations

from celery import Celery

from app.config import get_settings

settings = get_settings()
celery_app = Celery("docint", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    task_always_eager=settings.task_always_eager,
    broker_connection_retry_on_startup=True,
    task_routes={
        "process_document": {"queue": "ingest"},
        "extract_text_chunk": {"queue": "ingest"},
        "run_reconciliation": {"queue": "llm"},
    },
)
