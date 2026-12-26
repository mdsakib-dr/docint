"""Read-only tools exposed to the agent (over existing search/DB/reconcile code)."""
from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.serializers import invoice_to_dict, amount
from app.config import Settings
from app.db.models import Document, Invoice
from app.reconcile.diff import compare_invoices as diff_invoices
from app.reconcile.matcher import match_invoices
from app.reconcile.service import load_scope
from app.search.params import SearchParams
from app.search.service import run_search

MAX_TOOL_ROWS = 20

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_invoices",
            "description": "Search invoices with structured filters and keyword/semantic/hybrid retrieval.",
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "q": {"type": ["string", "null"], "description": "Free-text query."},
                    "mode": {"type": "string", "enum": ["keyword", "semantic", "hybrid"]},
                    "supplier": {"type": ["string", "null"]},
                    "customer": {"type": ["string", "null"]},
                    "invoice_number": {"type": ["string", "null"]},
                    "currency": {"type": ["string", "null"]},
                    "min_total": {"type": ["string", "null"], "description": "Decimal string."},
                    "max_total": {"type": ["string", "null"], "description": "Decimal string."},
                    "review_status": {"type": "string", "enum": ["ok", "needs_review", "corrected", "approved"]},
                    "limit": {"type": "integer", "minimum": 1, "maximum": MAX_TOOL_ROWS},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_invoice",
            "description": "Fetch one invoice by UUID, including fields, findings and line items.",
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"invoice_id": {"type": "string"}},
                "required": ["invoice_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_review_queue",
            "description": "List invoices currently needing human review, lowest confidence first.",
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": MAX_TOOL_ROWS}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stats",
            "description": "Counts of documents by status and invoices needing review.",
            "parameters": {"type": "object", "additionalProperties": False, "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_invoices",
            "description": "Cross-verify two sets of invoices (e.g. PDF vs spreadsheet) field by field.",
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "left_invoice_ids": {"type": "array", "items": {"type": "string"}},
                    "right_invoice_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["left_invoice_ids", "right_invoice_ids"],
            },
        },
    },
]


class ToolError(Exception):
    """Invalid tool arguments or unknown tool (returned to the model, not raised to the user)."""


def _dec(value: Any, name: str) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        raise ToolError(f"{name} must be a decimal string")


def _clamp(args: dict, key: str = "limit") -> int:
    try:
        limit = int(args.get(key) or 10)
    except (TypeError, ValueError):
        limit = 10
    return max(1, min(MAX_TOOL_ROWS, limit))


def _uuid_list(values: Any, name: str) -> list[uuid.UUID]:
    if not isinstance(values, list):
        raise ToolError(f"{name} must be a list of invoice ids")
    try:
        return [uuid.UUID(str(v)) for v in values]
    except (ValueError, TypeError, AttributeError):
        raise ToolError(f"{name} contains an invalid invoice id")


def search_invoices(session: Session, settings: Settings, args: dict) -> dict:
    q = (args.get("q") or "").strip() or None
    mode = args.get("mode") or "hybrid"
    if mode not in ("keyword", "semantic", "hybrid"):
        raise ToolError("mode must be keyword, semantic or hybrid")
    params = SearchParams(
        q=q,
        supplier=args.get("supplier"),
        customer=args.get("customer"),
        invoice_number=args.get("invoice_number"),
        min_total=_dec(args.get("min_total"), "min_total"),
        max_total=_dec(args.get("max_total"), "max_total"),
        currency=args.get("currency"),
        review_status=args.get("review_status"),
    )
    result = run_search(session, settings, params, mode, _clamp(args), 0)
    items = []
    for hit in result.get("items", []):
        items.append({
            "invoice_id": hit.get("invoice_id"),
            "document_id": hit.get("document_id"),
            "invoice_number": hit.get("invoice_number"),
            "supplier_name": hit.get("supplier_name"),
            "invoice_date": hit.get("invoice_date"),
            "total": hit.get("total"),
            "currency": hit.get("currency"),
            "review_status": hit.get("review_status"),
            "matched_by": hit.get("matched_by"),
        })
    return {"total": result.get("total", len(items)), "mode": result.get("mode", mode), "items": items}


def get_invoice(session: Session, args: dict) -> dict:
    try:
        invoice_id = uuid.UUID(str(args.get("invoice_id")))
    except (ValueError, TypeError, AttributeError):
        raise ToolError("invoice_id must be a UUID")
    invoice = session.scalar(
        select(Invoice).where(Invoice.id == invoice_id)
        .options(selectinload(Invoice.line_items), selectinload(Invoice.validation_errors))
    )
    if invoice is None:
        return {"found": False, "invoice_id": str(invoice_id)}
    return {"found": True, "invoice": invoice_to_dict(invoice)}


def get_review_queue(session: Session, args: dict) -> dict:
    limit = _clamp(args)
    rows = session.scalars(
        select(Invoice).join(Document, Invoice.document_id == Document.id)
        .where(Invoice.superseded_at.is_(None), Invoice.review_status == "needs_review")
        .order_by(Invoice.min_confidence.asc().nullsfirst())
        .limit(limit)
    ).all()
    return {
        "items": [
            {
                "invoice_id": str(inv.id),
                "invoice_number": inv.invoice_number,
                "supplier_name": inv.supplier_name,
                "total": amount(inv.total),
                "currency": inv.currency,
                "min_confidence": inv.min_confidence,
            }
            for inv in rows
        ]
    }


def get_stats(session: Session, args: dict) -> dict:
    by_status = dict(session.execute(
        select(Document.status, func.count()).group_by(Document.status)
    ).all())
    needing_review = session.scalar(
        select(func.count()).select_from(Invoice).where(
            Invoice.superseded_at.is_(None), Invoice.review_status == "needs_review")
    )
    return {
        "documents_by_status": {str(k): int(v) for k, v in by_status.items()},
        "invoices_needing_review": int(needing_review or 0),
    }


def compare_invoices(session: Session, args: dict) -> dict:
    left_ids = _uuid_list(args.get("left_invoice_ids"), "left_invoice_ids")
    right_ids = _uuid_list(args.get("right_invoice_ids"), "right_invoice_ids")
    if not left_ids or not right_ids:
        raise ToolError("both left_invoice_ids and right_invoice_ids must be non-empty")
    lefts = load_scope(session, {"invoice_ids": [str(x) for x in left_ids]})
    rights = load_scope(session, {"invoice_ids": [str(x) for x in right_ids]})
    pairs = match_invoices(lefts, rights)
    results = []
    for pair in pairs[:MAX_TOOL_ROWS]:
        status, diffs = pair.status, []
        if pair.status == "matched" and pair.left is not None and pair.right is not None:
            status, diffs = diff_invoices(pair.left, pair.right)
        results.append({
            "status": status,
            "method": pair.method,
            "score": pair.score,
            "left_invoice_id": str(pair.left.id) if pair.left is not None else None,
            "right_invoice_id": str(pair.right.id) if pair.right is not None else None,
            "diffs": diffs,
        })
    counts: dict[str, int] = {}
    for item in results:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {"counts": counts, "pairs": results}


def execute_tool(session: Session, settings: Settings, name: str, args: dict) -> Any:
    if not isinstance(args, dict):
        raise ToolError("tool arguments must be a JSON object")
    if name == "search_invoices":
        return search_invoices(session, settings, args)
    if name == "get_invoice":
        return get_invoice(session, args)
    if name == "get_review_queue":
        return get_review_queue(session, args)
    if name == "get_stats":
        return get_stats(session, args)
    if name == "compare_invoices":
        return compare_invoices(session, args)
    raise ToolError(f"unknown tool: {name}")
