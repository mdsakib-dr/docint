"""Search dispatcher."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import Settings
from app.search.hybrid import hybrid_search
from app.search.keyword import keyword_search
from app.search.params import SearchParams
from app.search.semantic import semantic_search


def run_search(session: Session, settings: Settings, params: SearchParams,
               mode: str, limit: int, offset: int) -> dict:
    mode = (mode or "hybrid").lower()
    if not params.q:
        # Semantic/hybrid without text have nothing to rank; filters still work.
        return keyword_search(session, params, limit, offset)
    if mode == "keyword":
        return keyword_search(session, params, limit, offset)
    if mode == "semantic":
        result = semantic_search(session, settings, params, limit, offset)
        if not result["items"] and params.has_filters:
            result = keyword_search(session, params, limit, offset)
        return result
    return hybrid_search(session, settings, params, limit, offset)
