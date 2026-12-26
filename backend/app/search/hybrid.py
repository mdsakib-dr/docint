"""Hybrid search: merge keyword + semantic with reciprocal rank fusion (RRF)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import Settings
from app.search.keyword import keyword_search
from app.search.params import SearchParams
from app.search.semantic import semantic_search

RRF_K = 60


def _key(hit: dict) -> tuple:
    if hit.get("invoice_id"):
        return ("invoice", hit["invoice_id"])
    return ("page", hit["document_id"], hit.get("page_no"))


def hybrid_search(session: Session, settings: Settings, params: SearchParams,
                  limit: int, offset: int) -> dict:
    keyword = keyword_search(session, params, limit=max(limit, 20) * 2, offset=0)
    semantic = semantic_search(session, settings, params, limit=max(limit, 20) * 2, offset=0)

    merged: dict[tuple, dict] = {}
    scores: dict[tuple, float] = {}
    for rank, hit in enumerate(keyword["items"]):
        key = _key(hit)
        merged[key] = dict(hit)
        scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
    for rank, hit in enumerate(semantic["items"]):
        key = _key(hit)
        if key in merged:
            sources = list(dict.fromkeys(merged[key]["matched_by"] + hit["matched_by"]))
            merged[key]["matched_by"] = sources
            if not merged[key].get("snippet"):
                merged[key]["snippet"] = hit.get("snippet")
        else:
            merged[key] = dict(hit)
        scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)

    items = []
    for key, hit in merged.items():
        hit["score"] = round(scores[key], 6)
        items.append(hit)
    items.sort(key=lambda h: h["score"], reverse=True)
    return {"items": items[offset:offset + limit], "total": len(items), "mode": "hybrid"}
