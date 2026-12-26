"""Reproducible synthetic dataset generator.

Generates digital PDF invoices with varied layouts/fonts/currencies/decimal
conventions plus a spreadsheet register, and writes exact ground-truth JSON.
Run: ``python -m eval.gen.generate --out eval/dataset/test --count 20 --seed 7``
"""
from __future__ import annotations

import argparse
import json
import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

SUPPLIERS = ["Acme Trading Ltd", "Globex Corporation", "Northwind GmbH", "Initech LLC", "Umbrella SA"]
CUSTOMERS = ["Contoso Ltd", "Fabrikam Inc", "Wonka Industries", "Stark GmbH", "Wayne Enterprises"]
CURRENCIES = ["USD", "EUR", "GBP", "CAD", "JPY"]
ITEMS = [("Widget", Decimal("100")), ("Consulting hour", Decimal("75.50")),
         ("Cloud hosting", Decimal("20.00")), ("Support plan", Decimal("250.00")),
         ("License", Decimal("499.99"))]
FONTS = ["Helvetica", "Times-Roman", "Courier"]


def _money(value: Decimal, currency: str, comma_decimal: bool) -> str:
    text = f"{value:,.2f}"
    if currency == "JPY":
        text = f"{value:,.0f}"
    if comma_decimal:
        text = text.replace(",", "\u00a7").replace(".", ",").replace("\u00a7", ".")
    return text


def _invoice(seed: int) -> dict:
    rng = random.Random(seed)
    currency = rng.choice(CURRENCIES)
    comma = currency != "USD" and rng.random() < 0.4
    number = f"INV-{2024}-{seed:04d}"
    invoice_date = date(2024, 1, 1) + timedelta(days=seed % 300)
    supplier = rng.choice(SUPPLIERS)
    customer = rng.choice(CUSTOMERS)
    lines = []
    for _ in range(rng.randint(1, 4)):
        description, price = rng.choice(ITEMS)
        quantity = Decimal(rng.randint(1, 5))
        amount = (price * quantity).quantize(Decimal("0.01"))
        lines.append({"description": description, "quantity": str(quantity),
                      "unit_price": str(price), "amount": str(amount)})
    subtotal = sum(Decimal(line["amount"]) for line in lines)
    tax = (subtotal * Decimal("0.10")).quantize(Decimal("0.01"))
    total = subtotal + tax
    fields = {
        "invoice_number": number,
        "invoice_date": invoice_date.isoformat(),
        "supplier_name": supplier,
        "customer_name": customer,
        "subtotal": str(subtotal),
        "tax": str(tax),
        "total": str(total),
        "currency": currency,
        "discount": None,
        "shipping": None,
    }
    return {"fields": fields, "line_items": lines, "currency": currency,
            "comma": comma, "font": rng.choice(FONTS)}


def _write_pdf(path: Path, inv: dict, layout: int) -> None:
    fields = inv["fields"]
    c = canvas.Canvas(str(path), pagesize=A4)
    font = inv["font"]
    size = 11 + (layout % 3)
    y = 800
    c.setFont("Helvetica-Bold", 20)
    c.drawString(72, y, "INVOICE" if layout % 2 == 0 else "TAX INVOICE")
    y -= 40
    c.setFont(font, size)
    rows = [
        f"Invoice No: {fields['invoice_number']}",
        f"Date: {fields['invoice_date']}",
        f"Supplier: {fields['supplier_name']}",
        f"Customer: {fields['customer_name']}",
    ]
    for row in rows:
        c.drawString(72, y, row)
        y -= 22
    y -= 12
    c.drawString(72, y, "Description")
    c.drawString(300, y, "Qty")
    c.drawString(380, y, "Unit Price")
    c.drawString(480, y, "Amount")
    y -= 18
    for line in inv["line_items"]:
        c.drawString(72, y, line["description"])
        c.drawString(300, y, line["quantity"])
        c.drawString(380, y, _money(Decimal(line["unit_price"]), fields["currency"], inv["comma"]))
        c.drawString(480, y, _money(Decimal(line["amount"]), fields["currency"], inv["comma"]))
        y -= 20
    y -= 16
    c.drawString(380, y, "Subtotal:")
    c.drawString(480, y, f"{_money(Decimal(fields['subtotal']), fields['currency'], inv['comma'])} {fields['currency']}")
    y -= 20
    c.drawString(380, y, "Tax:")
    c.drawString(480, y, _money(Decimal(fields["tax"]), fields["currency"], inv["comma"]))
    y -= 20
    c.setFont("Helvetica-Bold", size)
    c.drawString(380, y, "Total:")
    c.drawString(480, y, f"{_money(Decimal(fields['total']), fields['currency'], inv['comma'])} {fields['currency']}")
    c.save()


def _write_register(path: Path, invoices: list[dict]) -> None:
    import csv
    rows = []
    for inv in invoices:
        f = inv["fields"]
        rows.append([f["invoice_number"], f["invoice_date"], f["supplier_name"],
                     f["subtotal"], f["tax"], f["total"], f["currency"]])
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Invoice No", "Date", "Supplier", "Subtotal", "Tax", "Total", "Currency"])
        writer.writerows(rows)


def generate_dataset(out: Path, count: int = 10, seed: int = 1, degraded: bool = False) -> int:
    out.mkdir(parents=True, exist_ok=True)
    generated = 0
    for i in range(count):
        inv = _invoice(seed + i)
        file_id = f"doc_{i:04d}"
        pdf_path = out / f"{file_id}.pdf"
        _write_pdf(pdf_path, inv, layout=i)
        truth = {"document_type": "invoice", "invoices": [{
            "fields": inv["fields"], "line_items": inv["line_items"],
        }], "expected_invoices": 1}
        (out / f"{file_id}.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
        generated += 1

        if degraded and i % 4 == 0:
            scan_path = out / f"{file_id}_scan.pdf"
            _make_degraded(pdf_path, scan_path, seed + i)
            (out / f"{file_id}_scan.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
            generated += 1

    # One spreadsheet register with several invoices.
    register = [_invoice(seed + 1000 + i) for i in range(min(5, count))]
    _write_register(out / "register.csv", register)
    (out / "register.json").write_text(json.dumps({
        "document_type": "invoice",
        "invoices": [{"fields": inv["fields"], "line_items": inv["line_items"]} for inv in register],
        "expected_invoices": len(register),
    }, indent=2), encoding="utf-8")
    return generated


def _make_degraded(src: Path, dst: Path, seed: int) -> None:
    """Render, rotate/noise/blur, and rebuild a scanned-looking PDF."""
    import io
    import numpy as np
    import pymupdf as fitz
    from PIL import Image, ImageFilter

    doc = fitz.open(src)
    out = fitz.open()
    for page in doc:
        pix = page.get_pixmap(dpi=150)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        img = img.rotate(1.5, fillcolor="white")
        arr = np.array(img).astype(np.int16)
        rng = np.random.default_rng(seed)
        arr += rng.normal(0, 12, arr.shape).astype(np.int16)
        img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=70)
        new_page = out.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(new_page.rect, stream=buf.getvalue())
    out.save(dst)
    doc.close()
    out.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a synthetic evaluation dataset")
    parser.add_argument("--out", default="eval/dataset/test")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--degraded", action="store_true")
    args = parser.parse_args()
    n = generate_dataset(Path(args.out), args.count, args.seed, args.degraded)
    print(f"generated {n} documents in {args.out}")


if __name__ == "__main__":
    main()
