"""Review-routing policy (spec 06 §6)."""
from __future__ import annotations

from app.validation.rules import Finding


def route(findings: list[Finding], min_confidence: float, review_confidence: float,
          acknowledged: set[tuple[str, str | None]] | None = None) -> str:
    """Return ``needs_review`` or ``ok`` from findings + confidence."""
    acknowledged = acknowledged or set()
    for f in findings:
        if f.severity == "error":
            return "needs_review"
    for f in findings:
        if f.severity == "warning" and (f.rule, f.field) not in acknowledged:
            return "needs_review"
    if min_confidence < review_confidence:
        return "needs_review"
    return "ok"


def document_status(invoice_statuses: list[str]) -> str:
    """Aggregate invoice review statuses into a document status."""
    if not invoice_statuses:
        return "processed"
    if "needs_review" in invoice_statuses:
        return "needs_review"
    if all(status in ("corrected", "approved") for status in invoice_statuses):
        return "reviewed"
    return "processed"
