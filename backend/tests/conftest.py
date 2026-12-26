"""Synthetic fixtures: every file type, plus degraded and corrupted variants.

All documents contain known text, so tests can assert on real extracted content.
"""
from __future__ import annotations

import shutil
from datetime import datetime

import numpy as np
import pymupdf as fitz
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.config import Settings

HAS_TESSERACT = shutil.which("tesseract") is not None
needs_tesseract = pytest.mark.skipif(not HAS_TESSERACT, reason="tesseract binary not installed")

INVOICE_LINES = [
    "INVOICE",
    "Invoice No: INV-2024-0042",
    "Date: 2024-03-15",
    "Supplier: Acme Trading Ltd",
    "Customer: Globex Corporation",
    "Subtotal: 1000.00",
    "Tax: 100.00",
    "Total: 1100.00 USD",
]


def render_text_image(lines, size=(1700, 2200), font_size=46) -> Image.Image:
    img = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=font_size)
    y = 120
    for ln in lines:
        d.text((120, y), ln, fill="black", font=font)
        y += font_size + 36
    return img


def degrade(img: Image.Image, angle=2.5, noise=18, blur=1.2, seed=0) -> Image.Image:
    img = img.rotate(angle, fillcolor="white", resample=Image.BICUBIC)
    arr = np.array(img).astype(np.int16)
    arr += np.random.default_rng(seed).normal(0, noise, arr.shape).astype(np.int16)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(blur))


def _png_bytes(img: Image.Image) -> bytes:
    import io
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(ocr_dpi=200)      # 200 dpi keeps the test-suite fast


@pytest.fixture(scope="session")
def docs(tmp_path_factory):
    return tmp_path_factory.mktemp("docs")


# ------------------------------------------------------------------ PDFs
@pytest.fixture(scope="session")
def digital_pdf(docs):
    path = docs / "digital.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    for n in range(1, 4):
        y = 800
        for ln in INVOICE_LINES:
            c.drawString(72, y, ln.replace("0042", f"{n:04d}"))
            y -= 24
        c.showPage()
    c.save()
    return path


@pytest.fixture(scope="session")
def scanned_pdf(docs):
    path = docs / "scanned.pdf"
    doc = fitz.open()
    for _ in range(2):
        page = doc.new_page(width=612, height=792)
        page.insert_image(page.rect, stream=_png_bytes(render_text_image(INVOICE_LINES)))
    doc.save(path)
    return path


@pytest.fixture(scope="session")
def mixed_pdf(docs):
    """Page 1 has a text layer, page 2 is an image-only scan."""
    path = docs / "mixed.pdf"
    doc = fitz.open()
    p1 = doc.new_page(width=612, height=792)
    y = 72
    for ln in INVOICE_LINES:
        p1.insert_text((72, y), ln, fontsize=12)
        y += 20
    p2 = doc.new_page(width=612, height=792)
    p2.insert_image(p2.rect, stream=_png_bytes(render_text_image(INVOICE_LINES)))
    doc.save(path)
    return path


@pytest.fixture(scope="session")
def encrypted_pdf(docs, digital_pdf):
    path = docs / "encrypted.pdf"
    doc = fitz.open(digital_pdf)
    doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    return path


# ------------------------------------------------------------------ images
@pytest.fixture(scope="session")
def png_image(docs):
    path = docs / "invoice.png"
    render_text_image(INVOICE_LINES).save(path)
    return path


@pytest.fixture(scope="session")
def jpg_image(docs):
    path = docs / "invoice.jpg"
    render_text_image(INVOICE_LINES).save(path, quality=85)
    return path


@pytest.fixture(scope="session")
def tiff_multipage(docs):
    path = docs / "invoice.tiff"
    a = render_text_image(INVOICE_LINES)
    b = render_text_image([ln.replace("0042", "0043") for ln in INVOICE_LINES])
    a.save(path, save_all=True, append_images=[b])
    return path


@pytest.fixture(scope="session")
def poor_quality_image(docs):
    path = docs / "poor.png"
    degrade(render_text_image(INVOICE_LINES)).save(path)
    return path


