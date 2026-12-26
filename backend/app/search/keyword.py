"""Keyword search: structured filters + Postgres full-text with fuzzy fallback."""
from __future__ import annotations

import html

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentPage, Invoice
from app.extraction.normalize import norm_number
from app.search.params import SearchParams


def _sanitize_snippet(snippet: str | None) -> str | None:
    """Escape OCR text, then re-allow only the <mark> tags we added."""
    if snippet is None:
        return None
    escaped = html.escape(snippet)
    return escaped.replace("&lt;mark&gt;", "<mark>").replace("&lt;/mark&gt;", "</mark>")


def apply_filters(stmt, params: SearchParams):
    """Apply structured AND filters to a select over (Invoice, Document)."""
    if params.supplier:
        stmt = stmt.where(or_(
            Invoice.supplier_name.ilike(f"%{params.supplier}%"),
            func.similarity(Invoice.supplier_name, params.supplier) >= 0.3,
        ))
    if params.customer:
        stmt = stmt.where(Invoice.customer_name.ilike(f"%{params.customer}%"))
    if params.invoice_number:
        normal = norm_number(params.invoice_number)
        stmt = stmt.where(or_(
            Invoice.norm_number == normal,
            Invoice.invoice_number.ilike(f"%{params.invoice_number}%"),
        ))
    if params.date_from:
        stmt = stmt.where(Invoice.invoice_date >= params.date_from)
    if params.date_to:
        stmt = stmt.where(Invoice.invoice_date <= params.date_to)
    if params.min_total is not None:
        stmt = stmt.where(Invoice.total >= params.min_total)
    if params.max_total is not None:
        stmt = stmt.where(Invoice.total <= params.max_total)
    if params.currency:
        stmt = stmt.where(func.upper(Invoice.currency) == params.currency.upper())
    if params.review_status:
        stmt = stmt.where(Invoice.review_status == params.review_status)
    if params.document_status:
        stmt = stmt.where(Document.status == params.document_status)
    return stmt


def _hit(invoice: Invoice | None, document: Document, *, page_no: int | None,
         score: float, matched_by: list[str], snippet: str | None) -> dict:
    return {
        "invoice_id": str(invoice.id) if invoice else None,
        "document_id": str(document.id),
        "filename": document.filename,
        "page_no": page_no,
        "invoice_number": invoice.invoice_number if invoice else None,
        "supplier_name": invoice.supplier_name if invoice else None,
        "invoice_date": invoice.invoice_date.isoformat() if invoice and invoice.invoice_date else None,
        "total": str(invoice.total) if invoice and invoice.total is not None else None,
        "currency": invoice.currency if invoice else None,
        "review_status": invoice.review_status if invoice else None,
        "score": round(float(score), 6),
        "matched_by": matched_by,
        "snippet": _sanitize_snippet(snippet),
    }


def _page_matches(session: Session, q: str, fuzzy: bool) -> dict:
    """Return {document_id: [(page_no, rank, snippet), ...]} for a query."""
    if fuzzy:
        score = func.similarity(DocumentPage.text, q)
        condition = score > 0.1
    else:
        tsq = func.websearch_to_tsquery("simple", q)
        score = func.ts_rank_cd(DocumentPage.text_tsv, tsq)
        condition = DocumentPage.text_tsv.op("@@")(tsq)
    snippet_expr = (func.similarity(DocumentPage.text, q) if fuzzy else
                    func.ts_headline("simple", DocumentPage.text,
                                     func.websearch_to_tsquery("simple", q),
                                     "StartSel=<mark>,StopSel=</mark>,MaxWords=40,MinWords=8"))
    stmt = (select(DocumentPage.document_id, DocumentPage.page_no,
                   score.label("score"), snippet_expr.label("snippet"))
            .where(condition)
            .order_by(score.desc())
            .limit(500))
    result: dict = {}
    for doc_id, page_no, rank, snippet in session.execute(stmt).all():
        result.setdefault(doc_id, []).append((page_no, float(rank or 0.0), snippet))
    return result


def _best_page(invoice: Invoice, matches: list[tuple[int, float, str]]) -> tuple[int | None, float, str | None]:
    if not matches:
        return None, 0.0, None
    page_start = invoice.page_start or 0
    page_end = invoice.page_end or page_start
    inside = [m for m in matches if not page_start or page_start <= m[0] <= page_end]
    page_no, rank, snippet = (inside or matches)[0]
    return page_no, rank, snippet


def keyword_search(session: Session, params: SearchParams, limit: int, offset: int) -> dict:
    """Return {"items": [...], "total": n, "mode": "keyword"}."""
    base = (select(Invoice, Document)
            .join(Document, Invoice.document_id == Document.id)
            .where(Invoice.superseded_at.is_(None)))
    base = apply_filters(base, params)
    matched_by = params.matched_by_filter

    if not params.q:
        # A review queue is about risk: surface the least confident records first.
        ordering = (Invoice.min_confidence.asc().nullsfirst()
                    if params.review_status == "needs_review"
                    else Document.uploaded_at.desc())
        rows = session.execute(base.order_by(ordering)).all()
        items = [_hit(inv, doc, page_no=inv.page_start, score=1.0,
                      matched_by=matched_by or ["filter"], snippet=None)
                 for inv, doc in rows]
        return {"items": items[offset:offset + limit], "total": len(items), "mode": "keyword"}

    fulltext = _page_matches(session, params.q, fuzzy=False)
    if len(fulltext) < limit:
        fuzzy = _page_matches(session, params.q, fuzzy=True)
        for doc_id, pages in fuzzy.items():
            existing = fulltext.setdefault(doc_id, [])
            known = {p[0] for p in existing}
            existing.extend(p for p in pages if p[0] not in known)
        retriever = "fuzzy"
    else:
        retriever = "fulltext"

    doc_ids = list(fulltext)
    if doc_ids:
        base = base.where(Invoice.document_id.in_(doc_ids))
    else:
        base = base.where(False)
    rows = session.execute(base.order_by(Document.uploaded_at.desc())).all()

    items: list[dict] = []
    covered_docs: set = set()
    for inv, doc in rows:
        page_no, rank, snippet = _best_page(inv, fulltext.get(doc.id, []))
        items.append(_hit(inv, doc, page_no=page_no, score=rank,
                          matched_by=matched_by + [retriever], snippet=snippet))
        covered_docs.add(doc.id)

    # Pages of documents that have no invoice are still searchable.
    orphan_docs = [d for d in doc_ids if d not in covered_docs]
    if orphan_docs:
        for doc in session.scalars(select(Document).where(Document.id.in_(orphan_docs))).all():
            if params.document_status and doc.status != params.document_status:
                continue
            for page_no, rank, snippet in fulltext.get(doc.id, [])[:1]:
                items.append(_hit(None, doc, page_no=page_no, score=rank,
                                  matched_by=matched_by + [retriever], snippet=snippet))

    items.sort(key=lambda h: h["score"], reverse=True)
    return {"items": items[offset:offset + limit], "total": len(items), "mode": "keyword"}
