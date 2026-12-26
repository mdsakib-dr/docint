from datetime import date

from app.extraction.models import FIELD_NAMES, ExtractedField, InvoiceDraft, LineItemDraft
from app.validation.rules import validate_draft

TODAY = date(2024, 4, 1)


def make(**overrides):
    values = {
        "invoice_number": "INV-1",
        "invoice_date": "2024-03-15",
        "supplier_name": "Acme Trading Ltd",
        "customer_name": "Globex Corporation",
        "subtotal": "1000.00",
        "tax": "100.00",
        "total": "1100.00",
        "currency": "USD",
    }
    values.update(overrides)
    draft = InvoiceDraft()
    for name in FIELD_NAMES:
        value = values.get(name)
        if value is None:
            draft.fields[name] = ExtractedField.empty()
        else:
            draft.fields[name] = ExtractedField(str(value), 0.95, 1, str(value))
    draft.line_items = [LineItemDraft("Widget", "1", "1000.00", "1000.00")]
    return draft


def rules(draft, **kwargs):
    return [f.rule for f in validate_draft(draft, today=TODAY, **kwargs)]


def test_clean_invoice_has_no_findings():
    assert rules(make()) == []


def test_clean_invoice_with_discount_and_shipping_passes():
    draft = make(discount="100.00", shipping="50.00", total="1050.00")
    assert rules(draft) == []


def test_missing_required_fields():
    found = rules(make(invoice_number=None, invoice_date=None, supplier_name=None,
                       customer_name=None, total=None, currency=None, subtotal=None, tax=None))
    for rule in ("MISSING_INVOICE_NUMBER", "MISSING_DATE", "MISSING_SUPPLIER",
                 "MISSING_CUSTOMER", "MISSING_TOTAL", "MISSING_CURRENCY",
                 "MISSING_SUBTOTAL", "MISSING_TAX"):
        assert rule in found


def test_no_line_items():
    draft = make()
    draft.line_items = []
    assert "NO_LINE_ITEMS" in rules(draft)


def test_negative_amount_only_allowed_for_credit_notes():
    assert "NEGATIVE_AMOUNT" in rules(make(total="-5.00"))
    credit = make(total="-5.00")
    credit.document_type = "credit_note"
    assert "NEGATIVE_AMOUNT" not in rules(credit)


def test_zero_total():
    assert "ZERO_TOTAL" in rules(make(subtotal="0.00", tax="0.00", total="0.00"))


def test_amount_precision_respects_currency_decimals():
    assert "AMOUNT_PRECISION" in rules(make(currency="JPY", subtotal="1000", tax="100", total="1100.5"))
    assert "AMOUNT_PRECISION" not in rules(make(total="1100.5"))


def test_lines_ne_subtotal():
    assert "LINES_NE_SUBTOTAL" in rules(make(subtotal="1010.00", total="1110.00"))


def test_subtotal_tax_ne_total():
    assert "SUBTOTAL_TAX_NE_TOTAL" in rules(make(total="1200.00"))


def test_lines_tax_ne_total_when_subtotal_missing():
    draft = make(subtotal=None, total="1200.00")
    assert "LINES_TAX_NE_TOTAL" in rules(draft)


def test_tax_rate_implausible():
    assert "TAX_RATE_IMPLAUSIBLE" in rules(make(tax="500.00", total="1500.00"))


def test_tax_rate_inconsistent():
    draft = make(tax="50.00", total="1050.00")
    draft.line_items[0].tax_rate = "10"
    assert "TAX_RATE_INCONSISTENT" in rules(draft)


def test_supplier_and_customer_swap():
    assert "SUPPLIER_EQ_CUSTOMER" in rules(make(customer_name="Acme Trading Ltd."))


def test_number_format_suspect():
    assert "NUMBER_FORMAT_SUSPECT" in rules(make(invoice_number="-"))


def test_line_arithmetic_and_negative_quantity():
    draft = make()
    draft.line_items[0].amount = "999.00"
    assert "LINE_ARITHMETIC" in rules(draft)
    draft = make()
    draft.line_items[0].quantity = "-1"
    assert "LINE_NEGATIVE_QTY" in rules(draft)


def test_dates_future_and_old():
    assert "DATE_FUTURE" in rules(make(invoice_date="2024-05-01"))
    assert "DATE_TOO_OLD" in rules(make(invoice_date="2010-01-01"))


def test_unknown_currency():
    assert "CURRENCY_UNKNOWN" in rules(make(currency="XYZ"))


def test_evidence_rejected_field_is_an_error():
    draft = make()
    draft.fields["total"].value = None
    draft.fields["total"].warnings.append("EVIDENCE_REJECTED")
    found = rules(draft)
    assert "EVIDENCE_REJECTED" in found and "MISSING_TOTAL" in found


def test_low_confidence_field():
    draft = make()
    draft.fields["total"].confidence = 0.5
    assert "LOW_CONFIDENCE_FIELD" in rules(draft)


def test_rounding_noise_is_tolerated():
    draft = make(subtotal="4.00", tax="0.40", total="4.40")
    draft.line_items = [LineItemDraft("x", "1", "0.333", "0.333") for _ in range(12)]
    assert "LINES_NE_SUBTOTAL" not in rules(draft)
