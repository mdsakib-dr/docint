"""Reconciliation service: load scopes, match, diff, persist and summarize."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, Invoice, ReconciliationItem, ReconciliationRun
from app.reconcile.diff import compare_invoices
from app.reconcile.matcher import Pair, match_invoices


def load_scope(session: Session, scope: dict) -> list[Invoice]:
    """Resolve a {document_ids, invoice_ids} scope to current invoices."""
    document_ids = [uuid.UUID(str(x)) for x in (scope.get("document_ids") or [])]
    invoice_ids = [uuid.UUID(str(x)) for x in (scope.get("invoice_ids") or [])]
    clauses = []
    if document_ids:
        clauses.append(Invoice.document_id.in_(document_ids))
    if invoice_ids:
        clauses.append(Invoice.id.in_(invoice_ids))
    if not clauses:
        return []
    from sqlalchemy import or_
    return list(session.scalars(
        select(Invoice).where(
            Invoice.superseded_at.is_(None),
            or_(*clauses),
        )
    ).all())


def _amount_at_risk(pairs: list[Pair], statuses: dict[int, str], diffs_by_pair: dict[int, list[dict]]) -> dict[str, str]:
    risk: dict[str, Decimal] = {}
    for pair in pairs:
        if statuses.get(id(pair), pair.status) != "mismatch" or pair.left is None or pair.right is None:
            continue
        if (pair.left.currency or "") != (pair.right.currency or ""):
            continue
        for diff in diffs_by_pair.get(id(pair), []):
            if diff["field"] == "total" and diff.get("delta"):
                code = pair.left.currency or "UNK"
                risk[code] = risk.get(code, Decimal(0)) + abs(Decimal(diff["delta"]))
    return {code: format(value, "f") for code, value in risk.items()}


def run_reconciliation(session: Session, run_id: uuid.UUID) -> ReconciliationRun:
    run = session.get(ReconciliationRun, run_id)
    if run is None:
        raise ValueError(f"reconciliation run {run_id} not found")
    run.status = "running"
    session.flush()
    try:
        lefts = load_scope(session, run.left_scope or {})
        rights = load_scope(session, run.right_scope or {})
        pairs = match_invoices(lefts, rights)

        statuses: dict[int, str] = {}
        diffs_by_pair: dict[int, list[dict]] = {}
        counts: dict[str, int] = {}

        for pair in pairs:
            status = pair.status
            diffs: list[dict] = []
            if pair.status == "matched" and pair.left is not None and pair.right is not None:
                status, diffs = compare_invoices(pair.left, pair.right)
                diffs_by_pair[id(pair)] = diffs
            statuses[id(pair)] = status
            counts[status] = counts.get(status, 0) + 1
            session.add(ReconciliationItem(
                run_id=run.id,
                left_invoice_id=pair.left.id if pair.left is not None else None,
                right_invoice_id=pair.right.id if pair.right is not None else None,
                match_status=status,
                match_method=pair.method,
                score=pair.score,
                diffs=diffs,
            ))

        run.summary = {
            "counts": counts,
            "amount_at_risk": _amount_at_risk(pairs, statuses, diffs_by_pair),
            "left_count": len(lefts),
            "right_count": len(rights),
        }
        run.status = "done"
        run.finished_at = datetime.now(timezone.utc)
    except Exception as e:
        run.status = "failed"
        run.error = f"{type(e).__name__}: {e}"
        run.finished_at = datetime.now(timezone.utc)
        raise
    finally:
        session.flush()
    return run
