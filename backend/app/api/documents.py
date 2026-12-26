"""Document endpoints: upload, list, status, result, pages, images, history, reprocess."""
from __future__ import annotations

import hashlib
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import enqueue, get_document, get_session, parse_uuid
from app.api.errors import ApiError
from app.api.serializers import (
    current_invoices,
    document_to_dict,
    history_to_dict,
    invoice_to_dict,
    page_to_dict,
    status_info,
)
from app.config import get_settings
from app.db.models import Document, DocumentPage, ProcessingHistory
from app.ingestion import SUPPORTED_EXTENSIONS, IngestionError, sniff_file
from app.tasks.process import process_document

router = APIRouter(tags=["documents"])
CHUNK = 1024 * 1024


def _error(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message, "details": {}}}


@router.post("/documents", status_code=202)
async def upload_documents(
    files: list[UploadFile] = File(...),
    allow_duplicate_file: bool = Form(False),
    session: Session = Depends(get_session),
):
    settings = get_settings()
    if len(files) > settings.max_files_per_upload:
        raise ApiError(422, "TOO_MANY_FILES", f"At most {settings.max_files_per_upload} files per request.")

    batch_id = uuid.uuid4()
    tmp_dir = Path(settings.upload_dir) / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    items = []

    for upload in files:
        filename = upload.filename or "unnamed"
        item = {"filename": filename, "outcome": "rejected", "document_id": None,
                "duplicate_of": None, "error": None}
        items.append(item)

        extension = Path(filename).suffix.lower()
        if extension not in SUPPORTED_EXTENSIONS:
            item["error"] = _error("UNSUPPORTED_TYPE", f"File extension '{extension}' is not supported.")
            continue

        temp_path = tmp_dir / f"{uuid.uuid4()}.part"
        digest = hashlib.sha256()
        size = 0
        too_large = False
        try:
            with open(temp_path, "wb") as out:
                while chunk := await upload.read(CHUNK):
                    size += len(chunk)
                    if size > settings.max_upload_bytes:
                        too_large = True
                        break
                    digest.update(chunk)
                    out.write(chunk)
        finally:
            await upload.close()

        if too_large:
            temp_path.unlink(missing_ok=True)
            item["error"] = _error("FILE_TOO_LARGE", f"File exceeds {settings.max_upload_mb} MB.")
            continue
        if size == 0:
            temp_path.unlink(missing_ok=True)
            item["error"] = _error("EMPTY_FILE", "File is empty.")
            continue

        try:
            sniffed = sniff_file(temp_path, filename)
        except IngestionError as e:
            temp_path.unlink(missing_ok=True)
            item["error"] = _error(e.code, e.message)
            continue

        sha256 = digest.hexdigest()
        existing = session.scalar(select(Document).where(Document.sha256 == sha256))
        if existing is not None and not allow_duplicate_file:
            temp_path.unlink(missing_ok=True)
            item.update(outcome="duplicate", document_id=str(existing.id),
                        duplicate_of=str(existing.id))
            continue

        document_id = uuid.uuid4()
        target_dir = Path(settings.upload_dir) / str(document_id)
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / "original"
        os.replace(temp_path, target_path)

        document = Document(
            id=document_id,
            filename=filename,
            storage_path=str(target_path),
            sha256=sha256,
            size_bytes=size,
            mime_type=sniffed.mime,
            kind=sniffed.kind,
            status="queued",
            batch_id=batch_id,
            attempts=1,
        )
        session.add(document)
        session.commit()

        try:
            enqueue(process_document, str(document_id))
        except ApiError:
            # Queue down: do not leave a queued orphan behind.
            shutil.rmtree(target_dir, ignore_errors=True)
            session.delete(document)
            session.commit()
            raise

        item.update(outcome="accepted", document_id=str(document_id))

    return {"batch_id": str(batch_id), "items": items}


