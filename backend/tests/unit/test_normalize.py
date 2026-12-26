from datetime import date
from decimal import Decimal

from app.extraction.normalize import (
    norm_number, norm_supplier, normalize_evidence_text, parse_amount, parse_date,
)


def test_norm_number():
    assert norm_number("inv-2024/0042") == "INV20240042"
    assert norm_number("000123") == "123"
    assert norm_number(None) == ""


def test_norm_supplier_drops_legal_suffix_and_punctuation():
    assert norm_supplier("Acme Trading Ltd.") == "acme trading"
    assert norm_supplier("Smith & Sons, Inc.") == "smith and sons"
    assert norm_supplier("Müller GmbH") == "müller"


def test_evidence_normalization():
    assert normalize_evidence_text("  Total:\u00a0 1,100.00  ") == "total: 1,100.00"


def test_parse_amount_formats():
    assert parse_amount("1.234,50")[0] == Decimal("1234.50")
    assert parse_amount("1,234.50")[0] == Decimal("1234.50")
    assert parse_amount("(45.00)")[0] == Decimal("-45.00")
    assert parse_amount("1 100,00")[0] == Decimal("1100.00")
    assert parse_amount("1100.00")[0] == Decimal("1100.00")


def test_parse_amount_ambiguity_is_not_guessed():
    value, warnings = parse_amount("1,234")
    assert value is None and "AMOUNT_AMBIGUOUS" in warnings
    assert parse_amount("1,234", locale_hint="dot_decimal")[0] == Decimal("1234")


def test_parse_date_formats():
    assert parse_date("2024-03-15")[0] == date(2024, 3, 15)
    assert parse_date("15 Mar 2024")[0] == date(2024, 3, 15)
    assert parse_date("15/03/24", day_first_hint=True)[0] == date(2024, 3, 15)
    assert parse_date("03/04/2024")[0] is None
    assert "DATE_AMBIGUOUS" in parse_date("03/04/2024")[1]
    assert parse_date("2024-13-45")[1] == ["DATE_INVALID"]
