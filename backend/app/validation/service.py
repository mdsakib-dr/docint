"""Persistence glue for validation: findings, review status and document status."""
from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Document, Invoice, ValidationError
from app.extraction.models import REQUIRED_FIELDS
from app.validation.duplicates import detect_duplicates, duplicate_file_finding
from app.validation.review import document_status, route
from app.validation.rules import Finding, validate_invoice_row


def invoice_min_confidence(invoice: Invoice) -> float:
    """Lowest confidence among non-null required fields; 0 when one is missing."""
    fields = invoice.fields or {}
    lowest = 1.0
    for name in REQUIRED_FIELDS:
        meta = fields.get(name) or {}
        value = getattr(invoice, name, None) or meta.get("value")
        if value in (None, ""):
            return 0.0
        lowest = min(lowest, float(meta.get("confidence") or 0.0))
    return round(lowest, 4)


def persist_findings(session: Session, invoice: Invoice, findings: list[Finding]) -> list[ValidationError]:
    """Replace unacknowledged findings, keeping acknowledgements by (rule, field)."""
    existing = session.scalars(
        select(ValidationError).where(ValidationError.invoice_id == invoice.id)
    ).all()
    acknowledged = {(e.rule, e.field): e for e in existing if e.acknowledged_at is not None}

    session.execute(
        delete(ValidationError).where(
            ValidationError.invoice_id == invoice.id,
            ValidationError.acknowledged_at.is_(None),
        )
    )
    rows: list[ValidationError] = []
    for f in findings:
        if (f.rule, f.field) in acknowledged:
            continue                       # keep the acknowledged copy instead
        row = ValidationError(
            invoice_id=invoice.id, rule=f.rule, field=f.field, severity=f.severity,
            message=f.message, context=f.context or {},
        )
        session.add(row)
        rows.append(row)
    session.flush()
    return rows


def revalidate_invoice(session: Session, invoice: Invoice) -> list[ValidationError]:
    """Validate one invoice, detect duplicates, persist findings and route review."""
    settings = get_settings()
    findings = validate_invoice_row(invoice, review_confidence=settings.review_confidence)
    findings += detect_duplicates(session, invoice)
    if invoice.document is not None:
        dup_file = duplicate_file_finding(session, invoice.document)
        if dup_file:
            findings.append(dup_file)

    persisted = persist_findings(session, invoice, findings)
    invoice.min_confidence = invoice_min_confidence(invoice)

    acknowledged = {
        (e.rule, e.field)
        for e in session.scalars(
            select(ValidationError).where(
                ValidationError.invoice_id == invoice.id,
                ValidationError.acknowledged_at.is_not(None),
            )
        ).all()
    }
    decision = route(findings, invoice.min_confidence, settings.review_confidence, acknowledged)
    if decision == "needs_review":
        invoice.review_status = "needs_review"
    elif invoice.corrections:
        invoice.review_status = "corrected"
    else:
        invoice.review_status = "ok"
    session.flush()
    return persisted


def refresh_document_status(session: Session, document_id: uuid.UUID) -> str:
    """Aggregate current invoice statuses into ``documents.status``."""
    statuses = session.scalars(
        select(Invoice.review_status).where(
            Invoice.document_id == document_id,
            Invoice.superseded_at.is_(None),
        )
    ).all()
    status = document_status(list(statuses))
    document = session.get(Document, document_id)
    if document is not None:
        document.status = status
        if status in ("processed", "needs_review", "reviewed"):
            document.pages_done = document.page_count or document.pages_done
    return status