# ------------------------------------------------------------------ spreadsheets
@pytest.fixture(scope="session")
def xlsx_file(docs):
    from openpyxl import Workbook

    path = docs / "invoices.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Invoices"
    ws.append(["Invoice Register - March 2024"])
    ws.append(["Invoice No", "Date", "Supplier", "Subtotal", "Tax", "Total"])
    ws.append(["00123", datetime(2024, 3, 15), "Acme Trading Ltd", 1000, 100, 1100])
    ws.append(["00124", datetime(2024, 3, 16), "Globex Corporation", 250.5, 25.05, 275.55])
    lines = wb.create_sheet("Lines")
    lines.append(["Invoice No", "Description", "Qty", "Unit Price"])
    lines.append(["00123", "Widget", 10, 100])
    wb.create_sheet("Empty")
    hidden = wb.create_sheet("Hidden")
    hidden.append(["a", "b"])
    hidden.append([1, 2])
    hidden.sheet_state = "hidden"
    wb.save(path)
    return path


@pytest.fixture(scope="session")
def xls_file(docs):
    import xlwt

    path = docs / "legacy.xls"
    wb = xlwt.Workbook()
    sh = wb.add_sheet("Register")
    for c, h in enumerate(["Invoice No", "Supplier", "Total"]):
        sh.write(0, c, h)
    sh.write(1, 0, "A-1"); sh.write(1, 1, "Acme Trading Ltd"); sh.write(1, 2, 1100)
    sh.write(2, 0, "A-2"); sh.write(2, 1, "Globex Corporation"); sh.write(2, 2, 275.55)
    wb.add_sheet("Second").write(0, 0, "x")
    wb.save(str(path))
    return path


@pytest.fixture(scope="session")
def csv_semicolon_cp1252(docs):
    path = docs / "german.csv"
    path.write_bytes("Rechnung;Lieferant;Betrag\nR-1;Müller GmbH;19,99\nR-2;Schäfer AG;5,00\n".encode("cp1252"))
    return path


@pytest.fixture(scope="session")
def csv_utf16(docs):
    path = docs / "utf16.csv"
    path.write_bytes("Invoice,Supplier,Total\n00123,Acme,1100\n".encode("utf-16"))
    return path


@pytest.fixture(scope="session")
def csv_ragged(docs):
    path = docs / "ragged.csv"
    path.write_text("a,b,c\n1,2,3\n4,5\n6,7,8,9\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Database / API fixtures (tests skip cleanly when Postgres is unavailable)
# ---------------------------------------------------------------------------
def _db_available() -> bool:
    """Only run DB tests against an explicitly identified test database.

    This prevents `pytest` from truncating a developer's real database when the
    default DATABASE_URL happens to be reachable. Enable with DOCINT_TEST_DB=1
    or by using a database name containing "test".
    """
    import os
    from app.config import get_settings
    url = get_settings().database_url.lower()
    if os.getenv("DOCINT_TEST_DB") != "1" and "test" not in url:
        return False
    try:
        from sqlalchemy import text
        from app.db.session import engine
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


@pytest.fixture(scope="session")
def database():
    if not _db_available():
        pytest.skip("PostgreSQL test database is not available")
    from app.db.session import engine
    return engine


@pytest.fixture
def db(database):
    from sqlalchemy import text
    from app.db.session import SessionLocal
    with SessionLocal() as session:
        session.execute(text("TRUNCATE documents, reconciliation_runs RESTART IDENTITY CASCADE"))
        session.commit()
        yield session


@pytest.fixture
def client(db):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_session, SessionLocal

    def override():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_session] = override
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def sample_pdf_bytes():
    import io
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    lines = [
        "INVOICE",
        "Invoice No: INV-TEST-0001",
        "Date: 2024-03-15",
        "Supplier: Acme Trading Ltd",
        "Customer: Globex Corporation",
        "Subtotal: 1000.00",
        "Tax: 100.00",
        "Total: 1100.00 USD",
    ]
    y = 800
    for line in lines:
        c.drawString(72, y, line)
        y -= 22
    c.save()
    return buffer.getvalue()


@pytest.fixture
def matching_csv_bytes():
    return (
        "Invoice No,Date,Supplier,Customer,Subtotal,Tax,Total,Currency\n"
        "INV-TEST-0001,2024-03-15,Acme Trading Ltd,Globex Corporation,1000.00,100.00,1100.00,USD\n"
        "INV-TEST-0002,2024-03-16,Acme Trading Ltd,Globex Corporation,2000.00,200.00,2200.00,USD\n"
    ).encode("utf-8")
