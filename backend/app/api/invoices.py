"""Invoice endpoints: read, correct (audited), approve, acknowledge, audit trail."""
from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_session, parse_uuid
from app.api.errors import ApiError
from app.api.schemas import AcknowledgeRequest, InvoicePatch
from app.api.serializers import correction_to_dict, finding_to_dict, invoice_to_dict
from app.config import get_settings
from app.db.models import Correction, Invoice, LineItem, ValidationError
from app.extraction.normalize import norm_number, norm_supplier
from app.search.indexer import index_invoice
from app.validation.currency import is_iso
from app.validation.service import refresh_document_status, revalidate_invoice

router = APIRouter(tags=["invoices"])

_AMOUNT = re.compile(r"^-?\d+(\.\d+)?$")
_AMOUNT_FIELDS = {"subtotal", "tax", "total", "discount", "shipping"}
_TEXT_FIELDS = {"invoice_number", "supplier_name", "customer_name"}


def _load_invoice(session: Session, invoice_id: str) -> Invoice:
    invoice = session.scalar(
        select(Invoice).where(Invoice.id == parse_uuid(invoice_id, "Invoice"))
        .options(selectinload(Invoice.line_items), selectinload(Invoice.validation_errors))
    )
    if invoice is None:
        raise ApiError(404, "NOT_FOUND", "Invoice was not found")
    return invoice


def _check_version(invoice: Invoice, if_match: str | None) -> None:
    try:
        version = int(str(if_match).strip('"')) if if_match is not None else None
    except ValueError:
        version = None
    if version != invoice.version:
        raise ApiError(412, "VERSION_CONFLICT", "The invoice was changed by someone else.",
                       {"current": invoice_to_dict(invoice)})


def _validate_patch(patch: InvoicePatch) -> dict[str, str]:
    errors: dict[str, str] = {}
    for name in _AMOUNT_FIELDS:
        if name in patch.model_fields_set and getattr(patch, name) is not None:
            if not _AMOUNT.match(getattr(patch, name)):
                errors[name] = "Must be a decimal string like -123.45"
    if "invoice_date" in patch.model_fields_set and patch.invoice_date is not None:
        try:
            date.fromisoformat(patch.invoice_date)
        except ValueError:
            errors["invoice_date"] = "Must be an ISO date (YYYY-MM-DD)"
    if "currency" in patch.model_fields_set and patch.currency is not None:
        if not is_iso(patch.currency):
            errors["currency"] = "Must be a 3-letter ISO 4217 code"
    if "document_type" in patch.model_fields_set and patch.document_type is None:
        errors["document_type"] = "Cannot be null"
    if patch.line_items is not None:
        for index, item in enumerate(patch.line_items):
            for field in ("quantity", "unit_price", "amount"):
                value = getattr(item, field)
                if value is not None and not _AMOUNT.match(value):
                    errors[f"line_items[{index}].{field}"] = "Must be a decimal string"
    return errors


def _apply_field(invoice: Invoice, name: str, value) -> None:
    """Write one typed column plus its provenance metadata."""
    if name in _AMOUNT_FIELDS:
        setattr(invoice, name, Decimal(value) if value not in (None, "") else None)
    elif name == "invoice_date":
        setattr(invoice, name, date.fromisoformat(value) if value else None)
    elif name == "currency":
        setattr(invoice, name, value.upper() if value else None)
    else:
        setattr(invoice, name, value)

    fields = dict(invoice.fields or {})
    meta = dict(fields.get(name) or {})
    meta.update({"value": value, "source": "user", "confidence": 1.0,
                 "reason": None, "rejected_value": None, "warnings": []})
    fields[name] = meta
    invoice.fields = fields


def _old_value(invoice: Invoice, name: str) -> str | None:
    value = getattr(invoice, name, None)
    return None if value is None else str(value)


@router.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: str, response: Response, session: Session = Depends(get_session)):
    invoice = _load_invoice(session, invoice_id)
    response.headers["ETag"] = str(invoice.version)
    return invoice_to_dict(invoice)


