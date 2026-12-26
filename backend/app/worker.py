"""Celery worker entry point: `celery -A app.worker.celery_app worker`.

The Celery app lives in ``app.tasks.celery_app`` to avoid import cycles; this
module re-exports it and registers the task modules.
"""
from app.tasks.celery_app import celery_app
import app.tasks.process  # noqa: F401  (registers tasks)

__all__ = ["celery_app"]
