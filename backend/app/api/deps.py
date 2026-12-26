"""Shared API dependencies/helpers."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.config import get_settings
from app.db.models import Document
from app.db.session import get_session

__all__ = ["get_session", "parse_uuid", "get_document", "enqueue", "require_api_key"]


def parse_uuid(value: str, what: str = "id") -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        raise ApiError(404, "NOT_FOUND", f"{what} was not found")


def get_document(document_id: str, session: Session = Depends(get_session)) -> Document:
    document = session.get(Document, parse_uuid(document_id, "Document"))
    if document is None:
        raise ApiError(404, "NOT_FOUND", "Document was not found")
    return document


def enqueue(task: Any, *args, **kwargs) -> None:
    """Enqueue a Celery task, translating broker failures to 503."""
    try:
        task.delay(*args, **kwargs)
    except Exception as e:                          # kombu connection errors etc.
        raise ApiError(503, "DEPENDENCY_DOWN", f"Background queue unavailable: {e}")


def require_api_key(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    """Global auth check (disabled when ``API_KEY`` is empty)."""
    settings = get_settings()
    if not settings.api_key:
        return
    if "/health" in request.url.path:
        return
    if x_api_key != settings.api_key:
        raise ApiError(401, "UNAUTHORIZED", "Missing or invalid X-API-Key header.")
