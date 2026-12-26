"""Bangla text normalization for invoice extraction.

Preprocesses OCR/text-layer output before the heuristic/LLM extractor:
  * Bengali digits (০-৯) -> ASCII digits
  * taka sign -> BDT, common date/amount separators normalized
  * common Bangla invoice labels translated to the English labels the
    deterministic extractor and prompts understand
"""
from __future__ import annotations

import re

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
# Bengali currency: taka sign (single char) + words (multi-char, handled separately).
_TAKA_SIGN = str.maketrans({"৳": " BDT "})
_CURRENCY_WORDS = ("টাকায়", "টাকা")

# Longest labels first so "মোট" doesn't rewrite "উপমোট" and "ভ্যাট" wins over "কর".
_LABELS: tuple[tuple[str, str], ...] = (
    ("সরবরাহকারী", "Supplier"),
    ("সরবরাহকারী প্রতিষ্ঠান", "Supplier"),
    ("ক্রেতা", "Customer"),
    ("গ্রাহক", "Customer"),
    ("চালান নম্বর", "Invoice No"),
    ("চালান নং", "Invoice No"),
    ("ইনভয়েস নম্বর", "Invoice No"),
    ("ইনভয়েস নং", "Invoice No"),
    ("বিল নম্বর", "Invoice No"),
    ("বিল নং", "Invoice No"),
    ("ইস্যু তারিখ", "Date"),
    ("তারিখ", "Date"),
    ("উপমোট", "Subtotal"),
    ("মোট পরিমাণ", "Total"),
    ("সর্বমোট", "Total"),
    ("প্রদেয়", "Total"),
    ("মোট", "Total"),
    ("মূল্য সংযোজন কর", "Tax"),
    ("ভ্যাট", "Tax"),
    ("কর", "Tax"),
    ("মুদ্রা", "Currency"),
    ("একক মূল্য", "Unit Price"),
    ("পরিমাণ", "Quantity"),
    ("ছাড়", "Discount"),
    ("পরিবহন", "Shipping"),
)
_LABEL_MAP = {bn: en for bn, en in _LABELS}

# Bangla month names -> numeric months, used for dates like "১৫ মার্চ ২০২৪".
_MONTHS = {
    "জানুয়ারি": 1, "জানুয়ারি": 1, "ফেব্রুয়ারি": 2, "ফেব্রুয়ারি": 2,
    "মার্চ": 3, "এপ্রিল": 4, "মে": 5, "জুন": 6, "জুলাই": 7,
    "আগস্ট": 8, "সেপ্টেম্বর": 9, "অক্টোবর": 10, "নভেম্বর": 11, "ডিসেম্বর": 12,
}
_BN_DATE = re.compile(r"(\d{1,2})\s+(জানুয়ারি|জানুয়ারি|ফেব্রুয়ারি|ফেব্রুয়ারি|মার্চ|এপ্রিল|মে|জুন|জুলাই|আগস্ট|সেপ্টেম্বর|অক্টোবর|নভেম্বর|ডিসেম্বর)\s+(\d{4})")
_DMY_SLASH = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b")


def bn_to_ascii_digits(text: str | None) -> str:
    """Replace Bengali digits with ASCII digits."""
    if not text:
        return ""
    return text.translate(_BN_DIGITS)


def translate_bn_labels(text: str | None) -> str:
    """Rewrite common Bangla invoice labels to English (longest labels first)."""
    if not text:
        return ""
    out = text
    for bn, en in sorted(_LABELS, key=lambda pair: len(pair[0]), reverse=True):
        pattern = rf"(?<![\u0980-\u09FF]){re.escape(bn)}(?![\u0980-\u09FF])"
        out = re.sub(pattern, en, out)
    return out


def normalize_bn_dates(text: str | None) -> str:
    """Convert Bangla month-name dates and d/m/Y slash dates to ISO where clear."""
    if not text:
        return ""
    out = text

    def month_repl(match: re.Match) -> str:
        day, month, year = match.group(1), _MONTHS[match.group(2)], match.group(3)
        return f"{year}-{month:02d}-{int(day):02d}"

    out = _BN_DATE.sub(month_repl, out)

    def dmy_repl(match: re.Match) -> str:
        day, month, year = int(match.group(1)), int(match.group(2)), match.group(3)
        if 1 <= day <= 31 and 1 <= month <= 12:
            return f"{year}-{month:02d}-{day:02d}"
        return match.group(0)

    return _DMY_SLASH.sub(dmy_repl, out)


def preprocess_bangla(text: str | None) -> str:
    """Full Bangla preprocessing pipeline (digits, currency, labels, dates)."""
    if not text:
        return ""
    out = bn_to_ascii_digits(text)
    out = out.translate(_TAKA_SIGN)
    for word in _CURRENCY_WORDS:
        out = out.replace(word, " BDT ")
    out = translate_bn_labels(out)
    out = normalize_bn_dates(out)
    out = re.sub(r"[ \t]+", " ", out)
    return out


def has_bangla(text: str | None) -> bool:
    if not text:
        return False
    return any("\u0980" <= ch <= "\u09ff" for ch in text)
