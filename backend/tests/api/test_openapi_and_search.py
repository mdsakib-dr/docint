"""Contract shape and semantic-search smoke tests."""
from app.main import app

HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def test_openapi_has_all_23_operations():
    schema = app.openapi()
    operations = sum(1 for path in schema["paths"].values()
                     for method in path if method in HTTP_METHODS)
    assert operations == 23
    assert "/api/v1/agent/query" in schema["paths"]
    assert "/api/v1/documents" in schema["paths"]
    assert "/api/v1/search" in schema["paths"]
    assert "/api/v1/reconciliations" in schema["paths"]


def upload(client, *files):
    payload = [("files", (name, content, "application/octet-stream")) for name, content in files]
    return client.post("/api/v1/documents", files=payload)


def test_semantic_and_hybrid_search_find_uploaded_invoice(client, sample_pdf_bytes):
    upload(client, ("invoice.pdf", sample_pdf_bytes))
    semantic = client.get("/api/v1/search", params={"q": "Acme", "mode": "semantic"}).json()
    assert semantic["total"] >= 1
    hybrid = client.get("/api/v1/search", params={"q": "Acme", "mode": "hybrid"}).json()
    assert hybrid["total"] >= 1
    assert any("semantic" in hit["matched_by"] for hit in hybrid["items"])
