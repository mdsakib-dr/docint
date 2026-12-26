from app.extraction.llm import HeuristicProvider, validate_schema
from app.ingestion.bn_normalize import (
    bn_to_ascii_digits,
    has_bangla,
    normalize_bn_dates,
    preprocess_bangla,
    translate_bn_labels,
)

BN_INVOICE = """চালান
চালান নং: চা-২০২৪-০০৪২
তারিখ: ১৫ মার্চ ২০২৪
সরবরাহকারী: মেসার্স রহমান ট্রেডার্স
ক্রেতা: গ্লোবেক্স করপোরেশন
উপমোট: ১,০০০.০০
ভ্যাট: ১০০.০০
মোট: ৳ ১,১০০.০০ BDT
"""


def test_bengali_digits_to_ascii():
    assert bn_to_ascii_digits("০১২৩৪৫৬৭৮৯") == "0123456789"
    assert bn_to_ascii_digits("মোট: ১,১০০.৫০") == "মোট: 1,100.50"
    assert bn_to_ascii_digits(None) == ""


def test_translate_labels_longest_first():
    out = translate_bn_labels("উপমোট: ১০০ মোট: ১১০ ভ্যাট: ১০")
    assert "Subtotal" in out and "Total" in out and "Tax" in out
    assert "উপTotal" not in out


def test_bangla_dates_normalized():
    assert normalize_bn_dates("তারিখ: 15 মার্চ 2024") == "তারিখ: 2024-03-15"
    assert normalize_bn_dates("তারিখ: পনেরো মার্চ") == "তারিখ: পনেরো মার্চ"
    assert normalize_bn_dates("15/03/2024") == "2024-03-15"
    assert normalize_bn_dates("31/13/2024") == "31/13/2024"


def test_preprocess_and_heuristic_extract_bangla_invoice():
    assert has_bangla(BN_INVOICE) is True
    text = preprocess_bangla("=== PAGE 1 ===\n" + BN_INVOICE)
    assert "Subtotal" in text and "Total" in text and "Tax" in text
    assert "Taxপোরেশন" not in text and "করপোরেশন" in text
    raw = HeuristicProvider().extract(text)
    assert validate_schema(raw) == []
    fields = raw["fields"]
    assert fields["invoice_number"]["value"] == "চা-2024-0042"
    assert fields["invoice_date"]["value"] == "2024-03-15"
    assert fields["supplier_name"]["value"] == "মেসার্স রহমান ট্রেডার্স"
    assert fields["subtotal"]["value"] == "1000.00"
    assert fields["tax"]["value"] == "100.00"
    assert fields["total"]["value"] == "1100.00"
    assert fields["currency"]["value"] == "BDT"


def test_has_bangla_false_for_english():
    assert has_bangla("Invoice No: INV-1") is False
    assert has_bangla(None) is False
