# 09 — Database Search Specification (keyword + semantic)

Requirement R-DB-2 (keyword-based filtering) and R-DB-3 (semantic search). One endpoint,
`GET /search`, three modes.

## 1. What is searchable

| Unit | Text used | Store |
|---|---|---|
| Invoice | `"{supplier} invoice {number} dated {date} for {customer}. Total {total} {currency}. Items: {first 10 line descriptions}"` — a short synthetic summary built from the **typed** fields | `embeddings` row (`invoice_id`, `chunk_text`) |
| Page | raw page text, split into ~300-token chunks with 50-token overlap | `embeddings` rows (`document_id`, `page_no`) |
| Page (keyword) | raw page text | `document_pages.text_tsv` and trigram index |

Embedding the invoice summary rather than raw OCR text gives clean, comparable vectors; page-chunk
embeddings cover free-text questions ("shipping to Rotterdam") and non-invoice documents.

## 2. Modes

### keyword
Structured filters (exact SQL, combined with AND):
`supplier` (trigram similarity ≥ 0.3 or `ILIKE`), `customer`, `invoice_number` (matches `norm_number`
after normalizing the query), `date_from/date_to`, `min_total/max_total` (NUMERIC comparison,
parse the strings as Decimal), `currency`, `review_status`, `document_status`.
Free text `q`:
1. **Full-text**: `text_tsv @@ websearch_to_tsquery('simple', q)`, ranked with `ts_rank_cd`. Use
   the `simple` configuration, not `english`: invoice text is full of names, codes and numbers that
   stemming and stop words damage. `websearch_to_tsquery` accepts user input safely.
2. **Fuzzy fallback** when full-text returns fewer than `limit` hits: `similarity(text, q)` over
   the trigram index, or `word_similarity` for single tokens (typos like `Acme Tradng`).
Snippet: `ts_headline(...)` with `StartSel=<mark>,StopSel=</mark>`; HTML-escape the surrounding text
in the API (or render with a sanitizer) so OCR'd content cannot inject markup into the UI.

### semantic
1. Embed `q` with the same model used at indexing (store `embedding_model` in settings; refuse to
   mix models).
2. `ORDER BY embedding <=> :qvec LIMIT k` (cosine distance, HNSW). Apply structured filters **in
   the same query** (join to invoices) so filtering happens with the vector search; with strong
   filters set `SET LOCAL hnsw.ef_search = 100` or higher so enough rows survive filtering.
3. Convert distance to similarity (`1 − distance`), drop hits below `MIN_SEMANTIC_SCORE` (tune on
   dev queries; semantic search always returns *something*, so a floor is needed).
4. Group by invoice/document, keep the best chunk as the snippet.

### hybrid (default)
Run keyword and semantic, merge with **reciprocal rank fusion**: `score = Σ 1/(60 + rank_i)`.
RRF needs no score calibration between a `ts_rank` and a cosine similarity. `matched_by` lists
which retrievers found the hit so the UI can show *why* a result appeared.

## 3. Known limits (state them in the README)

- Embeddings are weak at exact numbers and codes. "invoices over 5000" is a **filter**, not a
  semantic query. The UI therefore offers filters next to the search box.
- Optional stretch: an LLM `query_parse` step that turns "Acme invoices from last March above 5k"
  into filters + residual text. Keep it optional and show the parsed filters to the user.
- Only current invoices (`superseded_at IS NULL`) are returned.

## 4. Embedding model

Choose a 384-dimension multilingual-capable sentence model that runs on CPU and pin its exact name
and version in `.env` (`EMBEDDING_MODEL`). **The vector dimension in `001_init.sql` (`vector(384)`)
must equal the model's output size**; changing models means a migration and a full re-embed.
Download the model weights at image build time so workers do not need internet at runtime.
Embedding work belongs to the `llm`/`embed` queue, batched (32–64 chunks per call).

## 5. Index maintenance

- After a correction changes supplier/number/total/customer, re-embed that invoice's summary row
  (cheap: one row).
- On `force` reprocess, superseded invoices' embeddings are deleted.
- HNSW parameters: defaults (`m=16, ef_construction=64`) are fine at this scale; revisit only if
  recall is a measured problem.

## 6. Tests and evaluation

| Test | Asserts |
|---|---|
| each structured filter alone and combined | correct rows |
| full-text on invoice number / supplier / a phrase in OCR text | hit with highlighted snippet |
| typo query | fuzzy fallback finds it |
| semantic paraphrase | "monthly cloud hosting bill" finds an invoice for "AWS services" in a seeded set |
| hybrid ≥ either alone | on the labeled query set |
| injection | `q = "'; DROP TABLE invoices; --"` returns normally; `<script>` in OCR text is escaped |
| superseded excluded | forced reprocess does not return old rows |

Report **recall@5 / recall@10 and MRR** for keyword, semantic and hybrid on 20–30 hand-written
queries with known relevant documents (written *before* looking at results). Say how many queries
there were; do not over-claim from a small set.
