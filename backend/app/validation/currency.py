"""ISO 4217 helpers: validity, decimal places and symbol disambiguation.

The table is deliberately small (the currencies that realistically appear on
invoices) but complete enough for validation. Unknown codes are rejected.
"""
from __future__ import annotations

# currency code -> decimal places (default 2)
DECIMALS: dict[str, int] = {
    "USD": 2, "EUR": 2, "GBP": 2, "CAD": 2, "AUD": 2, "NZD": 2, "CHF": 2,
    "SEK": 2, "NOK": 2, "DKK": 2, "PLN": 2, "CZK": 2, "HUF": 2, "RON": 2,
    "TRY": 2, "RUB": 2, "UAH": 2, "INR": 2, "PKR": 2, "BDT": 2, "CNY": 2,
    "JPY": 0, "KRW": 0, "VND": 0, "CLP": 0, "ISK": 0, "XOF": 0, "XAF": 0,
    "KWD": 3, "BHD": 3, "OMR": 3, "JOD": 3, "TND": 3, "LYD": 3,
    "SGD": 2, "HKD": 2, "MYR": 2, "THB": 2, "IDR": 2, "PHP": 2, "TWD": 2,
    "AED": 2, "SAR": 2, "QAR": 2, "ILS": 2, "ZAR": 2, "NGN": 2, "KES": 2,
    "EGP": 2, "MAD": 2, "MXN": 2, "BRL": 2, "ARS": 2, "COP": 2, "PEN": 2,
}

# Symbols that map to exactly one currency (safe to auto-use).
SYMBOL_TO_CODE: dict[str, str] = {
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",     # ambiguous in reality (JPY/CNY); resolved only with text signal
    "₹": "INR",
    "₩": "KRW",
    "₽": "RUB",
}

# Symbols that map to several currencies; require another signal in the text.
AMBIGUOUS_SYMBOLS: dict[str, tuple[str, ...]] = {
    "$": ("USD", "CAD", "AUD", "NZD", "SGD", "HKD", "MXN"),
    "¥": ("JPY", "CNY"),
    "kr": ("SEK", "NOK", "DKK", "ISK"),
}


def is_iso(code: str | None) -> bool:
    return bool(code) and code.upper() in DECIMALS


def decimals(code: str | None) -> int:
    """Decimal places for a currency (2 when unknown/null)."""
    return DECIMALS.get((code or "").upper(), 2)


def symbol_candidates(symbol: str) -> tuple[str, ...]:
    """All ISO codes a symbol could mean. Empty when the symbol is unknown."""
    if symbol in AMBIGUOUS_SYMBOLS:
        return AMBIGUOUS_SYMBOLS[symbol]
    code = SYMBOL_TO_CODE.get(symbol)
    return (code,) if code else ()


def resolve_symbol(symbol: str, text: str) -> str | None:
    """Resolve a currency symbol using explicit codes found elsewhere in the text.

    ``$`` alone stays ambiguous (returns None); ``A$`` / ``US$`` or a printed
    ``USD``/``CAD`` disambiguates it.
    """
    upper = text.upper()
    candidates = symbol_candidates(symbol)
    if symbol == "$":
        for prefix, code in (("A$", "AUD"), ("US$", "USD"), ("C$", "CAD"),
                             ("NZ$", "NZD"), ("S$", "SGD"), ("HK$", "HKD")):
            if prefix in upper:
                return code
    for code in candidates:
        if code in upper:
            return code
    return candidates[0] if len(candidates) == 1 else None
