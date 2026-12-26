"""Deterministic spreadsheet -> invoice mapping.

Spreadsheet values are already structured, so the LLM is never asked to read
thousands of rows. A synonym dictionary maps known headers; only unknown headers
may trigger a cheap ``header_map`` call (headers + 3 sample rows). Values are
always read directly from cells.
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from app.extraction.llm import LLMService
from app.extraction.models import FIELD_NAMES, ExtractedField, InvoiceDraft, LineItemDraft
from app.extraction.normalize import (
    norm_number,
    parse_amount,
    parse_date,
    to_iso,
)
from app.validation import currency as currency_mod

# Header synonyms -> canonical field. Matching is on a normalized header string.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "invoice_number": ("invoice no", "invoice number", "invoice #", "inv no", "inv #",
                       "bill no", "bill number", "receipt no", "document no", "reference"),
    "invoice_date": ("invoice date", "date", "issue date", "bill date", "document date"),
    "supplier_name": ("supplier", "vendor", "seller", "from", "supplier name", "vendor name"),
    "customer_name": ("customer", "client", "buyer", "bill to", "customer name"),
    "subtotal": ("subtotal", "sub total", "net", "net amount", "amount before tax", "excl tax"),
    "tax": ("tax", "vat", "gst", "sales tax", "tax amount"),
    "total": ("total", "grand total", "gross", "gross total", "amount due", "balance", "total amount"),
    "currency": ("currency", "ccy", "currency code"),
    "discount": ("discount", "disc"),
    "shipping": ("shipping", "freight", "delivery", "postage"),
    "line_description": ("description", "item", "product", "details", "line description"),
    "line_quantity": ("qty", "quantity", "units", "count"),
    "line_unit_price": ("unit price", "price", "rate", "unit cost"),
    "line_amount": ("amount", "line total", "line amount", "extended"),
}
_AMOUNT_FIELDS = {"subtotal", "tax", "total", "discount", "shipping"}
_LINE_FIELDS = {"line_description", "line_quantity", "line_unit_price", "line_amount"}


def _norm_header(value: Any) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", str(value or "").lower()).strip()


def _map_headers_deterministic(headers: list[Any]) -> tuple[dict[str, str], list[str]]:
    """Return (canonical_header -> field, unmapped headers)."""
    mapping: dict[str, str] = {}
    used: set[str] = set()
    unmapped: list[str] = []
    for header in headers:
        norm = _norm_header(header)
        target = None
        for field, synonyms in SYNONYMS.items():
            if field in used:
                continue
            if any(norm == s or norm.startswith(s + " ") for s in synonyms):
                target = field
                used.add(field)
                break
        if target:
            mapping[str(header)] = target
        else:
            unmapped.append(str(header))
    return mapping, unmapped


def map_headers(headers: list[Any], samples: list[list[Any]] | None = None,
                llm: LLMService | None = None) -> tuple[dict[str, str], list[str]]:
    """Map headers, calling the LLM only for headers the dictionary missed."""
    mapping, unmapped = _map_headers_deterministic(headers)
    if unmapped and llm is not None:
        try:
            result = llm.map_headers([str(h) for h in headers], samples or [])
            for header, target in (result.get("mapping") or {}).items():
                if target in FIELD_NAMES | _LINE_FIELDS and target not in mapping.values():
                    mapping[header] = target
            unmapped = [h for h in unmapped if h not in mapping]
        except Exception:
            # Mapping is best effort; unmapped columns simply produce no field.
            pass
    return mapping, unmapped


def _amount_cell(raw: Any) -> tuple[str | None, list[str]]:
    if raw in (None, ""):
        return None, []
    if isinstance(raw, (int, Decimal)):
        return format(Decimal(str(raw)), "f"), []
    if isinstance(raw, float):
        return format(Decimal(str(raw)), "f"), []
    amount, warnings = parse_amount(str(raw))
    return (format(amount, "f") if amount is not None else None), warnings


def _date_cell(raw: Any) -> tuple[str | None, list[str]]:
    if raw in (None, ""):
        return None, []
    text = str(raw)
    # Excel ISO datetimes ("2024-03-15T00:00:00") come through parse_date.
    parsed, warnings = parse_date(text)
    return to_iso(parsed), warnings


def _currency_cell(raw: Any, row_text: str) -> str | None:
    if raw in (None, ""):
        return None
    text = str(raw).strip()
    if currency_mod.is_iso(text):
        return text.upper()
    for symbol in currency_mod.SYMBOL_TO_CODE:
        if symbol in text:
            return currency_mod.resolve_symbol(symbol, row_text)
    return None


def _field_from_cell(name: str, raw: Any, header: str, page_no: int,
                     row_text: str) -> ExtractedField:
    if raw in (None, "") or (isinstance(raw, str) and not raw.strip()):
        return ExtractedField.empty(source="sheet_mapping", reason="not_found")
    evidence = f"{header}: {raw}"[:300]
    warnings: list[str] = []
    confidence = 1.0
    value: str | None
    if name in _AMOUNT_FIELDS:
        value, warnings = _amount_cell(raw)
    elif name == "invoice_date":
        value, warnings = _date_cell(raw)
    elif name == "currency":
        value = _currency_cell(raw, row_text)
    else:
        value = str(raw).strip()[:300]
    if value is None:
        return ExtractedField(None, 0.0, page_no, evidence, None, "sheet_mapping",
                              "unparseable", warnings=warnings)
    if warnings:
        confidence = 0.7
    return ExtractedField(value, confidence, page_no, evidence, None, "sheet_mapping",
                          warnings=warnings)


def _row_to_invoice(header: list[Any], row: list[Any], mapping: dict[str, str],
                    page_no: int, sheet: str, row_no: int) -> InvoiceDraft:
    row_text = " ".join(str(v) for v in row if v not in (None, ""))
    draft = InvoiceDraft(source_kind="spreadsheet_row",
                         source_ref={"sheet": sheet, "row": row_no},
                         page_start=page_no, page_end=page_no)
    for col, header_name in enumerate(header):
        target = mapping.get(str(header_name))
        if target not in FIELD_NAMES:
            continue
        raw = row[col] if col < len(row) else None
        draft.fields[target] = _field_from_cell(target, raw, str(header_name), page_no, row_text)
    return draft


def _rows_for(page) -> tuple[list[Any], list[list[Any]]]:
    table = getattr(page, "table", None) or (getattr(page, "table_json", None) or {})
    return list(table.get("header") or []), list(table.get("rows") or [])


def _sheet_role(mapping: dict[str, str]) -> str:
    targets = set(mapping.values())
    if "invoice_number" in targets and "total" in targets:
        return "invoice_header"
    if "line_description" in targets and (targets & {"line_amount", "line_unit_price"}):
        return "line_items"
    return "unknown"


def map_workbook(pages: list, llm: LLMService | None = None) -> list[InvoiceDraft]:
    """Convert every spreadsheet sheet into one or more invoice drafts."""
    prepared: list[dict[str, Any]] = []
    for page in pages:
        header, rows = _rows_for(page)
        if not header and not rows:
            continue
        mapping, unmapped = map_headers(header, rows[:3], llm=llm)
        prepared.append({
            "page": page,
            "header": header,
            "rows": rows,
            "mapping": mapping,
            "unmapped": unmapped,
            "role": _sheet_role(mapping),
        })

    invoices: list[InvoiceDraft] = []
    by_number: dict[str, InvoiceDraft] = {}

    # Pass 1: header sheets produce invoices; index them by normalized number.
    for sheet in prepared:
        if sheet["role"] != "invoice_header":
            continue
        page = sheet["page"]
        label = getattr(page, "label", None) or f"sheet {getattr(page, 'page_no', 1)}"
        for idx, row in enumerate(sheet["rows"], start=2):
            draft = _row_to_invoice(sheet["header"], row, sheet["mapping"], page.page_no, label, idx)
            number = draft.fields["invoice_number"].value
            key = norm_number(number)
            if key and key in by_number:
                # Duplicate register row: keep both, they will be flagged by validation.
                pass
            invoices.append(draft)
            if key:
                by_number.setdefault(key, draft)

    # Pass 2: line sheets attach to an existing invoice by number, else create one.
    for sheet in prepared:
        if sheet["role"] != "line_items":
            continue
        page = sheet["page"]
        label = getattr(page, "label", None) or f"sheet {page.page_no}"
        inv_cols = [c for c, h in enumerate(sheet["header"])
                    if sheet["mapping"].get(str(h)) == "invoice_number"]
        grouped: dict[str, list[tuple[list[Any], int, str | None]]] = {}
        for idx, row in enumerate(sheet["rows"], start=2):
            number_raw = next((row[c] for c in inv_cols if c < len(row) and row[c] not in (None, "")), None)
            key = norm_number(str(number_raw)) if number_raw else ""
            grouped.setdefault(key, []).append((row, idx, str(number_raw) if number_raw else None))

        for key, rows in grouped.items():
            draft = by_number.get(key)
            if draft is None:
                draft = InvoiceDraft(source_kind="spreadsheet_row",
                                     source_ref={"sheet": label, "row": rows[0][1]},
                                     page_start=page.page_no, page_end=page.page_no)
                if rows[0][2]:
                    draft.fields["invoice_number"] = ExtractedField(
                        rows[0][2], 1.0, page.page_no, f"Invoice No: {rows[0][2]}",
                        None, "sheet_mapping",
                    )
                invoices.append(draft)
                if key:
                    by_number[key] = draft
            for row, idx, _ in rows:
                draft.line_items.append(_line_from_row(sheet["header"], row, sheet["mapping"],
                                                       page.page_no, idx))

    return invoices


def _line_from_row(header: list[Any], row: list[Any], mapping: dict[str, str],
                   page_no: int, row_no: int) -> LineItemDraft:
    item = LineItemDraft(page=page_no)
    evidence_parts: list[str] = []
    for col, header_name in enumerate(header):
        target = mapping.get(str(header_name))
        raw = row[col] if col < len(row) else None
        if raw in (None, ""):
            continue
        evidence_parts.append(f"{header_name}: {raw}")
        if target == "line_description":
            item.description = str(raw)[:500]
        elif target == "line_quantity":
            item.quantity = _amount_cell(raw)[0]
        elif target == "line_unit_price":
            item.unit_price = _amount_cell(raw)[0]
        elif target == "line_amount":
            item.amount = _amount_cell(raw)[0]
    item.evidence = " | ".join(evidence_parts)[:300] or None
    return item
