from app.ingestion import ingest_file


def test_xlsx_all_sheets_parsed_with_header_and_preface(xlsx_file, settings):
    res = ingest_file(xlsx_file, settings=settings)
    assert (res.kind, res.subtype, res.page_count) == ("spreadsheet", "xlsx", 4)
    assert [p.label for p in res.pages] == ["Invoices", "Lines", "Empty", "Hidden"]

    inv = res.pages[0]
    assert inv.method == "table"
    assert inv.table["preface"] == [["Invoice Register - March 2024"]]
    assert inv.table["header"] == ["Invoice No", "Date", "Supplier", "Subtotal", "Tax", "Total"]
    assert inv.table["n_rows"] == 2
    first = inv.table["rows"][0]
    assert first[0] == "00123"                       # leading zeros preserved
    assert first[1].startswith("2024-03-15")         # dates become ISO strings
    assert first[3:] == [1000, 100, 1100]            # numbers stay numbers
    assert "Acme Trading Ltd" in inv.text and "[Sheet: Invoices]" in inv.text


def test_xlsx_empty_and_hidden_sheets_are_flagged_not_dropped(xlsx_file, settings):
    res = ingest_file(xlsx_file, settings=settings)
    assert "EMPTY_SHEET" in res.pages[2].warnings
    assert "HIDDEN_SHEET" in res.pages[3].warnings
    assert res.pages[3].table["header"] == ["a", "b"]
    assert res.pages[3].table["rows"] == [[1, 2]]     # hidden data is still extracted


def test_legacy_xls_is_parsed(xls_file, settings):
    res = ingest_file(xls_file, settings=settings)
    assert res.subtype == "xls" and res.page_count == 2
    reg = res.pages[0]
    assert reg.table["header"] == ["Invoice No", "Supplier", "Total"]
    assert reg.table["rows"][1][2] == 275.55


def test_csv_semicolon_and_cp1252_encoding(csv_semicolon_cp1252, settings):
    res = ingest_file(csv_semicolon_cp1252, settings=settings)
    page = res.pages[0]
    assert page.table["header"] == ["Rechnung", "Lieferant", "Betrag"]
    assert page.table["rows"][0] == ["R-1", "Müller GmbH", "19,99"]
    assert any(w.startswith("ENCODING_") for w in page.warnings)


def test_csv_utf16_with_bom(csv_utf16, settings):
    page = ingest_file(csv_utf16, settings=settings).pages[0]
    assert page.table["header"] == ["Invoice", "Supplier", "Total"]
    assert page.table["rows"][0][0] == "00123"       # CSV values stay strings


def test_csv_ragged_rows_are_reported_not_fatal(csv_ragged, settings):
    page = ingest_file(csv_ragged, settings=settings).pages[0]
    assert any(w.startswith("RAGGED_ROWS") for w in page.warnings)
    assert page.table["n_rows"] == 3
    assert all(len(r) == len(page.table["rows"][0]) for r in page.table["rows"])