@router.get("/documents")
def list_documents(
    status: str | None = None,
    kind: str | None = None,
    batch_id: str | None = None,
    uploaded_from: datetime | None = None,
    uploaded_to: datetime | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
):
    if status and status not in {"uploaded", "queued", "processing", "processed",
                                 "needs_review", "failed", "reviewed"}:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown document status.",
                       {"fields": {"status": "invalid"}})
    if kind and kind not in {"pdf", "image", "spreadsheet", "csv", "unknown"}:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown file kind.",
                       {"fields": {"kind": "invalid"}})
    stmt = select(Document).options(selectinload(Document.invoices))
    count_stmt = select(func.count()).select_from(Document)
    filters = []
    if status:
        filters.append(Document.status == status)
    if kind:
        filters.append(Document.kind == kind)
    if batch_id:
        filters.append(Document.batch_id == parse_uuid(batch_id, "Batch"))
    if uploaded_from:
        filters.append(Document.uploaded_at >= uploaded_from)
    if uploaded_to:
        filters.append(Document.uploaded_at <= uploaded_to)
    for clause in filters:
        stmt = stmt.where(clause)
        count_stmt = count_stmt.where(clause)

    total = int(session.scalar(count_stmt) or 0)
    rows = session.scalars(
        stmt.order_by(Document.uploaded_at.desc()).limit(limit).offset(offset)
    ).all()
    return {"items": [document_to_dict(d) for d in rows], "total": total}


@router.get("/documents/{document_id}")
def get_document_detail(document: Document = Depends(get_document),
                        session: Session = Depends(get_session)):
    document = session.scalar(
        select(Document).where(Document.id == document.id).options(selectinload(Document.invoices))
    )
    return document_to_dict(document)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: str, confirm: bool = Query(False),
                    session: Session = Depends(get_session)):
    if not confirm:
        raise ApiError(400, "CONFIRMATION_REQUIRED", "Pass confirm=true to delete a document.")
    document = session.get(Document, parse_uuid(document_id, "Document"))
    if document is None:
        raise ApiError(404, "NOT_FOUND", "Document was not found")
    shutil.rmtree(Path(document.storage_path).parent, ignore_errors=True)
    session.delete(document)
    session.commit()


@router.get("/documents/{document_id}/status")
def get_document_status(document_id: str, session: Session = Depends(get_session)):
    document = session.scalar(
        select(Document).where(Document.id == parse_uuid(document_id, "Document"))
        .options(selectinload(Document.pages))
    )
    if document is None:
        raise ApiError(404, "NOT_FOUND", "Document was not found")
    latest = session.scalars(
        select(ProcessingHistory).where(ProcessingHistory.document_id == document.id)
        .order_by(ProcessingHistory.started_at.desc()).limit(1)
    ).first()
    return status_info(document, [latest] if latest else [])


@router.get("/documents/{document_id}/result")
def get_document_result(document_id: str, limit: int = Query(50, ge=1, le=200),
                        offset: int = Query(0, ge=0), session: Session = Depends(get_session)):
    document = session.scalar(
        select(Document).where(Document.id == parse_uuid(document_id, "Document"))
        .options(selectinload(Document.invoices))
    )
    if document is None:
        raise ApiError(404, "NOT_FOUND", "Document was not found")
    if document.status in ("uploaded", "queued", "processing"):
        raise ApiError(409, "NOT_FINISHED", "Document is still being processed.")

    invoices = sorted(current_invoices(document), key=lambda i: (i.page_start or 0, i.created_at))
    selected = invoices[offset:offset + limit]
    failed_pages = [p.page_no for p in document.pages if p.method == "failed"]
    warnings: list[str] = []
    for page in document.pages:
        for warning in (page.warnings or []):
            if warning not in warnings:
                warnings.append(warning)
    return {
        "document": document_to_dict(document),
        "invoices": [invoice_to_dict(i) for i in selected],
        "skipped_pages": _skipped_pages(session, document.id),
        "failed_pages": failed_pages,
        "warnings": warnings,
    }


def _skipped_pages(session: Session, document_id) -> list[int]:
    """Pages segmentation deliberately ignored (cover letters, T&Cs).

    Persisted on the latest successful ``segment`` history row so no schema
    change is needed and a resumed/reprocessed document reports the same data.
    """
    row = session.scalars(
        select(ProcessingHistory).where(
            ProcessingHistory.document_id == document_id,
            ProcessingHistory.stage == "segment",
            ProcessingHistory.status == "succeeded",
        ).order_by(ProcessingHistory.started_at.desc()).limit(1)
    ).first()
    return list((row.detail or {}).get("skipped_pages") or []) if row else []


