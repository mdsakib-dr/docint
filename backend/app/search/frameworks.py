"""Optional LlamaIndex / LangChain retriever adapters over docint's hybrid search.

Both frameworks are optional: docint itself runs without them. Install
``requirements-rag.txt`` to use these adapters.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.search.params import SearchParams
from app.search.service import run_search


def search_hits(session: Session, settings: Settings, query: str, mode: str = "hybrid",
                limit: int = 10) -> list[dict[str, Any]]:
    """Run docint search and return raw hit dicts."""
    result = run_search(session, settings, SearchParams(q=query or None), mode, limit, 0)
    return list(result.get("items") or [])


def hit_text(hit: dict[str, Any]) -> str:
    parts = [
        hit.get("invoice_number"),
        hit.get("supplier_name"),
        hit.get("total"),
        hit.get("currency"),
        hit.get("filename"),
        hit.get("snippet"),
    ]
    return " ".join(str(p) for p in parts if p) or "(empty result)"


def hit_metadata(hit: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in hit.items() if k != "snippet"}


def hit_node_id(hit: dict[str, Any]) -> str:
    return str(hit.get("invoice_id") or hit.get("document_id") or "unknown")


def llama_index_nodes(hits: list[dict[str, Any]]) -> list[Any]:
    """Convert docint hits into ``NodeWithScore`` objects (imports LlamaIndex lazily)."""
    from llama_index.core.schema import NodeWithScore, TextNode

    nodes = []
    for hit in hits:
        node = TextNode(text=hit_text(hit), metadata=hit_metadata(hit), id_=hit_node_id(hit))
        nodes.append(NodeWithScore(node=node, score=float(hit.get("score") or 0.0)))
    return nodes


def build_llamaindex_retriever(session: Session, settings: Settings,
                               mode: str = "hybrid", limit: int = 10):
    """Return a LlamaIndex ``BaseRetriever`` backed by docint search."""
    try:
        from llama_index.core.retrievers import BaseRetriever
        from llama_index.core.schema import QueryBundle
    except ImportError as e:                       # pragma: no cover - optional dependency
        raise ImportError("Install llama-index-core (see requirements-rag.txt) to use this adapter") from e

    class DocIntLlamaRetriever(BaseRetriever):
        def _retrieve(self, query_bundle: QueryBundle):
            hits = search_hits(session, settings, query_bundle.query_str, mode, limit)
            return llama_index_nodes(hits)

    return DocIntLlamaRetriever()


def langchain_documents(hits: list[dict[str, Any]]) -> list[Any]:
    """Convert docint hits into LangChain ``Document`` objects (lazy import)."""
    from langchain_core.documents import Document

    return [
        Document(page_content=hit_text(hit), metadata=hit_metadata(hit), id=hit_node_id(hit))
        for hit in hits
    ]


def build_langchain_retriever(session: Session, settings: Settings,
                              mode: str = "hybrid", limit: int = 10):
    """Return a LangChain ``BaseRetriever`` backed by docint search."""
    try:
        from langchain_core.retrievers import BaseRetriever
        from langchain_core.callbacks import CallbackManagerForRetrieverRun
    except ImportError as e:                       # pragma: no cover - optional dependency
        raise ImportError("Install langchain-core (see requirements-rag.txt) to use this adapter") from e

    class DocIntLangChainRetriever(BaseRetriever):
        def _get_relevant_documents(self, query: str, *,
                                    run_manager: CallbackManagerForRetrieverRun) -> list[Any]:
            hits = search_hits(session, settings, query, mode, limit)
            return langchain_documents(hits)

    return DocIntLangChainRetriever()
