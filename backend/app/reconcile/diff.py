"""Field-level comparison for a matched invoice pair (spec 07 §4)."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.extraction.normalize import norm_number, norm_supplier
from app.validation import currency as currency_mod

AMOUNT_FIELDS = ("subtotal", "tax", "total", "discount", "shipping")
TEXT_FIELDS = ("invoice_number", "invoice_date", "supplier_name", "customer_name", "currency")


def _sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    try:
        from rapidfuzz import fuzz
        return fuzz.ratio(a, b) / 100.0
    except ImportError:
        from difflib import SequenceMatcher
        return SequenceMatcher(None, a, b).ratio()


def _tol(dp: int) -> Decimal:
    return Decimal(1).scaleb(-dp)


def _fmt(value: Any) -> str | None:
    return None if value is None else str(value)


def compare_invoices(left: Any, right: Any) -> tuple[str, list[dict]]:
    """Return (match_status, diffs). A different currency is always a diff."""
    diffs: list[dict] = []

    if norm_number(left.invoice_number) != norm_number(right.invoice_number):
        diffs.append({"field": "invoice_number", "left": _fmt(left.invoice_number),
                      "right": _fmt(right.invoice_number), "delta": None})

    if left.invoice_date != right.invoice_date:
        diffs.append({"field": "invoice_date", "left": _fmt(left.invoice_date),
                      "right": _fmt(right.invoice_date), "delta": None})

    for field in ("supplier_name", "customer_name"):
        a = norm_supplier(getattr(left, field))
        b = norm_supplier(getattr(right, field))
        if a != b and _sim(a, b) < 0.9:
            diffs.append({"field": field, "left": _fmt(getattr(left, field)),
                          "right": _fmt(getattr(right, field)), "delta": None})

    same_currency = (left.currency or "").upper() == (right.currency or "").upper()
    if not same_currency:
        diffs.append({"field": "currency", "left": _fmt(left.currency),
                      "right": _fmt(right.currency), "delta": None})

    dp = currency_mod.decimals(left.currency or right.currency)
    for field in AMOUNT_FIELDS:
        a, b = getattr(left, field, None), getattr(right, field, None)
        if a is None and b is None:
            continue
        if a is None or b is None:
            diffs.append({"field": field, "left": _fmt(a), "right": _fmt(b), "delta": None})
            continue
        if not same_currency:
            diffs.append({"field": field, "left": _fmt(a), "right": _fmt(b), "delta": None})
            continue
        delta = Decimal(str(b)) - Decimal(str(a))
        if abs(delta) > _tol(dp):
            diffs.append({"field": field, "left": _fmt(a), "right": _fmt(b),
                          "delta": format(delta, "f")})

    left_lines = list(getattr(left, "line_items", []) or [])
    right_lines = list(getattr(right, "line_items", []) or [])
    if left_lines or right_lines:
        unmatched_left, unmatched_right = _match_lines(left_lines, right_lines)
        if len(left_lines) != len(right_lines) or unmatched_left or unmatched_right:
            diffs.append({
                "field": "line_items",
                "left": str(len(left_lines)),
                "right": str(len(right_lines)),
                "delta": None,
                "unmatched_left": unmatched_left,
                "unmatched_right": unmatched_right,
            })

    return ("mismatch" if diffs else "matched"), diffs


def _match_lines(left_lines: list[Any], right_lines: list[Any]) -> tuple[list[int], list[int]]:
    """Match lines by amount first, then description similarity >= 0.8."""
    used_right: set[int] = set()
    unmatched_left: list[int] = []
    for i, line in enumerate(left_lines):
        left_amount = getattr(line, "amount", None)
        matched = False
        for j, other in enumerate(right_lines):
            if j in used_right:
                continue
            if left_amount is not None and getattr(other, "amount", None) == left_amount:
                used_right.add(j)
                matched = True
                break
        if matched:
            continue
        left_desc = getattr(line, "description", "") or ""
        for j, other in enumerate(right_lines):
            if j in used_right:
                continue
            if _sim(left_desc, getattr(other, "description", "") or "") >= 0.8:
                used_right.add(j)
                matched = True
                break
        if not matched:
            unmatched_left.append(i)
    unmatched_right = [j for j in range(len(right_lines)) if j not in used_right]
    return unmatched_left, unmatched_right
