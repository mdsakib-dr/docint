"""Embedding index maintenance (invoice summaries + page chunks)."""
from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import DocumentPage, Embedding, Invoice
from app.search.embed import chunk_text, embedder_for, summarize_invoice


def index_invoice(session: Session, invoice: Invoice, settings: Settings) -> None:
    """(Re)create the single summary embedding row for an invoice."""
    session.execute(delete(Embedding).where(Embedding.invoice_id == invoice.id))
    text = summarize_invoice(invoice)
    vector = embedder_for(settings).embed([text])[0]
    session.add(Embedding(document_id=invoice.document_id, invoice_id=invoice.id,
                          page_no=None, chunk_text=text, embedding=vector))


def index_document_pages(session: Session, document_id, settings: Settings) -> int:
    """(Re)create page-chunk embeddings (invoice_id NULL) for a document."""
    session.execute(delete(Embedding).where(
        Embedding.document_id == document_id, Embedding.invoice_id.is_(None)))
    pages = session.scalars(
        select(DocumentPage).where(DocumentPage.document_id == document_id).order_by(DocumentPage.page_no)
    ).all()
    embedder = embedder_for(settings)
    count = 0
    for page in pages:
        chunks = chunk_text(page.text or "")
        if not chunks:
            continue
        for vector, text in zip(embedder.embed(chunks), chunks):
            session.add(Embedding(document_id=document_id, invoice_id=None,
                                  page_no=page.page_no, chunk_text=text, embedding=vector))
            count += 1
    return count
