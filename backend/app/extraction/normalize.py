"""Normalizers shared by extraction, validation, dedup, reconciliation and search.

Ambiguity is never resolved by guessing: when the format cannot be decided, the
parser returns ``None`` plus a coded warning, and the invoice is routed to a
human reviewer.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

# ---------------------------------------------------------------------------
# text normalization
# ---------------------------------------------------------------------------
_ZERO_WIDTH = re.compile(r"[\u200b-\u200d\ufeff]")
_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_NON_ALNUM = re.compile(r"[^A-Z0-9]")
_LEGAL_SUFFIXES = {
    "ltd", "limited", "inc", "llc", "gmbh", "sa", "pty", "co", "corp",
    "corporation", "plc", "ag", "bv", "nv", "srl", "spa", "kg", "oy", "ab",
}


def normalize_evidence_text(s: str | None) -> str:
    """NFKC + lowercase + collapsed whitespace, used by the evidence check."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s)
    s = _ZERO_WIDTH.sub("", s)
    s = s.lower()
    return _WS.sub(" ", s).strip()


def norm_number(s: str | None) -> str:
    """Uppercase alphanumerics only; strip leading zeros when fully numeric.

    ``inv-2024/0042`` -> ``INV20240042``; ``000123`` -> ``123``.
    """
    if not s:
        return ""
    out = _NON_ALNUM.sub("", s.upper())
    if out.isdigit():
        out = out.lstrip("0") or "0"
    return out


