"""Embedding helpers and invoice/page summary text.

The default embedder is a deterministic hashing model (384 dims) so the whole
system runs offline and tests are reproducible. A sentence-transformers model
can be enabled with ``EMBEDDING_PROVIDER=sentence``; the vector dimension must
stay 384 to match the schema.
"""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from typing import Any, Protocol

from app.config import Settings

DIM = 384
_TOKEN = re.compile(r"[a-z0-9]+")


class Embedder(Protocol):
    model: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashingEmbedder:
    """Bag-of-words hashing with bigrams; cosine-normalized, deterministic."""

    model = "hashing-ngram-v1"
    dim = DIM

    def _one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = _TOKEN.findall((text or "").lower())
        grams = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]
        for token in grams:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[index] += sign
        norm = sum(v * v for v in vec) ** 0.5
        return [v / norm for v in vec] if norm else vec

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]


class SentenceTransformerEmbedder:
    """Optional local model (CPU). Requires the sentence-transformers package."""

    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer(model_name)
        self.model = model_name
        self.dim = int(self._model.get_sentence_embedding_dimension())

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [list(map(float, row)) for row in self._model.encode(texts, normalize_embeddings=True)]


@lru_cache(maxsize=4)
def get_embedder(model: str, provider: str) -> Embedder:
    if provider == "sentence":
        try:
            return SentenceTransformerEmbedder(model)
        except Exception:
            # Model download/import failure must not break the pipeline.
            return HashingEmbedder()
    return HashingEmbedder()


def embedder_for(settings: Settings) -> Embedder:
    return get_embedder(settings.embedding_model, settings.embedding_provider)


def chunk_text(text: str, size: int = 300, overlap: int = 50) -> list[str]:
    """Split text into ~``size``-token chunks with ``overlap`` tokens."""
    words = (text or "").split()
    if not words:
        return []
    if len(words) <= size:
        return [" ".join(words)]
    step = max(1, size - overlap)
    chunks = []
    for start in range(0, len(words), step):
        chunk = words[start:start + size]
        if chunk:
            chunks.append(" ".join(chunk))
        if start + size >= len(words):
            break
    return chunks


def _money(value: Any) -> str:
    return "" if value is None else str(value)


def summarize_invoice(invoice: Any) -> str:
    """Short synthetic summary built from typed fields (clean embedding input)."""
    items = list(getattr(invoice, "line_items", []) or [])[:10]
    descriptions = ", ".join((getattr(i, "description", "") or "") for i in items if getattr(i, "description", ""))
    parts = [
        f"{invoice.supplier_name or 'Unknown supplier'} invoice {invoice.invoice_number or ''}",
        f"dated {invoice.invoice_date.isoformat() if invoice.invoice_date else ''}",
        f"for {invoice.customer_name or 'unknown customer'}.",
        f"Total {_money(invoice.total)} {invoice.currency or ''}.",
    ]
    if descriptions:
        parts.append(f"Items: {descriptions}.")
    return " ".join(p for p in parts if p)
