from app.extraction.evidence import apply_evidence_check
from app.extraction.models import ExtractedField, InvoiceDraft
from app.ingestion.types import PageResult


def _page(text, conf=None):
    return PageResult(1, text, "ocr" if conf is not None else "text_layer", ocr_confidence=conf)


def test_fabricated_value_is_rejected():
    page = _page("Invoice No: A-1\nTotal: 100.00")
    draft = InvoiceDraft()
    draft.fields["invoice_number"] = ExtractedField("A-1", 0.9, 1, "Invoice No: A-1")
    draft.fields["total"] = ExtractedField("999.00", 0.99, 1, "Total: 100.00")
    apply_evidence_check(draft, {1: page})
    assert draft.fields["total"].value is None
    assert draft.fields["total"].rejected_value == "999.00"
    assert "EVIDENCE_REJECTED" in draft.fields["total"].warnings
    assert draft.fields["invoice_number"].value == "A-1"


def test_evidence_outside_supplied_pages_is_rejected():
    draft = InvoiceDraft()
    draft.fields["total"] = ExtractedField("100.00", 0.9, 1, "Total: 100.00")
    apply_evidence_check(draft, {1: _page("nothing here")})
    assert draft.fields["total"].value is None


def test_amount_written_with_spaces_still_matches():
    page = _page("Total: 1 100,00")
    draft = InvoiceDraft()
    draft.fields["total"] = ExtractedField("1100.00", 0.9, 1, "Total: 1 100,00")
    apply_evidence_check(draft, {1: page})
    assert draft.fields["total"].value == "1100.00"
    assert draft.fields["total"].evidence_ok is True


def test_ocr_confidence_reduces_final_confidence():
    page = _page("Total: 100.00", conf=80.0)
    draft = InvoiceDraft()
    draft.fields["total"] = ExtractedField("100.00", 0.9, 1, "Total: 100.00")
    apply_evidence_check(draft, {1: page})
    assert draft.fields["total"].confidence == 0.72


def test_ambiguous_amount_gets_penalty():
    page = _page("Total: 1,234")
    draft = InvoiceDraft()
    field = ExtractedField("1234", 0.9, 1, "Total: 1,234")
    field.warnings.append("AMOUNT_AMBIGUOUS")
    draft.fields["total"] = field
    apply_evidence_check(draft, {1: page})
    assert draft.fields["total"].confidence == 0.63  # 0.9 * 0.7
