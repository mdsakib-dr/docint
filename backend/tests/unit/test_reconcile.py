from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.extraction.normalize import norm_number, norm_supplier
from app.reconcile.diff import compare_invoices
from app.reconcile.matcher import match_invoices


def inv(number, supplier, total, day=15, currency="USD", lines=None):
    obj = SimpleNamespace(
        invoice_number=number, supplier_name=supplier, customer_name="Buyer Ltd",
        total=Decimal(total), invoice_date=date(2024, 3, day), currency=currency,
        line_items=lines or [],
    )
    obj.norm_number = norm_number(number)
    obj.norm_supplier = norm_supplier(supplier)
    return obj


def test_identical_sets_all_match():
    pairs = match_invoices([inv("A-1", "Acme", "100")], [inv("A-1", "Acme", "100")])
    assert pairs[0].status == "matched" and pairs[0].method == "exact_number"


def test_amount_change_detected_as_mismatch():
    left = inv("A-1", "Acme", "100")
    right = inv("A-1", "Acme", "110")
    status, diffs = compare_invoices(left, right)
    assert status == "mismatch"
    assert diffs[0]["field"] == "total" and diffs[0]["delta"] == "10"


def test_number_formatted_differently_matches():
    pairs = match_invoices([inv("INV-001", "Acme", "100")], [inv("001", "Acme", "100")])
    assert pairs[0].status == "matched"
    assert pairs[0].method in ("exact_number", "normalized_number")


def test_missing_on_each_side():
    pairs = match_invoices([inv("A-1", "Acme", "100")], [inv("B-2", "Globex", "500", day=20)])
    statuses = {p.status for p in pairs}
    assert statuses == {"missing_in_right", "missing_in_left"}


def test_ambiguous_when_two_candidates_are_close():
    left = inv("L-1", "Acme Trading", "100")
    right_one = inv("R-1", "Acme Trading", "100")
    right_two = inv("R-2", "Acme Trading", "100.50")
    pairs = match_invoices([left], [right_one, right_two])
    assert any(p.status == "ambiguous" for p in pairs)


def test_currency_difference_is_never_converted():
    status, diffs = compare_invoices(inv("A-1", "Acme", "100", currency="USD"),
                                     inv("A-1", "Acme", "100", currency="EUR"))
    fields = [d["field"] for d in diffs]
    assert status == "mismatch" and "currency" in fields and "total" in fields


def test_line_item_difference():
    from types import SimpleNamespace as NS
    left = inv("A-1", "Acme", "100", lines=[NS(amount=Decimal("100"), description="Widget")])
    right = inv("A-1", "Acme", "100", lines=[NS(amount=Decimal("90"), description="Gadget")])
    status, diffs = compare_invoices(left, right)
    assert status == "mismatch" and any(d["field"] == "line_items" for d in diffs)


def test_deterministic():
    left = [inv("A-1", "Acme", "100"), inv("B-2", "Globex", "200", day=16)]
    right = [inv("A-1", "Acme", "100"), inv("B-2", "Globex", "200", day=16)]
    first = [(p.status, p.method) for p in match_invoices(left, right)]
    second = [(p.status, p.method) for p in match_invoices(left, right)]
    assert first == second
