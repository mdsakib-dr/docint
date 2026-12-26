"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import useSWR from "swr";
import { api, DocumentSummary } from "@/lib/api";
import { DocumentTable } from "@/components/documents";
import { EmptyState, ErrorBanner, Spinner, Toast } from "@/components/ui";

function DocumentsInner() {
  const params = useSearchParams();
  const [status, setStatus] = useState("");
  const [kind, setKind] = useState("");
  const [filename, setFilename] = useState("");
  const [offset, setOffset] = useState(0);
  const [toast, setToast] = useState<string | null>(null);
  const batchId = params.get("batch_id") || "";
  const limit = 25;

  const key = `/documents?${new URLSearchParams({
    ...(status ? { status } : {}),
    ...(kind ? { kind } : {}),
    ...(batchId ? { batch_id: batchId } : {}),
    limit: String(limit),
    offset: String(offset),
  }).toString()}`;
  const { data, error, isLoading, mutate } = useSWR(key, () =>
    api.listDocuments({ status, kind, batch_id: batchId || undefined, limit, offset }), {
    refreshInterval: (latest) =>
      latest?.items?.some((d) => ["queued", "processing", "uploaded"].includes(d.status)) ? 3000 : 0,
  });
  const { data: stats } = useSWR("/stats", api.stats, { refreshInterval: 5000 });

  const documents = useMemo(() => {
    const items = data?.items || [];
    return filename ? items.filter((d) => d.filename.toLowerCase().includes(filename.toLowerCase())) : items;
  }, [data, filename]);

  async function reprocess(document: DocumentSummary) {
    try {
      await api.reprocess(document.id, { force: false });
      setToast(`Reprocessing ${document.filename}`);
      mutate();
    } catch (e) {
      setToast(e instanceof Error ? e.message : "Reprocess failed");
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-2xl font-bold">Documents</h1>
        {stats && (
          <div className="flex flex-wrap gap-2 text-xs">
            {Object.entries(stats.documents_by_status).map(([key, value]) => (
              <span key={key} className="rounded bg-white px-2 py-1 shadow-sm">{key}: {value}</span>
            ))}
            <span className="rounded bg-amber-50 px-2 py-1 text-amber-900">needs review: {stats.invoices_needing_review}</span>
          </div>
        )}
      </div>

      <div className="card grid gap-2 md:grid-cols-4">
        <label className="text-xs"><span className="label">Status</span>
          <select className="input" value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }}>
            <option value="">Any</option>
            {["queued", "processing", "processed", "needs_review", "reviewed", "failed"].map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <label className="text-xs"><span className="label">Type</span>
          <select className="input" value={kind} onChange={(e) => { setKind(e.target.value); setOffset(0); }}>
            <option value="">Any</option>
            {["pdf", "image", "spreadsheet", "csv"].map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <label className="text-xs"><span className="label">Filename</span>
          <input className="input" value={filename} onChange={(e) => setFilename(e.target.value)} placeholder="Filter filename" />
        </label>
        {batchId && <div className="self-end text-xs text-slate-500">Batch: {batchId}</div>}
      </div>

      {error && <ErrorBanner message={error instanceof Error ? error.message : "Could not load documents"} onRetry={() => mutate()} />}
      {isLoading && <Spinner />}
      {!isLoading && !documents.length && (
        <EmptyState title="No documents yet" hint="Upload a PDF, image or spreadsheet to get started."
          action={<a className="btn" href="/upload">Upload documents</a>} />
      )}
      {documents.length > 0 && (
        <div className="card overflow-x-auto">
          <DocumentTable documents={documents} onReprocess={reprocess} />
        </div>
      )}

      <div className="flex items-center gap-2">
        <button className="btn-secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}>Previous</button>
        <span className="text-sm text-slate-500">Showing {offset + 1}–{offset + documents.length} of {data?.total ?? 0}</span>
        <button className="btn-secondary" disabled={(data?.total ?? 0) <= offset + limit} onClick={() => setOffset(offset + limit)}>Next</button>
      </div>

      {toast && <Toast message={toast} onClose={() => setToast(null)} />}
    </div>
  );
}


export default function DocumentsPage() {
  return <Suspense fallback={<div className="p-4 text-sm text-slate-500">Loading…</div>}><DocumentsInner /></Suspense>;
}
