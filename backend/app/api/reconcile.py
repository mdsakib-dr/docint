"""Cross-verification endpoints (PDF<->PDF, PDF<->Excel)."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import enqueue, get_session, parse_uuid
from app.api.errors import ApiError
from app.api.schemas import ReconciliationRequest
from app.api.serializers import recon_item_to_dict, recon_run_to_dict
from app.db.models import ReconciliationItem, ReconciliationRun
from app.tasks.process import run_reconciliation_task

router = APIRouter(tags=["reconciliation"])


@router.post("/reconciliations", status_code=202)
def create_reconciliation(body: ReconciliationRequest, session: Session = Depends(get_session)):
    if not (body.left.document_ids or body.left.invoice_ids) or not (
            body.right.document_ids or body.right.invoice_ids):
        raise ApiError(422, "EMPTY_SCOPE", "Both sides must contain at least one document or invoice.")
    run = ReconciliationRun(
        kind=body.kind,
        left_scope=body.left.model_dump(),
        right_scope=body.right.model_dump(),
        status="queued",
        summary={},
    )
    session.add(run)
    session.commit()
    enqueue(run_reconciliation_task, str(run.id))
    session.refresh(run)
    return recon_run_to_dict(run)


@router.get("/reconciliations")
def list_reconciliations(session: Session = Depends(get_session)):
    runs = session.scalars(
        select(ReconciliationRun).order_by(ReconciliationRun.created_at.desc()).limit(200)
    ).all()
    return [recon_run_to_dict(r) for r in runs]


@router.get("/reconciliations/{run_id}")
def get_reconciliation(run_id: str, match_status: str | None = None,
                       limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                       session: Session = Depends(get_session)):
    run = session.get(ReconciliationRun, parse_uuid(run_id, "Reconciliation"))
    if run is None:
        raise ApiError(404, "NOT_FOUND", "Reconciliation run was not found")

    stmt = select(ReconciliationItem).where(ReconciliationItem.run_id == run.id)
    count_stmt = select(func.count()).select_from(ReconciliationItem).where(
        ReconciliationItem.run_id == run.id)
    if match_status:
        stmt = stmt.where(ReconciliationItem.match_status == match_status)
        count_stmt = count_stmt.where(ReconciliationItem.match_status == match_status)
    rows = session.scalars(stmt.order_by(ReconciliationItem.id).limit(limit).offset(offset)).all()

    payload = recon_run_to_dict(run)
    payload["items"] = [recon_item_to_dict(i) for i in rows]
    payload["total"] = int(session.scalar(count_stmt) or 0)
    return payload
