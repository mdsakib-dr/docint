/* Typed client for the Document Intelligence API. */

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

export type DocumentStatus =
  | "uploaded" | "queued" | "processing" | "processed"
  | "needs_review" | "failed" | "reviewed";

export interface DocumentSummary {
  id: string;
  filename: string;
  kind: string;
  mime_type: string | null;
  size_bytes: number;
  status: DocumentStatus;
  page_count: number | null;
  pages_done: number;
  invoice_count: number;
  needs_review_count: number;
  error_code: string | null;
  error_message: string | null;
  attempts: number;
  batch_id: string | null;
  uploaded_at: string;
  processed_at: string | null;
}

export interface DocumentStatusInfo {
  id: string;
  status: DocumentStatus;
  stage: string | null;
  progress: number;
  pages_done: number;
  page_count: number | null;
  error_code: string | null;
  retryable: boolean | null;
  warnings: string[];
  warning?: string;
}

export interface Finding {
  id: number;
  rule: string;
  field: string | null;
  severity: "info" | "warning" | "error";
  message: string;
  context: Record<string, unknown>;
  acknowledged_at: string | null;
  note: string | null;
}

export interface LineItem {
  position: number;
  description: string | null;
  quantity: string | null;
  unit_price: string | null;
  amount: string | null;
  page_no: number | null;
  evidence: string | null;
}

export interface FieldValue {
  value: string | null;
  confidence: number;
  page: number | null;
  evidence: string | null;
  evidence_ok: boolean | null;
  source: "llm" | "sheet_mapping" | "user";
  reason?: string | null;
  rejected_value?: string | null;
}

export interface Invoice {
  id: string;
  document_id: string;
  document_type: string;
  page_start: number | null;
  page_end: number | null;
  source_kind: string;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: string | null;
  tax: string | null;
  total: string | null;
  currency: string | null;
  discount: string | null;
  shipping: string | null;
  fields: Record<string, FieldValue>;
  line_items: LineItem[];
  findings: Finding[];
  review_status: string;
  min_confidence: number | null;
  version: number;
  extraction_model: string | null;
  prompt_version: string | null;
}

export interface DocumentResult {
  document: DocumentSummary;
  invoices: Invoice[];
  skipped_pages: number[];
  failed_pages: number[];
  warnings: string[];
}

export interface Page {
  page_no: number;
  label: string | null;
  method: string;
  ocr_confidence: number | null;
  text: string;
  table?: { header: string[]; rows: (string | number | null)[][]; preface: (string | number | null)[][]; n_rows: number } | null;
  warnings: string[];
}

export interface HistoryEntry {
  attempt: number;
  stage: string;
  status: string;
  started_at: string;
  duration_ms: number | null;
  error_code: string | null;
  detail: Record<string, unknown>;
}

export interface SearchHit {
  invoice_id: string | null;
  document_id: string;
  filename: string;
  page_no: number | null;
  invoice_number: string | null;
  supplier_name: string | null;
  invoice_date: string | null;
  total: string | null;
  currency: string | null;
  review_status: string | null;
  score: number;
  matched_by: string[];
  snippet: string | null;
}

export interface SearchResponse {
  items: SearchHit[];
  total: number;
  mode: string;
}

export interface ReconRun {
  id: string;
  kind: string;
  status: string;
  summary: Record<string, unknown>;
  created_at: string;
  finished_at: string | null;
}

export interface ReconItem {
  id: number;
  left_invoice_id: string | null;
  right_invoice_id: string | null;
  match_status: string;
  match_method: string | null;
  score: number | null;
  diffs: { field: string; left: string | null; right: string | null; delta: string | null }[];
}

export class ApiError extends Error {
  code: string;
  details: Record<string, unknown>;
  status: number;
  constructor(status: number, code: string, message: string, details: Record<string, unknown>) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = body?.error || {};
    throw new ApiError(response.status, error.code || "ERROR", error.message || response.statusText,
      error.details || {});
  }
  return body as T;
}

