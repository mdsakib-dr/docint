"""Pipeline + duplicate detection against a real PostgreSQL database."""
import uuid
from pathlib import Path

from sqlalchemy import func, select

from app.db.models import Document, DocumentPage, Invoice
from app.tasks.pipeline import run_pipeline


def _document(db, path: Path, sha: str) -> Document:
    document = Document(
        id=uuid.uuid4(), filename=path.name, storage_path=str(path), sha256=sha,
        size_bytes=path.stat().st_size, kind="pdf", status="queued",
    )
    db.add(document)
    db.commit()
    return document


def test_pipeline_is_idempotent_and_reprocess_supersedes(db, tmp_path, sample_pdf_bytes):
    path = tmp_path / "invoice.pdf"
    path.write_bytes(sample_pdf_bytes)
    document = _document(db, path, "c" * 64)

    assert run_pipeline(document.id).status in ("processed", "needs_review")
    assert db.scalar(select(func.count()).select_from(DocumentPage).where(
        DocumentPage.document_id == document.id)) == 1
    assert db.scalar(select(func.count()).select_from(Invoice).where(
        Invoice.document_id == document.id, Invoice.superseded_at.is_(None))) == 1

    assert run_pipeline(document.id, from_stage="extract_text").status in ("processed", "needs_review")
    assert db.scalar(select(func.count()).select_from(DocumentPage).where(
        DocumentPage.document_id == document.id)) == 1        # upsert, no duplicate page
    assert db.scalar(select(func.count()).select_from(Invoice).where(
        Invoice.document_id == document.id, Invoice.superseded_at.is_(None))) == 1
    total = db.scalar(select(func.count()).select_from(Invoice).where(
        Invoice.document_id == document.id))
    assert total == 2                                          # old row kept for audit


def test_exact_duplicate_invoice_is_flagged(db, tmp_path, sample_pdf_bytes):
    first_path = tmp_path / "first.pdf"
    second_path = tmp_path / "second.pdf"
    first_path.write_bytes(sample_pdf_bytes)
    second_path.write_bytes(sample_pdf_bytes)
    first = _document(db, first_path, "d" * 64)
    second = _document(db, second_path, "e" * 64)

    run_pipeline(first.id)
    run_pipeline(second.id)

    rules = {finding.rule for finding in db.scalars(select(Invoice.validation_errors.property.mapper.class_)).all()}
    assert "DUPLICATE_INVOICE_EXACT" in rules
