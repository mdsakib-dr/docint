"""Semantic search over pgvector embeddings (cosine distance)."""
from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Document, Embedding, Invoice
from app.search.embed import embedder_for
from app.search.params import SearchParams

INVOICE_FILTERS = ("supplier", "customer", "invoice_number", "date_from", "date_to",
                   "min_total", "max_total", "currency", "review_status")


def semantic_search(session: Session, settings: Settings, params: SearchParams,
                    limit: int, offset: int) -> dict:
    empty = {"items": [], "total": 0, "mode": "semantic"}
    if not params.q:
        return empty

    query_vec = embedder_for(settings).embed([params.q])[0]
    distance = Embedding.embedding.cosine_distance(query_vec)
    stmt = (
        select(Embedding, Invoice, Document, distance.label("distance"))
        .outerjoin(Invoice, Embedding.invoice_id == Invoice.id)
        .join(Document, Embedding.document_id == Document.id)
        .where(or_(Embedding.invoice_id.is_(None), Invoice.superseded_at.is_(None)))
    )
    invoice_level_filters = any(getattr(params, name) for name in INVOICE_FILTERS)
    if invoice_level_filters:
        stmt = stmt.where(Embedding.invoice_id.is_not(None))
    if params.has_filters:
        from app.search.keyword import apply_filters
        stmt = apply_filters(stmt, params)

    try:
        rows = session.execute(stmt.order_by(distance).limit(max(limit * 5, 50))).all()
    except Exception:
        # pgvector unavailable (e.g. a unit-test database) -> no semantic hits.
        return empty

    grouped: dict = {}
    for emb, invoice, document, dist in rows:
        similarity = 1.0 - float(dist)
        if similarity < settings.min_semantic_score:
            continue
        key = ("inv", str(invoice.id)) if invoice else ("page", str(document.id), emb.page_no)
        best = grouped.get(key)
        if best is None or similarity > best[0]:
            grouped[key] = (similarity, emb, invoice, document)

    items = []
    matched_by = params.matched_by_filter + ["semantic"]
    for similarity, emb, invoice, document in grouped.values():
        items.append({
            "invoice_id": str(invoice.id) if invoice else None,
            "document_id": str(document.id),
            "filename": document.filename,
            "page_no": emb.page_no,
            "invoice_number": invoice.invoice_number if invoice else None,
            "supplier_name": invoice.supplier_name if invoice else None,
            "invoice_date": invoice.invoice_date.isoformat() if invoice and invoice.invoice_date else None,
            "total": str(invoice.total) if invoice and invoice.total is not None else None,
            "currency": invoice.currency if invoice else None,
            "review_status": invoice.review_status if invoice else None,
            "score": round(similarity, 6),
            "matched_by": matched_by,
            "snippet": emb.chunk_text[:400],
        })

    # One hit per document: an invoice hit wins over its page chunks.
    docs_with_invoice = {h["document_id"] for h in items if h["invoice_id"]}
    items = [h for h in items if h["invoice_id"] or h["document_id"] not in docs_with_invoice]
    items.sort(key=lambda h: h["score"], reverse=True)
    return {"items": items[offset:offset + limit], "total": len(items), "mode": "semantic"}
