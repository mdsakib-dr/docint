"""Duplicate invoice detection (spec 06 §4).

Runs after an invoice is stored and compares it with other *current* invoices.
Exact matches are errors; fuzzy matches are warnings. Two rows from the same
document+segment are ignored (they are a reprocess artifact).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Document, Invoice
from app.extraction.normalize import norm_number, norm_supplier
from app.validation.rules import Finding, tol
from app.validation import currency as currency_mod


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    try:
        from rapidfuzz import fuzz
        return fuzz.ratio(a, b) / 100.0
    except ImportError:
        from difflib import SequenceMatcher
        return SequenceMatcher(None, a, b).ratio()


def _same_segment(a: Invoice, b: Invoice) -> bool:
    return (a.document_id == b.document_id
            and a.page_start == b.page_start
            and a.page_end == b.page_end)


def detect_duplicates(session: Session, invoice: Invoice) -> list[Finding]:
    """Return duplicate findings for one persisted invoice."""
    if invoice.document_type != "invoice":
        return []                                  # credit notes/receipts are excluded

    findings: list[Finding] = []
    supplier = invoice.norm_supplier or norm_supplier(invoice.supplier_name)
    number = invoice.norm_number or norm_number(invoice.invoice_number)
    dp = currency_mod.decimals(invoice.currency)
    total = invoice.total

    # Serialize duplicate checks for the same supplier+number across workers.
    if supplier or number:
        try:
            session.execute(select(func.pg_advisory_xact_lock(
                func.hashtext(f"{supplier}|{number}"))))
        except Exception:
            pass

    others = session.scalars(
        select(Invoice).where(
            Invoice.id != invoice.id,
            Invoice.superseded_at.is_(None),
            Invoice.document_type == "invoice",
        )
    ).all()

    exact: list[str] = []
    number_other_supplier: list[str] = []
    fuzzy: list[str] = []

    for other in others:
        if _same_segment(invoice, other):
            continue
        other_number = other.norm_number or norm_number(other.invoice_number)
        other_supplier = other.norm_supplier or norm_supplier(other.supplier_name)

        if number and other_number == number and supplier and other_supplier == supplier:
            exact.append(str(other.id))
            continue
        if number and other_number == number and supplier != other_supplier:
            number_other_supplier.append(str(other.id))
            continue
        if (not number or not other_number or number != other_number) and total is not None and other.total is not None:
            if invoice.invoice_date and other.invoice_date and invoice.invoice_date == other.invoice_date:
                within = abs(Decimal(total) - Decimal(other.total)) <= tol(1, dp)
                sim = _similarity(supplier, other_supplier)
                if within and sim >= 0.8:
                    fuzzy.append(str(other.id))

    if exact:
        findings.append(Finding("DUPLICATE_INVOICE_EXACT", "invoice_number", "error",
                                "The same supplier and invoice number already exist.",
                                {"other_invoice_ids": exact}))
    if fuzzy:
        findings.append(Finding("DUPLICATE_INVOICE_FUZZY", "total", "warning",
                                "A very similar invoice already exists (same date and amount).",
                                {"other_invoice_ids": fuzzy}))
    if number_other_supplier:
        findings.append(Finding("DUPLICATE_NUMBER_DIFFERENT_SUPPLIER", "invoice_number", "info",
                                "The same invoice number exists for a different supplier.",
                                {"other_invoice_ids": number_other_supplier}))
    return findings


def duplicate_file_finding(session: Session, document: Document) -> Finding | None:
    """Record DUPLICATE_FILE when an identical upload was explicitly allowed."""
    other = session.scalar(
        select(Document.id).where(Document.sha256 == document.sha256, Document.id != document.id).limit(1)
    )
    if other is None:
        return None
    return Finding("DUPLICATE_FILE", None, "warning",
                   "An identical file was already uploaded.",
                   {"other_document_ids": [str(other)]})
