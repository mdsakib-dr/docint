# 10 — Frontend Specification

Next.js (App Router) + TypeScript + Tailwind. Generate the API client from `schemas/openapi.yaml`.
Data fetching with SWR (polling and cache invalidation). No global state library.
Keep it simple and finished rather than ambitious.

## 1. Screens

```mermaid
flowchart LR
    N[Top nav] --> U[/upload/]
    N --> D[/documents/]
    N --> R[/review queue/]
    N --> S[/search/]
    N --> C[/reconcile/]
    D --> DD[/documents/:id/]
    R --> DD
    S --> DD
```

### 1.1 Upload (`/upload`)
- Drag-and-drop zone + file picker, multiple files, accepts `.pdf .jpg .jpeg .png .tif .tiff .xlsx .xls .csv`.
- Client-side pre-check: extension and size (`MAX_UPLOAD_MB` from `/health` or build env). Rejected
  files are listed with the reason and excluded from the upload.
- Per-file upload progress (use `XMLHttpRequest`/`fetch` with progress, or upload files as separate
  requests so each has its own bar). After the upload each file shows the server outcome
  (accepted / duplicate with link / rejected with reason).
- When done: "View processing" → `/documents?batch_id=…`.

### 1.2 Documents list (`/documents`)
- Table: filename, type icon, status badge, progress bar (only while queued/processing), pages,
  invoices, needs-review count, uploaded time, actions.
- Filters: status, type, text filter on filename; sort by uploaded time.
- Polls `GET /documents?…` every 3 s **only while any visible row is active**, per-row
  `/status` every 2 s for active rows. Stop polling when the tab is hidden.
- Failed rows show `error_code`, a plain-language message, and **Reprocess** (primary if
  `retryable`, secondary otherwise, with a confirmation).
- Header counters from `/stats`.

### 1.3 Document detail / review (`/documents/:id`) — the core screen
Three-pane layout (stack on narrow screens):

| Pane | Content |
|---|---|
| Left: **Source** | Page image (`/pages/{n}/image`) with page navigator and zoom for PDFs/images; for spreadsheets a scrollable table of the sheet; OCR confidence badge per page; page warnings |
| Middle: **Invoices** | If the document has many invoices: a virtualized list with status chips and page ranges, filter "needs review only", sorted by lowest confidence |
| Right: **Fields** | Selected invoice: each field with value, confidence meter, evidence quote (click → jumps to the page and highlights the quote in the page text), edit control; line-items table (editable); **Validation** panel grouped by severity with the rule's human message and `expected/actual/delta` |

Behaviors:
- Edit a field inline → **Save** sends `PATCH` with `If-Match`; on success replace the invoice with
  the response (fresh findings appear immediately). On `412` show "Someone else changed this" with a
  diff and *Reload* / *Overwrite*. On `422` show per-field errors.
- A corrected field shows a "corrected by you" mark and its original value on hover (from `corrections`).
- Findings: errors cannot be dismissed; warnings have *Acknowledge* with a note.
- *Approve* is disabled while error findings exist, with the reason shown.
- Keyboard: `j/k` next/previous invoice in the queue, `e` edit, `⌘/Ctrl+Enter` save, `a` approve.
- **Processing timeline** drawer: `/history` rows (stage, duration, error) — useful for the demo.
- Null fields display "Not found" (muted), never an empty string or a zero.

### 1.4 Review queue (`/review`)
All invoices with `review_status = needs_review`, ordered by lowest `min_confidence`, with the top
finding as a preview. Clicking opens the detail screen focused on that invoice. This is where a
reviewer spends the day.

### 1.5 Search (`/search`)
Search box + mode toggle (Hybrid / Keyword / Semantic), filter chips (supplier, invoice number,
date range, amount range, currency, review status). Results show invoice number, supplier, date,
total, status chip, `matched_by` tags and a snippet with `<mark>` highlights (sanitized). Empty,
loading and error states. URL query string reflects the search so results are shareable.

### 1.6 Reconcile (`/reconcile`)
Pick two sets (documents), choose kind, run; show summary cards (matched / mismatch / missing /
ambiguous / amount at risk), a filterable list, and a side-by-side field diff for a selected pair.
Resolve with a note.

## 2. Component inventory

`FileDropzone`, `UploadRow`, `StatusBadge`, `ProgressBar`, `DocumentTable`, `PageViewer`,
`SpreadsheetViewer`, `InvoiceList` (virtualized), `FieldEditor`, `ConfidenceMeter`,
`EvidenceQuote`, `LineItemsTable`, `FindingsPanel`, `Timeline`, `SearchBar`, `FilterChips`,
`ResultCard`, `ReconDiff`, `ErrorBanner`, `EmptyState`, `Toast`.

## 3. States every data view must handle

Loading (skeleton), empty (with the next action), error (message + retry), partial (e.g. some
pages failed), and stale-version conflict. A screen without these is not finished.

## 4. Status vocabulary (UI ↔ API)

| API `status` | Badge | Meaning shown to the user |
|---|---|---|
| `uploaded`/`queued` | grey "Queued" | waiting for a worker |
| `processing` | blue "Processing 42 %" | stage name beneath |
| `processed` | green "Done" | no issues found |
| `needs_review` | amber "Needs review (3)" | count of flagged invoices |
| `failed` | red "Failed" + code | reason + Reprocess |
| `reviewed` | green check "Reviewed" | |

Never rely on color alone: include text and icon.

## 5. Quality bar

- Responsive down to tablet; keyboard accessible; visible focus; labels on inputs; `aria-live` on
  progress/toasts.
- Escape all server text (OCR output is untrusted). The only HTML rendered is `<mark>` from search
  snippets, sanitized.
- Money shown with the invoice currency and locale formatting, but the edit control works on the raw
  decimal string and validates `^-?\d+(\.\d+)?$` client-side.
- No secrets in the client bundle; API base URL via `NEXT_PUBLIC_API_URL`.

## 6. Frontend tests

Component tests (Vitest + Testing Library) for `FieldEditor` (validation, conflict handling),
`FindingsPanel` (acknowledge rules), upload pre-checks; one Playwright end-to-end test:
upload a fixture invoice → wait for status → open → correct a mismatched total → finding disappears
→ search finds it. The Playwright test also produces the screen flow for the walkthrough video.