@router.get("/documents/{document_id}/pages")
def list_pages(document_id: str, limit: int = Query(50, ge=1, le=200),
               offset: int = Query(0, ge=0), session: Session = Depends(get_session)):
    document_id = parse_uuid(document_id, "Document")
    total = int(session.scalar(
        select(func.count()).select_from(DocumentPage).where(DocumentPage.document_id == document_id)
    ) or 0)
    rows = session.scalars(
        select(DocumentPage).where(DocumentPage.document_id == document_id)
        .order_by(DocumentPage.page_no).limit(limit).offset(offset)
    ).all()
    return {"items": [page_to_dict(p) for p in rows], "total": total}


@router.get("/documents/{document_id}/pages/{page_no}/image")
def get_page_image(document_id: str, page_no: int, width: int = Query(1000, ge=100, le=2000),
                   session: Session = Depends(get_session)):
    settings = get_settings()
    document = session.get(Document, parse_uuid(document_id, "Document"))
    if document is None:
        raise ApiError(404, "NOT_FOUND", "Document was not found")
    if document.kind in ("spreadsheet", "csv"):
        raise ApiError(404, "NO_IMAGE", "Spreadsheets have no page image; use the page table.")
    if document.page_count and page_no > document.page_count:
        raise ApiError(404, "NOT_FOUND", "Page does not exist")

    cache = Path(settings.upload_dir) / str(document.id) / "render" / f"{page_no}_{width}.png"
    cache.parent.mkdir(parents=True, exist_ok=True)
    if not cache.exists():
        _render_page(document, page_no, width, cache)
    return FileResponse(cache, media_type="image/png")


def _render_page(document: Document, page_no: int, width: int, cache: Path) -> None:
    if document.kind == "pdf":
        import pymupdf as fitz
        try:
            doc = fitz.open(document.storage_path)
            page = doc.load_page(page_no - 1)
            zoom = width / page.rect.width if page.rect.width else 1.0
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            pix.save(cache)
            doc.close()
        except Exception as e:
            raise ApiError(404, "RENDER_FAILED", f"Could not render page: {e}")
    else:
        from PIL import Image
        try:
            with Image.open(document.storage_path) as im:
                im.seek(page_no - 1)
                im = im.convert("RGB")
                ratio = width / im.width
                im = im.resize((width, max(1, int(im.height * ratio))))
                im.save(cache, "PNG")
        except Exception as e:
            raise ApiError(404, "RENDER_FAILED", f"Could not render page: {e}")


@router.get("/documents/{document_id}/history")
def get_history(document_id: str, session: Session = Depends(get_session)):
    document_id = parse_uuid(document_id, "Document")
    rows = session.scalars(
        select(ProcessingHistory).where(ProcessingHistory.document_id == document_id)
        .order_by(ProcessingHistory.started_at.asc())
    ).all()
    return [history_to_dict(r) for r in rows]


@router.post("/documents/{document_id}/reprocess", status_code=202)
def reprocess_document(document_id: str, body: dict | None = None,
                       session: Session = Depends(get_session)):
    from app.api.schemas import ReprocessRequest
    request = ReprocessRequest(**(body or {}))
    document = session.get(Document, parse_uuid(document_id, "Document"))
    if document is None:
        raise ApiError(404, "NOT_FOUND", "Document was not found")
    if document.status in ("queued", "processing"):
        raise ApiError(409, "ALREADY_RUNNING", "Document is already being processed.")
    if document.status != "failed" and not request.force:
        raise ApiError(409, "NOT_FAILED", "Only failed documents can be reprocessed without force=true.")

    from_stage = request.from_stage
    if from_stage is None:
        failed_stage = session.scalar(
            select(ProcessingHistory.stage).where(
                ProcessingHistory.document_id == document.id,
                ProcessingHistory.status == "failed",
            ).order_by(ProcessingHistory.started_at.desc()).limit(1)
        )
        from_stage = failed_stage or "extract_text"

    warning = None
    if document.error_code and document.error_code not in {
        "OCR_UNAVAILABLE", "OCR_FAILED", "PARSE_FAILED", "FILE_NOT_FOUND",
    }:
        warning = "NON_RETRYABLE_ERROR"

    document.attempts += 1
    document.status = "queued"
    document.error_code = None
    document.error_message = None
    session.commit()
    enqueue(process_document, str(document.id), from_stage)

    session.refresh(document)
    latest = session.scalars(
        select(ProcessingHistory).where(ProcessingHistory.document_id == document.id)
        .order_by(ProcessingHistory.started_at.desc()).limit(1)
    ).first()
    info = status_info(document, [latest] if latest else [])
    if warning:
        info["warning"] = warning
    return info