export const api = {
  health: () => request<{ status: string; supported_extensions: string[]; max_upload_mb: number }>("/health"),
  stats: () => request<{ documents_by_status: Record<string, number>; invoices_needing_review: number; median_processing_seconds: number | null }>("/stats"),

  listDocuments: (params: Record<string, string | number | undefined> = {}) => {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => v !== undefined && v !== "" && query.set(k, String(v)));
    return request<{ items: DocumentSummary[]; total: number }>(`/documents?${query.toString()}`);
  },
  getDocument: (id: string) => request<DocumentSummary>(`/documents/${id}`),
  getStatus: (id: string) => request<DocumentStatusInfo>(`/documents/${id}/status`),
  getResult: (id: string, limit = 100, offset = 0) =>
    request<DocumentResult>(`/documents/${id}/result?limit=${limit}&offset=${offset}`),
  getPages: (id: string, limit = 200, offset = 0) =>
    request<{ items: Page[]; total: number }>(`/documents/${id}/pages?limit=${limit}&offset=${offset}`),
  pageImage: (id: string, page: number, width = 1000) =>
    `${API_BASE}/documents/${id}/pages/${page}/image?width=${width}`,
  getHistory: (id: string) => request<HistoryEntry[]>(`/documents/${id}/history`),
  reprocess: (id: string, body: { from_stage?: string; force?: boolean }) =>
    request<DocumentStatusInfo>(`/documents/${id}/reprocess`, { method: "POST", body: JSON.stringify(body) }),
  deleteDocument: (id: string) =>
    request<void>(`/documents/${id}?confirm=true`, { method: "DELETE" }),

  getInvoice: (id: string) => request<Invoice>(`/invoices/${id}`),
  patchInvoice: (id: string, version: number, patch: Record<string, unknown>) =>
    request<Invoice>(`/invoices/${id}`, {
      method: "PATCH",
      headers: { "If-Match": String(version) },
      body: JSON.stringify(patch),
    }),
  approveInvoice: (id: string) => request<Invoice>(`/invoices/${id}/approve`, { method: "POST" }),
  acknowledgeFinding: (invoiceId: string, findingId: number, note: string) =>
    request<Finding>(`/invoices/${invoiceId}/findings/${findingId}/acknowledge`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  corrections: (id: string) =>
    request<{ id: number; field: string; old_value: string | null; new_value: string | null; corrected_at: string }[]>(
      `/invoices/${id}/corrections`),

  search: (params: Record<string, string | number | undefined>) => {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => v !== undefined && v !== "" && query.set(k, String(v)));
    return request<SearchResponse>(`/search?${query.toString()}`);
  },

  createReconciliation: (body: { kind: string; left: { document_ids: string[] }; right: { document_ids: string[] } }) =>
    request<ReconRun>("/reconciliations", { method: "POST", body: JSON.stringify(body) }),
  listReconciliations: () => request<ReconRun[]>("/reconciliations"),
  getReconciliation: (id: string, params: Record<string, string | number | undefined> = {}) => {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => v !== undefined && v !== "" && query.set(k, String(v)));
    return request<ReconRun & { items: ReconItem[]; total: number }>(`/reconciliations/${id}?${query.toString()}`);
  },
};

/** Upload a single file with per-file progress (XHR because fetch has no upload progress). */
export function uploadFile(file: File, onProgress?: (percent: number) => void): Promise<{
  filename: string;
  outcome: "accepted" | "duplicate" | "rejected";
  document_id: string | null;
  duplicate_of: string | null;
  error: { error?: { code: string; message: string } } | null;
  batch_id?: string;
}> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/documents`);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    xhr.onload = () => {
      try {
        const body = JSON.parse(xhr.responseText);
        if (xhr.status >= 400) {
          reject(new ApiError(xhr.status, body?.error?.code || "UPLOAD_FAILED",
            body?.error?.message || "Upload failed", body?.error?.details || {}));
          return;
        }
        resolve({ ...body.items[0], batch_id: body.batch_id });
      } catch (e) {
        reject(e);
      }
    };
    xhr.onerror = () => reject(new ApiError(0, "NETWORK", "Network error during upload", {}));
    const form = new FormData();
    form.append("files", file);
    xhr.send(form);
  });
}
