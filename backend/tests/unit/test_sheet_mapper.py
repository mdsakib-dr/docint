from app.extraction.sheet_mapper import map_headers, map_workbook
from app.ingestion.types import PageResult

HEADER_TABLE = {
    "header": ["Invoice No", "Date", "Supplier", "Subtotal", "Tax", "Total", "Currency"],
    "rows": [
        ["00123", "2024-03-15", "Acme Trading Ltd", 1000, 100, 1100, "USD"],
        ["00124", "2024-03-16", "Globex Corporation", 250.5, 25.05, 275.55, "EUR"],
    ],
    "preface": [],
    "n_rows": 2,
}
LINE_TABLE = {
    "header": ["Invoice No", "Description", "Qty", "Unit Price", "Amount"],
    "rows": [["00123", "Widget", 10, 100, 1000]],
    "preface": [],
    "n_rows": 1,
}


def test_header_mapping_uses_synonyms():
    mapping, unmapped = map_headers(["Invoice No", "Vendor", "Net", "VAT", "Gross", "Notes"])
    assert mapping["Invoice No"] == "invoice_number"
    assert mapping["Vendor"] == "supplier_name"
    assert mapping["Net"] == "subtotal"
    assert mapping["VAT"] == "tax"
    assert unmapped == ["Notes"]


def test_workbook_rows_and_line_join():
    pages = [
        PageResult(1, "", "table", label="Invoices", table=HEADER_TABLE),
        PageResult(2, "", "table", label="Lines", table=LINE_TABLE),
    ]
    drafts = map_workbook(pages)
    assert len(drafts) == 2
    first = drafts[0]
    assert first.text("invoice_number") == "00123"
    assert first.text("currency") == "USD"
    assert str(first.decimal("total")) == "1100"
    assert len(first.line_items) == 1
    assert first.line_items[0].description == "Widget"
    assert first.source_ref["sheet"] == "Invoices"
