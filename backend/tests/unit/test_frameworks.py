import sys
import types

import pytest

from app.config import Settings
from app.search import frameworks
from app.search.params import SearchParams


HITS = [{
    "invoice_id": "inv-1", "document_id": "doc-1", "filename": "invoice.pdf",
    "page_no": 1, "invoice_number": "INV-1", "supplier_name": "Acme",
    "invoice_date": "2024-03-15", "total": "1100", "currency": "USD",
    "review_status": "ok", "score": 0.8, "matched_by": ["fulltext"],
    "snippet": "Total: 1100 USD",
}]


def test_search_hits_calls_hybrid_search(monkeypatch):
    captured = {}

    def fake_run_search(session, settings, params, mode, limit, offset):
        captured.update(params=params, mode=mode, limit=limit, offset=offset)
        return {"items": HITS, "total": 1, "mode": mode}

    monkeypatch.setattr("app.search.frameworks.run_search", fake_run_search)
    hits = frameworks.search_hits(None, Settings(), "Acme", mode="semantic", limit=5)
    assert hits == HITS
    assert isinstance(captured["params"], SearchParams)
    assert captured["params"].q == "Acme"
    assert captured["mode"] == "semantic" and captured["limit"] == 5


def test_hit_text_and_metadata():
    assert "INV-1" in frameworks.hit_text(HITS[0])
    assert "snippet" not in frameworks.hit_metadata(HITS[0])
    assert frameworks.hit_node_id(HITS[0]) == "inv-1"


def test_llamaindex_adapter_with_stub_modules(monkeypatch):
    class BaseRetriever:
        pass

    class QueryBundle:
        def __init__(self, query_str):
            self.query_str = query_str

    class TextNode:
        def __init__(self, text, metadata=None, id_=None):
            self.text, self.metadata, self.id_ = text, metadata, id_

    class NodeWithScore:
        def __init__(self, node, score):
            self.node, self.score = node, score

    module = types.ModuleType("llama_index.core")
    retrievers = types.ModuleType("llama_index.core.retrievers")
    retrievers.BaseRetriever = BaseRetriever
    schema = types.ModuleType("llama_index.core.schema")
    schema.QueryBundle = QueryBundle
    schema.TextNode = TextNode
    schema.NodeWithScore = NodeWithScore
    monkeypatch.setitem(sys.modules, "llama_index", types.ModuleType("llama_index"))
    monkeypatch.setitem(sys.modules, "llama_index.core", module)
    monkeypatch.setitem(sys.modules, "llama_index.core.retrievers", retrievers)
    monkeypatch.setitem(sys.modules, "llama_index.core.schema", schema)
    monkeypatch.setattr(frameworks, "search_hits", lambda *a, **k: HITS)

    retriever = frameworks.build_llamaindex_retriever(None, Settings())
    nodes = retriever._retrieve(QueryBundle("Acme"))
    assert len(nodes) == 1
    assert nodes[0].score == 0.8
    assert nodes[0].node.metadata["invoice_number"] == "INV-1"
    assert "INV-1" in nodes[0].node.text


def test_langchain_adapter_with_stub_modules(monkeypatch):
    class BaseRetriever:
        pass

    class Document:
        def __init__(self, page_content, metadata=None, id=None):
            self.page_content, self.metadata, self.id = page_content, metadata, id

    class CallbackManagerForRetrieverRun:
        pass

    core = types.ModuleType("langchain_core")
    retrievers = types.ModuleType("langchain_core.retrievers")
    retrievers.BaseRetriever = BaseRetriever
    docs = types.ModuleType("langchain_core.documents")
    docs.Document = Document
    callbacks = types.ModuleType("langchain_core.callbacks")
    callbacks.CallbackManagerForRetrieverRun = CallbackManagerForRetrieverRun
    monkeypatch.setitem(sys.modules, "langchain_core", core)
    monkeypatch.setitem(sys.modules, "langchain_core.retrievers", retrievers)
    monkeypatch.setitem(sys.modules, "langchain_core.documents", docs)
    monkeypatch.setitem(sys.modules, "langchain_core.callbacks", callbacks)
    monkeypatch.setattr(frameworks, "search_hits", lambda *a, **k: HITS)

    retriever = frameworks.build_langchain_retriever(None, Settings())
    documents = retriever._get_relevant_documents("Acme", run_manager=None)
    assert len(documents) == 1
    assert documents[0].id == "inv-1"
    assert documents[0].metadata["currency"] == "USD"
    assert "Acme" in documents[0].page_content


def test_adapters_raise_helpful_error_without_dependency(monkeypatch):
    monkeypatch.setitem(sys.modules, "llama_index", None)
    monkeypatch.setitem(sys.modules, "llama_index.core", None)
    with pytest.raises(ImportError, match="requirements-rag"):
        frameworks.build_llamaindex_retriever(None, Settings())
    monkeypatch.setitem(sys.modules, "langchain_core", None)
    with pytest.raises(ImportError, match="requirements-rag"):
        frameworks.build_langchain_retriever(None, Settings())
