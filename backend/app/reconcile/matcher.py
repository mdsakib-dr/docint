"""Invoice matching for cross-verification (spec 07).

Stages run in order; an invoice is matched at most once. The matcher returns
pairs + leftovers, and never silently guesses between near-identical candidates.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import re

from app.extraction.normalize import norm_number, norm_supplier

ACCEPT_SCORE = 0.75
RUNNER_UP_MARGIN = 0.10


@dataclass
class Pair:
    left: Any
    right: Any | None
    status: str                 # matched | ambiguous | missing_in_right | missing_in_left
    method: str | None
    score: float | None


def _sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    try:
        from rapidfuzz import fuzz
        return fuzz.ratio(a, b) / 100.0
    except ImportError:
        from difflib import SequenceMatcher
        return SequenceMatcher(None, a, b).ratio()


def _amount_closeness(a: Decimal | None, b: Decimal | None) -> float:
    if a is None or b is None:
        return 0.0
    high = max(abs(a), abs(b), Decimal(1))
    return 1.0 - min(1.0, float(abs(a - b) / high))


def _date_closeness(a: date | None, b: date | None) -> float:
    if a is None or b is None:
        return 0.0
    return 1.0 - min(1.0, abs((a - b).days) / 7.0)


def composite_score(left: Any, right: Any) -> float:
    supplier = _sim(norm_supplier(left.supplier_name), norm_supplier(right.supplier_name))
    amount = _amount_closeness(left.total, right.total)
    when = _date_closeness(left.invoice_date, right.invoice_date)
    number = _sim(norm_number(left.invoice_number), norm_number(right.invoice_number))
    return round(0.4 * supplier + 0.3 * amount + 0.2 * when + 0.1 * number, 4)


def _number(inv: Any) -> str:
    return inv.norm_number or norm_number(inv.invoice_number)


def _supplier(inv: Any) -> str:
    return inv.norm_supplier or norm_supplier(inv.supplier_name)


def _digits(inv: Any) -> str:
    """Trailing digit run with leading zeros removed (INV-001 and 001 -> 1)."""
    m = re.search(r"(\d+)$", _number(inv))
    return (m.group(1).lstrip("0") or "0") if m else ""


def _number_compatible(a: str, b: str) -> bool:
    """INV-001 == 001 and INV-001 == Inv 001; L-1 != R-1."""
    if a == b:
        return True
    da, db = a[-1:], b[-1:]
    if not a or not b:
        return False
    ma = re.search(r"(\d+)$", a)
    mb = re.search(r"(\d+)$", b)
    if not ma or not mb:
        return False
    da = ma.group(1).lstrip("0") or "0"
    db = mb.group(1).lstrip("0") or "0"
    if da != db:
        return False
    return a.isdigit() or b.isdigit() or a.endswith(b) or b.endswith(a)


def _fuzzy_candidates(left_pool: list[Any], right_pool: list[Any]) -> list[tuple[Any, Any]]:
    """Block before scoring so 5k x 5k never becomes an all-pairs loop."""
    if len(left_pool) * len(right_pool) <= 50_000:
        return [(l, r) for l in left_pool for r in right_pool]

    by_date: dict[date, list[Any]] = {}
    by_supplier: dict[str, list[Any]] = {}
    for right in right_pool:
        if right.invoice_date:
            by_date.setdefault(right.invoice_date, []).append(right)
        key = _supplier(right).split(" ")[0][:4]
        if key:
            by_supplier.setdefault(key, []).append(right)

    pairs: list[tuple[Any, Any]] = []
    for left in left_pool:
        candidates: list[Any] = []
        if left.invoice_date:
            candidates += by_date.get(left.invoice_date, [])
        key = _supplier(left).split(" ")[0][:4]
        if key:
            candidates += by_supplier.get(key, [])
        seen: set[int] = set()
        for right in candidates:
            if id(right) in seen:
                continue
            seen.add(id(right))
            pairs.append((left, right))
    return pairs


def match_invoices(lefts: list[Any], rights: list[Any]) -> list[Pair]:
    """Match two invoice sets. Returned order: pairs first, then leftovers."""
    left_by_number: dict[str, list[Any]] = {}
    right_by_number: dict[str, list[Any]] = {}
    right_by_digits: dict[str, list[Any]] = {}
    for inv in lefts:
        n = _number(inv)
        if n:
            left_by_number.setdefault(n, []).append(inv)
    for inv in rights:
        n = _number(inv)
        if n:
            right_by_number.setdefault(n, []).append(inv)
        digits = _digits(inv)
        if digits:
            right_by_digits.setdefault(digits, []).append(inv)

    used_left: set[int] = set()
    used_right: set[int] = set()
    pairs: list[Pair] = []

    # 1. Exact number + supplier.
    for number, l_candidates in left_by_number.items():
        for left in l_candidates:
            for right in right_by_number.get(number, []):
                if id(right) in used_right:
                    continue
                if _supplier(left) == _supplier(right):
                    pairs.append(Pair(left, right, "matched", "exact_number", 1.0))
                    used_left.add(id(left))
                    used_right.add(id(right))
                    break

    # 2. Normalized number + similar supplier. "INV-001", "001" and "Inv 001"
    # share the trailing digit run, so they match before fuzzy scoring.
    for left in lefts:
        if id(left) in used_left:
            continue
        candidates = list(right_by_number.get(_number(left), []))
        candidates += right_by_digits.get(_digits(left), [])
        seen = set()
        for right in candidates:
            if id(right) in used_right or id(right) in seen:
                continue
            seen.add(id(right))
            if _number_compatible(_number(left), _number(right)):
                if _sim(_supplier(left), _supplier(right)) >= 0.6:
                    pairs.append(Pair(left, right, "matched", "normalized_number",
                                      _sim(_supplier(left), _supplier(right))))
                    used_left.add(id(left))
                    used_right.add(id(right))
                    break

    # 3. Fuzzy composite on the remainder.
    left_pool = [l for l in lefts if id(l) not in used_left]
    right_pool = [r for r in rights if id(r) not in used_right]
    candidates = _fuzzy_candidates(left_pool, right_pool)

    scored: dict[int, list[tuple[float, Any]]] = {}
    for left, right in candidates:
        if id(left) in used_left or id(right) in used_right:
            continue
        score = composite_score(left, right)
        scored.setdefault(id(left), []).append((score, right))

    ranked: list[tuple[float, Any, Any]] = []
    for left in left_pool:
        options = sorted(scored.get(id(left), []), key=lambda x: x[0], reverse=True)
        if not options:
            continue
        best_score, best_right = options[0]
        runner_up = options[1][0] if len(options) > 1 else 0.0
        if best_score >= ACCEPT_SCORE and (best_score - runner_up) >= RUNNER_UP_MARGIN:
            ranked.append((best_score, left, best_right))
        elif best_score >= ACCEPT_SCORE:
            pairs.append(Pair(left, best_right, "ambiguous", "fuzzy_composite", best_score))
            used_left.add(id(left))
            used_right.add(id(best_right))

    # Greedy assignment over globally sorted scores.
    for score, left, right in sorted(ranked, key=lambda x: x[0], reverse=True):
        if id(left) in used_left or id(right) in used_right:
            continue
        pairs.append(Pair(left, right, "matched", "fuzzy_composite", score))
        used_left.add(id(left))
        used_right.add(id(right))

    for left in lefts:
        if id(left) not in used_left:
            pairs.append(Pair(left, None, "missing_in_right", None, None))
    for right in rights:
        if id(right) not in used_right:
            pairs.append(Pair(None, right, "missing_in_left", None, None))
    return pairs