@router.patch("/invoices/{invoice_id}")
def correct_invoice(invoice_id: str, patch: InvoicePatch,
                    if_match: str | None = Header(default=None, alias="If-Match"),
                    session: Session = Depends(get_session)):
    invoice = _load_invoice(session, invoice_id)
    _check_version(invoice, if_match)

    errors = _validate_patch(patch)
    if errors:
        raise ApiError(422, "VALIDATION_ERROR", "Some fields are invalid.", {"fields": errors})

    changed = [name for name in patch.model_fields_set if name not in ("corrected_by", "line_items")]
    for name in changed:
        new_value = getattr(patch, name)
        if name in _AMOUNT_FIELDS:
            current = getattr(invoice, name)
            old_text = format(Decimal(current), "f") if current is not None else None
            same = (Decimal(current) if current is not None else None) == (
                Decimal(new_value) if new_value not in (None, "") else None)
        elif name == "invoice_date":
            current = invoice.invoice_date
            old_text = current.isoformat() if current else None
            same = current == (date.fromisoformat(new_value) if new_value else None)
        elif name == "currency":
            old_text = invoice.currency
            same = (invoice.currency or None) == (new_value.upper() if new_value else None)
        else:
            old_text = getattr(invoice, name, None)
            same = old_text == new_value
        if same:
            continue
        invoice.corrections.append(Correction(
            field=name, old_value=old_text, new_value=new_value,
            corrected_by=patch.corrected_by,
        ))
        _apply_field(invoice, name, new_value)

    if patch.line_items is not None:
        old_lines = [{"description": i.description, "quantity": str(i.quantity) if i.quantity is not None else None,
                      "unit_price": str(i.unit_price) if i.unit_price is not None else None,
                      "amount": str(i.amount) if i.amount is not None else None}
                     for i in invoice.line_items]
        new_lines = [item.model_dump() for item in patch.line_items]
        invoice.corrections.append(Correction(
            field="line_items", old_value=json.dumps(old_lines), new_value=json.dumps(new_lines),
            corrected_by=patch.corrected_by,
        ))
        invoice.line_items.clear()
        for position, item in enumerate(patch.line_items, start=1):
            invoice.line_items.append(LineItem(
                position=position,
                description=item.description,
                quantity=Decimal(item.quantity) if item.quantity else None,
                unit_price=Decimal(item.unit_price) if item.unit_price else None,
                amount=Decimal(item.amount) if item.amount else None,
            ))

    invoice.norm_supplier = norm_supplier(invoice.supplier_name)
    invoice.norm_number = norm_number(invoice.invoice_number)
    invoice.version += 1
    session.flush()

    revalidate_invoice(session, invoice)
    refresh_document_status(session, invoice.document_id)
    try:
        index_invoice(session, invoice, get_settings())
    except Exception:
        pass                                    # search stays usable; re-index on reprocess
    session.commit()

    session.expire_all()
    fresh = _load_invoice(session, invoice_id)
    return invoice_to_dict(fresh)


@router.post("/invoices/{invoice_id}/approve")
def approve_invoice(invoice_id: str, session: Session = Depends(get_session)):
    invoice = _load_invoice(session, invoice_id)
    blocking = [f for f in invoice.validation_errors if f.severity == "error"]
    if blocking:
        raise ApiError(409, "UNRESOLVED_ERRORS",
                       "Fix error-level findings before approving.",
                       {"findings": [finding_to_dict(f) for f in blocking]})
    invoice.review_status = "approved"
    session.flush()
    refresh_document_status(session, invoice.document_id)
    session.commit()
    session.expire_all()
    return invoice_to_dict(_load_invoice(session, invoice_id))


@router.post("/invoices/{invoice_id}/findings/{finding_id}/acknowledge")
def acknowledge_finding(invoice_id: str, finding_id: int,
                        body: AcknowledgeRequest | None = None,
                        session: Session = Depends(get_session)):
    invoice = _load_invoice(session, invoice_id)
    finding = session.get(ValidationError, finding_id)
    if finding is None or finding.invoice_id != invoice.id:
        raise ApiError(404, "NOT_FOUND", "Finding was not found")
    if finding.severity != "warning":
        raise ApiError(409, "CANNOT_ACKNOWLEDGE", "Only warning-level findings can be acknowledged.")
    from datetime import datetime, timezone
    finding.acknowledged_at = datetime.now(timezone.utc)
    finding.acknowledged_by = "user"
    finding.note = (body.note if body else None)
    session.flush()
    revalidate_invoice(session, invoice)
    refresh_document_status(session, invoice.document_id)
    session.commit()
    return finding_to_dict(session.get(ValidationError, finding_id))


@router.get("/invoices/{invoice_id}/corrections")
def list_corrections(invoice_id: str, session: Session = Depends(get_session)):
    invoice_id_uuid = parse_uuid(invoice_id, "Invoice")
    rows = session.scalars(
        select(Correction).where(Correction.invoice_id == invoice_id_uuid)
        .order_by(Correction.corrected_at.desc(), Correction.id.desc())
    ).all()
    return [correction_to_dict(r) for r in rows]
