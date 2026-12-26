# LlamaIndex / LangChain retriever adapter

docint's own retrieval is built directly on PostgreSQL: structured filters + full-text
(`websearch_to_tsquery`) + trigram fuzzy + pgvector cosine + reciprocal-rank fusion. That keeps
ranking fully under our control and the test suite hermetic.

For framework interoperability, `backend/app/search/frameworks.py` wraps the same hybrid search
as standard retriever objects. Frameworks are **optional dependencies**:

```bash
pip install -r backend/requirements-rag.txt   # llama-index-core, langchain-core
```

## LlamaIndex

```python
from app.config import get_settings
from app.db.session import get_session
from app.search.frameworks import build_llamaindex_retriever

with get_session() as session:                 # or use your FastAPI dependency session
    retriever = build_llamaindex_retriever(session, get_settings(), mode="hybrid", limit=10)
    nodes = retriever.retrieve("Acme invoices over 500 USD")
    for n in nodes:
        print(n.score, n.node.metadata["invoice_number"], n.node.text[:80])

    # Drop-in for a QueryEngine:
    # from llama_index.core.query_engine import RetrieverQueryEngine
    # engine = RetrieverQueryEngine(retriever=retriever)
```

Each hit becomes a `TextNode` with `metadata` (invoice_id, document_id, supplier, total,
currency, matched_by, score) and `score = hit.score`; the node id is the invoice id.

## LangChain

```python
from langchain_core.prompts import ChatPromptTemplate
from app.config import get_settings
from app.db.session import get_session
from app.search.frameworks import build_langchain_retriever

with get_session() as session:
    retriever = build_langchain_retriever(session, get_settings(), mode="hybrid", limit=10)
    docs = retriever.invoke("invoices from Globex in EUR")
    for d in docs:
        print(d.id, d.metadata["matched_by"], d.page_content[:80])

    # Standard RAG chain (any chat model):
    # chain = {"context": retriever, "question": RunnablePassthrough()} | prompt | llm
```

Each hit becomes a LangChain `Document` (`page_content` = invoice number/supplier/total/snippet,
`metadata` = structured hit fields, `id` = invoice id).

## Design notes / interview talking points

- **Why not use a framework for the core?** Direct SQL gave us exact control over filters,
  full-text + pgvector fusion (RRF), superseded-invoice filtering, and deterministic offline
  tests. The adapter exists so framework-based callers (LlamaIndex query engines, LangChain
  chains) can reuse the retrieval layer without duplicating ranking logic.
- **What the adapter does not do:** it doesn't re-embed documents with the framework — docint's
  own indexer/embedder remains the source of truth. That avoids two vector stores drifting.
- **Tests:** `tests/unit/test_frameworks.py` stubs the framework modules (so CI needs no heavy
  deps) and verifies hit → node/document conversion and error messages when deps are missing.
- **Tradeoff to mention:** LlamaIndex/LangChain bring ingestion/parsing/chunking abstractions
  that would replace our OCR/segment/evidence pipeline; here they are used only at the
  retrieval boundary.
