"""ORM -> API response serializers (keeps routes thin)."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.db.models import (
    Correction,
    Document,
    DocumentPage,
    Invoice,
    LineItem,
    ProcessingHistory,
    ReconciliationItem,
    ReconciliationRun,
    ValidationError,
)
from app.ingestion.errors import RETRYABLE_CODES


def amount(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return format(Decimal(str(value)).normalize(), "f")
    except Exception:
        return str(value)


def current_invoices(document: Document) -> list[Invoice]:
    return [i for i in document.invoices if i.superseded_at is None]


def document_to_dict(doc: Document) -> dict:
    invoices = current_invoices(doc)
    return {
        "id": str(doc.id),
        "filename": doc.filename,
        "kind": doc.kind,
        "mime_type": doc.mime_type,
        "size_bytes": doc.size_bytes,
        "sha256": doc.sha256,
        "status": doc.status,
        "page_count": doc.page_count,
        "pages_done": doc.pages_done,
        "invoice_count": len(invoices),
        "needs_review_count": sum(1 for i in invoices if i.review_status == "needs_review"),
        "error_code": doc.error_code,
        "error_message": doc.error_message,
        "attempts": doc.attempts,
        "batch_id": str(doc.batch_id) if doc.batch_id else None,
        "uploaded_at": doc.uploaded_at.isoformat() if doc.uploaded_at else None,
        "processed_at": doc.processed_at.isoformat() if doc.processed_at else None,
    }


def _progress(doc: Document, stage_name: str | None) -> float:
    if doc.status in ("processed", "needs_review", "reviewed"):
        return 1.0
    if doc.status in ("uploaded", "queued"):
        return 0.0
    if doc.page_count and doc.pages_done:
        ratio = min(1.0, doc.pages_done / doc.page_count)
        # Text extraction is the first half of the pipeline.
        return round(0.5 * ratio if stage_name in ("plan", "extract_text") else 0.9, 3)
    return 0.1 if doc.status == "processing" else 0.0


def status_info(doc: Document, history: list[ProcessingHistory] | None = None) -> dict:
    history = history or []
    latest = history[-1] if history else None
    warnings: list[str] = []
    for page in doc.pages:
        for warning in (page.warnings or []):
            if warning not in warnings:
                warnings.append(warning)
    return {
        "id": str(doc.id),
        "status": doc.status,
        "stage": latest.stage if latest else None,
        "progress": _progress(doc, latest.stage if latest else None),
        "pages_done": doc.pages_done,
        "page_count": doc.page_count,
        "error_code": doc.error_code,
        "retryable": (doc.error_code in RETRYABLE_CODES) if doc.error_code else None,
        "warnings": warnings[:20],
    }


def page_to_dict(page: DocumentPage) -> dict:
    return {
        "page_no": page.page_no,
        "label": page.label,
        "method": page.method,
        "ocr_confidence": page.ocr_confidence,
        "text": page.text,
        "table": page.table_json,
        "warnings": list(page.warnings or []),
    }


def history_to_dict(row: ProcessingHistory) -> dict:
    return {
        "attempt": row.attempt,
        "stage": row.stage,
        "status": row.status,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "duration_ms": row.duration_ms,
        "error_code": row.error_code,
        "detail": row.detail or {},
    }


def finding_to_dict(row: ValidationError) -> dict:
    return {
        "id": row.id,
        "rule": row.rule,
        "field": row.field,
        "severity": row.severity,
        "message": row.message,
        "context": row.context or {},
        "acknowledged_at": row.acknowledged_at.isoformat() if row.acknowledged_at else None,
        "note": row.note,
    }


def line_item_to_dict(item: LineItem) -> dict:
    return {
        "position": item.position,
        "description": item.description,
        "quantity": amount(item.quantity),
        "unit_price": amount(item.unit_price),
        "amount": amount(item.amount),
        "page_no": item.page_no,
        "evidence": item.evidence,
    }


def invoice_to_dict(invoice: Invoice) -> dict:
    return {
        "id": str(invoice.id),
        "document_id": str(invoice.document_id),
        "document_type": invoice.document_type,
        "page_start": invoice.page_start,
        "page_end": invoice.page_end,
        "source_kind": invoice.source_kind,
        "source_ref": invoice.source_ref,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date.isoformat() if invoice.invoice_date else None,
        "supplier_name": invoice.supplier_name,
        "customer_name": invoice.customer_name,
        "subtotal": amount(invoice.subtotal),
        "tax": amount(invoice.tax),
        "total": amount(invoice.total),
        "currency": invoice.currency,
        "discount": amount(invoice.discount),
        "shipping": amount(invoice.shipping),
        "fields": invoice.fields or {},
        "line_items": [line_item_to_dict(i) for i in sorted(invoice.line_items, key=lambda x: x.position)],
        "findings": [finding_to_dict(f) for f in invoice.validation_errors],
        "review_status": invoice.review_status,
        "min_confidence": invoice.min_confidence,
        "version": invoice.version,
        "extraction_model": invoice.extraction_model,
        "prompt_version": invoice.prompt_version,
    }


def correction_to_dict(row: Correction) -> dict:
    return {
        "id": row.id,
        "field": row.field,
        "old_value": row.old_value,
        "new_value": row.new_value,
        "corrected_by": row.corrected_by,
        "corrected_at": row.corrected_at.isoformat() if row.corrected_at else None,
    }


def recon_run_to_dict(run: ReconciliationRun) -> dict:
    return {
        "id": str(run.id),
        "kind": run.kind,
        "status": run.status,
        "summary": run.summary or {},
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


def recon_item_to_dict(item: ReconciliationItem) -> dict:
    return {
        "id": item.id,
        "left_invoice_id": str(item.left_invoice_id) if item.left_invoice_id else None,
        "right_invoice_id": str(item.right_invoice_id) if item.right_invoice_id else None,
        "match_status": item.match_status,
        "match_method": item.match_method,
        "score": item.score,
        "diffs": item.diffs or [],
    }
