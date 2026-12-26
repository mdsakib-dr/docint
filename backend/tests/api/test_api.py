import uuid

from app.db.models import Document


def upload(client, *files):
    payload = [("files", (name, content, "application/octet-stream")) for name, content in files]
    return client.post("/api/v1/documents", files=payload)


def first_invoice(client, document_id):
    result = client.get(f"/api/v1/documents/{document_id}/result")
    assert result.status_code == 200, result.text
    return result.json()["invoices"][0]


def test_health_and_stats(client):
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/health/ready").status_code == 200
    stats = client.get("/api/v1/stats").json()
    assert "documents_by_status" in stats


def test_upload_processes_document_and_returns_findings(client, sample_pdf_bytes):
    response = upload(client, ("invoice.pdf", sample_pdf_bytes))
    assert response.status_code == 202
    item = response.json()["items"][0]
    assert item["outcome"] == "accepted"

    document_id = item["document_id"]
    status = client.get(f"/api/v1/documents/{document_id}/status").json()
    assert status["status"] in ("processed", "needs_review")
    assert status["page_count"] == 1

    invoice = first_invoice(client, document_id)
    assert invoice["invoice_number"] == "INV-TEST-0001"
    assert invoice["total"] == "1100"
    assert invoice["currency"] == "USD"
    assert isinstance(invoice["findings"], list)


def test_upload_mixed_batch_does_not_fail_on_corrupt_file(client, sample_pdf_bytes):
    response = upload(
        client,
        ("good.pdf", sample_pdf_bytes),
        ("bad.pdf", b"not a real pdf at all"),
        ("register.csv", b"Invoice No,Total\nA-1,100.00\n"),
    )
    assert response.status_code == 202
    outcomes = [item["outcome"] for item in response.json()["items"]]
    assert outcomes == ["accepted", "rejected", "accepted"]


def test_duplicate_upload_returns_existing_document(client, sample_pdf_bytes):
    first = upload(client, ("invoice.pdf", sample_pdf_bytes)).json()["items"][0]
    second = upload(client, ("invoice.pdf", sample_pdf_bytes)).json()["items"][0]
    assert second["outcome"] == "duplicate"
    assert second["duplicate_of"] == first["document_id"]


def test_result_not_finished_conflict(client, db):
    document = Document(filename="x.pdf", storage_path="/tmp/x", sha256="b" * 64,
                        size_bytes=1, kind="pdf", status="queued")
    db.add(document)
    db.commit()
    response = client.get(f"/api/v1/documents/{document.id}/result")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "NOT_FINISHED"


def test_patch_writes_correction_and_revalidates(client, sample_pdf_bytes):
    document_id = upload(client, ("invoice.pdf", sample_pdf_bytes)).json()["items"][0]["document_id"]
    invoice = first_invoice(client, document_id)
    version = invoice["version"]

    response = client.patch(f"/api/v1/invoices/{invoice['id']}",
                            json={"total": "1200.00"},
                            headers={"If-Match": str(version)})
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["version"] == version + 1
    assert updated["total"] == "1200"
    assert any(f["rule"] == "SUBTOTAL_TAX_NE_TOTAL" for f in updated["findings"])

    corrections = client.get(f"/api/v1/invoices/{invoice['id']}/corrections").json()
    assert corrections[0]["field"] == "total"
    assert corrections[0]["old_value"] == "1100.0000"

    cleared = client.patch(f"/api/v1/invoices/{invoice['id']}",
                           json={"total": "1100.00"},
                           headers={"If-Match": str(updated["version"])}).json()
    assert not [f for f in cleared["findings"] if f["severity"] == "error"]


def test_patch_stale_version_conflict(client, sample_pdf_bytes):
    document_id = upload(client, ("invoice.pdf", sample_pdf_bytes)).json()["items"][0]["document_id"]
    invoice = first_invoice(client, document_id)
    response = client.patch(f"/api/v1/invoices/{invoice['id']}", json={"total": "1200.00"},
                            headers={"If-Match": "999"})
    assert response.status_code == 412
    assert response.json()["error"]["code"] == "VERSION_CONFLICT"
    assert response.json()["error"]["details"]["current"]["id"] == invoice["id"]


def test_patch_invalid_amount_is_rejected_without_writing(client, sample_pdf_bytes):
    document_id = upload(client, ("invoice.pdf", sample_pdf_bytes)).json()["items"][0]["document_id"]
    invoice = first_invoice(client, document_id)
    response = client.patch(f"/api/v1/invoices/{invoice['id']}", json={"total": "abc"},
                            headers={"If-Match": str(invoice["version"])})
    assert response.status_code == 422
    assert "total" in response.json()["error"]["details"]["fields"]