def norm_supplier(s: str | None) -> str:
    """Lowercase, ``&`` -> ``and``, drop punctuation/legal suffix, collapse spaces."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s).lower().replace("&", " and ")
    s = _PUNCT.sub(" ", s)
    words = [w for w in s.split() if w]
    while words and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


# ---------------------------------------------------------------------------
# amounts
# ---------------------------------------------------------------------------
_CURRENCY_CHARS = re.compile(r"[€£¥₹₩₽$]")
_CURRENCY_CODE = re.compile(r"\b[A-Z]{3}\b")
_NON_NUMERIC = re.compile(r"[^0-9,.\-]")

_HINT_COMMA_DECIMAL = {"comma_decimal", "decimal_comma", "eu", "eur"}
_HINT_DOT_DECIMAL = {"dot_decimal", "decimal_dot", "us", "uk", "en"}


def _decimal_from(text: str) -> Decimal | None:
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        return None


def parse_amount(value: str | None, locale_hint: str | None = None) -> tuple[Decimal | None, list[str]]:
    """Parse a printed amount into a ``Decimal``.

    Returns ``(amount, warnings)``. Warnings are stable codes:
    ``AMOUNT_AMBIGUOUS`` / ``AMOUNT_INVALID``. Never returns a float.
    """
    if value is None:
        return None, []
    raw = str(value).strip()
    if not raw:
        return None, ["AMOUNT_INVALID"]

    negative = raw.startswith("(") and raw.endswith(")")
    cleaned = _CURRENCY_CHARS.sub("", raw)
    cleaned = _CURRENCY_CODE.sub("", cleaned)
    cleaned = cleaned.replace("\u00a0", " ").replace("\u202f", " ").replace(" ", "")
    cleaned = _NON_NUMERIC.sub("", cleaned)
    if negative:
        cleaned = "-" + cleaned.replace("-", "")
    if not cleaned or cleaned in {"-", ".", ","}:
        return None, ["AMOUNT_INVALID"]

    has_comma, has_dot = "," in cleaned, "." in cleaned
    hint = (locale_hint or "").lower()
    warnings: list[str] = []

    if has_comma and has_dot:
        # The LAST separator is the decimal separator.
        decimal_sep = "," if cleaned.rfind(",") > cleaned.rfind(".") else "."
        thousands_sep = "." if decimal_sep == "," else ","
        cleaned = cleaned.replace(thousands_sep, "").replace(decimal_sep, ".")
    elif has_comma or has_dot:
        sep = "," if has_comma else "."
        parts = cleaned.split(sep)
        # >2 parts means the separator is a thousands separator (1,234,567).
        if len(parts) > 2:
            cleaned = cleaned.replace(sep, "")
        else:
            frac = parts[1]
            if len(frac) == 3 and len(parts[0].lstrip("-")) <= 3:
                # "1,234" / "1.234": thousands or 3-decimal value.
                if hint in _HINT_COMMA_DECIMAL and sep == ",":
                    cleaned = cleaned.replace(",", ".")
                elif hint in _HINT_DOT_DECIMAL:
                    # Dot-decimal locale: a comma here is a thousands separator.
                    cleaned = cleaned.replace(",", "")
                else:
                    warnings.append("AMOUNT_AMBIGUOUS")
                    return None, warnings
            elif len(frac) in (1, 2):
                cleaned = cleaned.replace(sep, ".")
            elif len(frac) in (4, 5):
                cleaned = cleaned.replace(sep, ".")
            else:
                warnings.append("AMOUNT_AMBIGUOUS")
                return None, warnings

    amount = _decimal_from(cleaned)
    if amount is None:
        return None, ["AMOUNT_INVALID"]
    return amount, warnings


# ---------------------------------------------------------------------------
# dates
# ---------------------------------------------------------------------------
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_NUMERIC_DATE = re.compile(r"^(\d{1,4})[./-](\d{1,2})[./-](\d{1,4})$")
_MONTH_NAMES = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_TEXT_DATE = re.compile(r"^(\d{1,2})\s+([A-Za-z]+)\s+(\d{2,4})$")
_TEXT_DATE_US = re.compile(r"^([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{2,4})$")


def _fix_year(y: int) -> int:
    if y >= 100:
        return y
    return 2000 + y if y < 70 else 1900 + y


def parse_date(value: str | None, day_first_hint: bool | None = None) -> tuple[date | None, list[str]]:
    """Parse a printed date into a ``date``. Ambiguous dd/mm vs mm/dd -> None."""
    if value is None:
        return None, []
    raw = str(value).strip()
    if not raw:
        return None, ["DATE_INVALID"]

    m = _ISO.match(raw)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3])), []
        except ValueError:
            return None, ["DATE_INVALID"]

    m = _NUMERIC_DATE.match(raw)
    if m:
        a, b, c = int(m[1]), int(m[2]), int(m[3])
        if a > 31:                       # YYYY/MM/DD
            try:
                return date(a, b, c), []
            except ValueError:
                return None, ["DATE_INVALID"]
        year = _fix_year(c)
        if a <= 12 and b <= 12 and a != b:
            if day_first_hint is True:
                day, month = a, b
            elif day_first_hint is False:
                day, month = b, a
            else:
                return None, ["DATE_AMBIGUOUS"]
        elif a > 12:                     # unambiguous dd/mm
            day, month = a, b
        else:                            # b > 12 -> mm/dd
            day, month = b, a
        try:
            return date(year, month, day), []
        except ValueError:
            return None, ["DATE_INVALID"]

    m = _TEXT_DATE.match(raw)
    if m:
        name = m[2].lower()
        if name in _MONTH_NAMES:
            try:
                return date(_fix_year(int(m[3])), _MONTH_NAMES[name], int(m[1])), []
            except ValueError:
                return None, ["DATE_INVALID"]

    m = _TEXT_DATE_US.match(raw)
    if m:
        name = m[1].lower()
        if name in _MONTH_NAMES:
            try:
                return date(_fix_year(int(m[3])), _MONTH_NAMES[name], int(m[2])), []
            except ValueError:
                return None, ["DATE_INVALID"]

    try:
        return datetime.fromisoformat(raw).date(), []
    except ValueError:
        return None, ["DATE_INVALID"]


def to_iso(value: date | datetime | None) -> str | None:
    return value.isoformat()[:10] if value else None
