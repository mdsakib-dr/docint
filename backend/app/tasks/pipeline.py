"""The processing pipeline.

Stages: plan -> extract_text -> segment -> extract -> validate -> embed -> finalize.
Each stage writes a ``processing_history`` row and is idempotent (page upserts,
invoice supersede, findings replaced). ``run_pipeline`` is called by the Celery
task (and directly by tests in eager mode).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import Document, DocumentPage, Embedding, Invoice, LineItem, LLMCall
from app.db.session import session_scope
from app.extraction.llm import LLMService, get_provider
from app.extraction.models import InvoiceDraft
from app.extraction.normalize import norm_number, norm_supplier
from app.extraction.service import extract_document
from app.ingestion import IngestionError, ingest_file
from app.ingestion.pdf import open_pdf, pdf_chunks
from app.ingestion.sniff import sniff_file
from app.search.indexer import index_document_pages, index_invoice
from app.tasks.history import stage
from app.validation.service import refresh_document_status, revalidate_invoice


@dataclass
class StoredPage:
    page_no: int
    text: str
    method: str
    label: str | None
    ocr_confidence: float | None
    table: dict | None
    warnings: list[str]


@dataclass
class PipelineOutcome:
    status: str
    error_code: str | None = None
    retryable: bool = False


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _now() -> datetime:
    return datetime.now(timezone.utc)


def stored_pages(session: Session, document_id: uuid.UUID) -> list[StoredPage]:
    rows = session.scalars(
        select(DocumentPage).where(DocumentPage.document_id == document_id).order_by(DocumentPage.page_no)
    ).all()
    return [StoredPage(p.page_no, p.text or "", p.method, p.label, p.ocr_confidence,
                       p.table_json, list(p.warnings or [])) for p in rows]


def _upsert_pages(session: Session, document: Document, result) -> None:
    existing = {p.page_no: p for p in document.pages}
    for page in result.pages:
        row = existing.get(page.page_no)
        if row is None:
            row = DocumentPage(document_id=document.id, page_no=page.page_no)
            session.add(row)
            existing[page.page_no] = row
        row.label = page.label
        row.text = page.text or ""
        row.method = page.method
        row.ocr_confidence = page.ocr_confidence
        row.table_json = page.table
        row.warnings = list(page.warnings)
    session.flush()


def _pages_done(session: Session, document_id: uuid.UUID) -> int:
    return int(session.scalar(
        select(func.count()).select_from(DocumentPage).where(DocumentPage.document_id == document_id)
    ) or 0)


def _fail(document: Document, code: str, message: str) -> None:
    document.status = "failed"
    document.error_code = code
    document.error_message = message[:1000]
    document.processed_at = _now()


# ---------------------------------------------------------------------------
# stages
# ---------------------------------------------------------------------------
def _extract_text(session: Session, document: Document, settings: Settings) -> None:
    path = document.storage_path
    sniffed = sniff_file(path, document.filename)
    document.kind = sniffed.kind
    document.mime_type = sniffed.mime
    session.flush()

    if sniffed.kind == "pdf":
        doc = open_pdf(path)
        try:
            total = doc.page_count
        finally:
            doc.close()
        document.page_count = total
        session.flush()
        done = {p.page_no for p in session.scalars(
            select(DocumentPage).where(DocumentPage.document_id == document.id,
                                       DocumentPage.method != "failed")).all()}
        for start, end in pdf_chunks(total, settings.pdf_chunk_pages):
            if all(n in done for n in range(start, end + 1)):
                continue                                # resume: already stored
            result = ingest_file(path, original_name=document.filename, settings=settings,
                                 start_page=start, end_page=end)
            _upsert_pages(session, document, result)
    else:
        result = ingest_file(path, original_name=document.filename, settings=settings)
        document.page_count = result.page_count
        _upsert_pages(session, document, result)

    document.pages_done = _pages_done(session, document.id)
    session.flush()


def _supersede_invoices(session: Session, document: Document) -> None:
    """For a forced reprocess: keep old rows for audit, hide them from queries."""
    current = session.scalars(
        select(Invoice).where(Invoice.document_id == document.id, Invoice.superseded_at.is_(None))
    ).all()
    if not current:
        return
    for invoice in current:
        invoice.superseded_at = _now()
    session.execute(delete(Embedding).where(
        Embedding.document_id == document.id, Embedding.invoice_id.is_not(None)))
    session.flush()


def _draft_to_invoice(document: Document, draft: InvoiceDraft) -> Invoice:
    def text(name: str) -> str | None:
        value = draft.text(name)
        return value if value else None

    invoice = Invoice(
        document_id=document.id,
        page_start=draft.page_start,
        page_end=draft.page_end,
        invoice_number=text("invoice_number"),
        invoice_date=draft.as_date("invoice_date"),
        supplier_name=text("supplier_name"),
        customer_name=text("customer_name"),
        subtotal=draft.decimal("subtotal"),
        tax=draft.decimal("tax"),
        total=draft.decimal("total"),
        currency=text("currency"),
        fields={name: f.to_dict() for name, f in draft.fields.items()},
        document_type=draft.document_type,
        source_kind=draft.source_kind,
        source_ref=draft.source_ref,
        discount=draft.decimal("discount"),
        shipping=draft.decimal("shipping"),
        norm_supplier=norm_supplier(text("supplier_name")),
        norm_number=norm_number(text("invoice_number")),
        extraction_model=draft.extraction_model,
        prompt_version=draft.prompt_version,
        min_confidence=draft.min_confidence(),
        review_status="ok",
    )
    for position, item in enumerate(draft.line_items, start=1):
        invoice.line_items.append(LineItem(
            position=position,
            description=item.description,
            quantity=_dec(item.quantity),
            unit_price=_dec(item.unit_price),
            amount=_dec(item.amount),
            tax_rate=_dec(item.tax_rate),
            page_no=item.page,
            evidence=item.evidence,
        ))
    return invoice


def _dec(value: str | None) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def _persist_drafts(session: Session, document: Document, drafts: list[InvoiceDraft]) -> list[Invoice]:
    invoices = []
    for draft in drafts:
        invoice = _draft_to_invoice(document, draft)
        session.add(invoice)
        invoices.append(invoice)
    session.flush()
    return invoices


def _llm_service(session: Session, document: Document, settings: Settings) -> LLMService:
    def telemetry(payload: dict[str, Any]) -> None:
        session.add(LLMCall(document_id=document.id, **payload))
        session.flush()

    return LLMService(get_provider(settings), settings, telemetry=telemetry)


# ---------------------------------------------------------------------------
# orchestration
# ---------------------------------------------------------------------------
def run_pipeline(document_id: uuid.UUID, from_stage: str | None = None,
                 settings: Settings | None = None) -> PipelineOutcome:
    settings = settings or get_settings()
    with session_scope() as session:
        document = session.get(Document, document_id)
        if document is None:
            return PipelineOutcome("failed", "FILE_NOT_FOUND", False)

        document.status = "processing"
        document.error_code = None
        document.error_message = None
        session.flush()

        try:
            # -- plan ------------------------------------------------------
            with stage(session, document, "plan"):
                sniffed = sniff_file(document.storage_path, document.filename)
                document.kind = sniffed.kind
                document.mime_type = sniffed.mime
                document.batch_id = document.batch_id
                session.flush()

            # -- extract_text (resumable) ---------------------------------
            existing_pages = _pages_done(session, document.id)
            run_text = from_stage in (None, "extract_text") or existing_pages == 0
            if run_text:
                with stage(session, document, "extract_text"):
                    _extract_text(session, document, settings)

            pages = stored_pages(session, document.id)
            if not pages:
                raise IngestionError("NO_CONTENT", "no pages could be extracted")

            # -- segment + extract (skipped when re-validating only) ------
            current_invoices = session.scalars(
                select(Invoice).where(Invoice.document_id == document.id,
                                      Invoice.superseded_at.is_(None))
            ).all()
            if from_stage == "validate" and current_invoices:
                result = None
            else:
                with stage(session, document, "segment", {"pages": len(pages)}) as segment_stage:
                    _supersede_invoices(session, document)
                    llm = _llm_service(session, document, settings)
                    result = extract_document(pages, document.kind, llm, settings)
                    segment_stage.detail = {
                        **(segment_stage.detail or {}),
                        "segments": len(result.invoices),
                        "skipped_pages": list(result.skipped_pages),
                    }

                with stage(session, document, "extract", {"segments": len(result.invoices)}):
                    _persist_drafts(session, document, result.invoices)

            with stage(session, document, "validate"):
                current = session.scalars(
                    select(Invoice).where(Invoice.document_id == document.id,
                                          Invoice.superseded_at.is_(None))
                ).all()
                for invoice in current:
                    revalidate_invoice(session, invoice)

            # -- embed -----------------------------------------------------
            with stage(session, document, "embed"):
                index_document_pages(session, document.id, settings)
                for invoice in session.scalars(
                    select(Invoice).where(Invoice.document_id == document.id,
                                          Invoice.superseded_at.is_(None))
                ).all():
                    index_invoice(session, invoice, settings)

            # -- finalize --------------------------------------------------
            with stage(session, document, "finalize"):
                status = refresh_document_status(session, document.id)
                failed_pages = [p.page_no for p in pages if p.method == "failed"]
                if failed_pages:
                    document.status = "needs_review"
                else:
                    document.status = status
                document.pages_done = _pages_done(session, document.id)
                document.processed_at = _now()
                document.error_code = None
                document.error_message = None
                session.flush()

            return PipelineOutcome(str(document.status))

        except IngestionError as e:
            _fail(document, e.code, e.message)
            session.flush()
            return PipelineOutcome("failed", e.code, e.retryable)
        except Exception as e:                       # never leak past the task boundary
            _fail(document, "INTERNAL_ERROR", f"{type(e).__name__}: {e}")
            session.flush()
            return PipelineOutcome("failed", "INTERNAL_ERROR", False)