def test_approve_blocked_by_errors(client, sample_pdf_bytes):
    document_id = upload(client, ("invoice.pdf", sample_pdf_bytes)).json()["items"][0]["document_id"]
    invoice = first_invoice(client, document_id)
    changed = client.patch(f"/api/v1/invoices/{invoice['id']}", json={"total": "1200.00"},
                           headers={"If-Match": str(invoice["version"])}).json()
    response = client.post(f"/api/v1/invoices/{invoice['id']}/approve")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "UNRESOLVED_ERRORS"
    assert changed["version"] == invoice["version"] + 1


def test_acknowledge_warning(client, sample_pdf_bytes):
    document_id = upload(client, ("invoice.pdf", sample_pdf_bytes)).json()["items"][0]["document_id"]
    invoice = first_invoice(client, document_id)
    warning = next((f for f in invoice["findings"] if f["severity"] == "warning"), None)
    assert warning is not None
    response = client.post(f"/api/v1/invoices/{invoice['id']}/findings/{warning['id']}/acknowledge",
                           json={"note": "checked manually"})
    assert response.status_code == 200
    assert response.json()["acknowledged_at"] is not None


def test_reprocess_rules(client, sample_pdf_bytes):
    document_id = upload(client, ("invoice.pdf", sample_pdf_bytes)).json()["items"][0]["document_id"]
    assert client.post(f"/api/v1/documents/{document_id}/reprocess", json={}).status_code == 409
    forced = client.post(f"/api/v1/documents/{document_id}/reprocess", json={"force": True})
    assert forced.status_code == 202
    assert client.get(f"/api/v1/documents/{document_id}/status").json()["status"] in (
        "processed", "needs_review", "reviewed")


def test_page_image_png(client, sample_pdf_bytes):
    document_id = upload(client, ("invoice.pdf", sample_pdf_bytes)).json()["items"][0]["document_id"]
    response = client.get(f"/api/v1/documents/{document_id}/pages/1/image?width=400")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"


def test_search_filters_and_special_characters(client, matching_csv_bytes):
    upload(client, ("register.csv", matching_csv_bytes))
    hits = client.get("/api/v1/search", params={"q": "Acme", "mode": "keyword"}).json()
    assert hits["total"] == 2
    filtered = client.get("/api/v1/search", params={"invoice_number": "INV-TEST-0001"}).json()
    assert filtered["total"] == 1
    injection = client.get("/api/v1/search", params={"q": "'; DROP TABLE invoices; --"})
    assert injection.status_code == 200


def test_unknown_and_malformed_ids(client):
    assert client.get("/api/v1/documents/not-a-uuid").status_code == 404
    assert client.get(f"/api/v1/documents/{uuid.uuid4()}").status_code == 404
    assert client.get(f"/api/v1/invoices/{uuid.uuid4()}").status_code == 404


def test_delete_requires_confirmation_and_cascades(client, sample_pdf_bytes):
    document_id = upload(client, ("invoice.pdf", sample_pdf_bytes)).json()["items"][0]["document_id"]
    assert client.delete(f"/api/v1/documents/{document_id}").status_code == 400
    assert client.delete(f"/api/v1/documents/{document_id}?confirm=true").status_code == 204
    assert client.get(f"/api/v1/documents/{document_id}").status_code == 404


def test_reconciliation_pdf_vs_csv(client, sample_pdf_bytes, matching_csv_bytes):
    pdf_id = upload(client, ("invoice.pdf", sample_pdf_bytes)).json()["items"][0]["document_id"]
    csv_id = upload(client, ("register.csv", matching_csv_bytes)).json()["items"][0]["document_id"]

    created = client.post("/api/v1/reconciliations", json={
        "kind": "pdf_excel",
        "left": {"document_ids": [pdf_id]},
        "right": {"document_ids": [csv_id]},
    })
    assert created.status_code == 202
    run_id = created.json()["id"]

    detail = client.get(f"/api/v1/reconciliations/{run_id}").json()
    assert detail["status"] == "done"
    counts = detail["summary"]["counts"]
    assert counts.get("matched", 0) >= 1
    assert counts.get("missing_in_left", 0) >= 1
    assert detail["items"]


def test_result_reports_pages_segmentation_skipped(client):
    import io

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.drawString(72, 800, "Cover Letter")
    pdf.drawString(72, 776, "Please find the attached invoice for March.")
    pdf.showPage()
    for y, line in enumerate([
        "INVOICE",
        "Invoice No: INV-SKIP-0001",
        "Date: 2024-03-15",
        "Supplier: Acme Trading Ltd",
        "Total: 1100.00 USD",
    ]):
        pdf.drawString(72, 800 - y * 22, line)
    pdf.showPage()
    pdf.save()

    item = upload(client, ("with-cover.pdf", buffer.getvalue())).json()["items"][0]
    result = client.get(f"/api/v1/documents/{item['document_id']}/result").json()

    assert result["skipped_pages"] == [1]
    assert len(result["invoices"]) == 1
    assert result["failed_pages"] == []
