from app.validation.review import document_status, route
from app.validation.rules import Finding


def test_error_forces_review():
    assert route([Finding("X", None, "error", "x")], 0.9, 0.75) == "needs_review"


def test_warning_forces_review_unless_acknowledged():
    finding = Finding("X", "total", "warning", "x")
    assert route([finding], 0.9, 0.75) == "needs_review"
    assert route([finding], 0.9, 0.75, acknowledged={("X", "total")}) == "ok"


def test_low_confidence_forces_review():
    assert route([], 0.5, 0.75) == "needs_review"
    assert route([], 0.9, 0.75) == "ok"


def test_document_status_aggregation():
    assert document_status(["ok"]) == "processed"
    assert document_status(["ok", "needs_review"]) == "needs_review"
    assert document_status(["corrected", "approved"]) == "reviewed"
    assert document_status([]) == "processed"
