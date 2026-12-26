"use client";

import { useMemo, useState } from "react";
import useSWR from "swr";
import { api, DocumentSummary, ReconItem, ReconRun } from "@/lib/api";
import { ReconDiff } from "@/components/reconcile";
import { EmptyState, ErrorBanner, Spinner, Toast } from "@/components/ui";

const FINISHED = ["processed", "needs_review", "reviewed"];

export default function ReconcilePage() {
  const { data: documents } = useSWR("/documents?limit=200", () => api.listDocuments({ limit: 200 }));
  const [kind, setKind] = useState("pdf_excel");
  const [left, setLeft] = useState<string[]>([]);
  const [right, setRight] = useState<string[]>([]);
  const [runId, setRunId] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState("");

  const candidates = useMemo(
    () => (documents?.items || []).filter((d) => FINISHED.includes(d.status) && d.invoice_count > 0),
    [documents]);
  const { data: run } = useSWR<ReconRun & { items: ReconItem[]; total: number }>(
    runId ? [`/reconciliations/${runId}`, statusFilter] : null,
    () => api.getReconciliation(runId as string, { match_status: statusFilter || undefined }), {
    refreshInterval: (latest) => (latest && ["queued", "running"].includes(latest.status) ? 1500 : 0),
  });

  function toggle(id: string, side: "left" | "right") {
    const setter = side === "left" ? setLeft : setRight;
    setter((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);
  }

  async function start() {
    setError(null);
    if (!left.length || !right.length) {
      setError("Select at least one document on each side.");
      return;
    }
    try {
      const created = await api.createReconciliation({
        kind, left: { document_ids: left }, right: { document_ids: right },
      });
      setRunId(created.id);
      setToast("Reconciliation started");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start reconciliation");
    }
  }

  const summary = (run?.summary || {}) as { counts?: Record<string, number>; amount_at_risk?: Record<string, string> };

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Cross-verification</h1>
      <p className="text-sm text-slate-600">
        Compare two sets of extracted invoices (PDF↔PDF or PDF↔Excel). A match means the records agree — not that either is correct.
      </p>

      <div className="card space-y-2">
        <label className="text-xs"><span className="label">Kind</span>
          <select className="input max-w-xs" value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="pdf_pdf">PDF ↔ PDF</option>
            <option value="pdf_excel">PDF ↔ Excel</option>
          </select>
        </label>
        <div className="grid gap-3 md:grid-cols-2">
          {(["left", "right"] as const).map((side) => (
            <div key={side}>
              <h2 className="mb-1 text-sm font-semibold capitalize">{side} set</h2>
              <div className="max-h-64 space-y-1 overflow-auto rounded border border-slate-200 p-2">
                {candidates.map((doc: DocumentSummary) => {
                  const selected = (side === "left" ? left : right).includes(doc.id);
                  return (
                    <label key={doc.id} className={`flex items-center gap-2 rounded px-1 py-0.5 text-xs ${selected ? "bg-blue-50" : ""}`}>
                      <input type="checkbox" checked={selected} onChange={() => toggle(doc.id, side)} />
                      <span className="flex-1 truncate">{doc.filename}</span>
                      <span className="text-slate-400">{doc.invoice_count} inv</span>
                    </label>
                  );
                })}
                {!candidates.length && <p className="text-xs text-slate-500">No processed documents with invoices.</p>}
              </div>
            </div>
          ))}
        </div>
        <button className="btn" onClick={start}>Run reconciliation</button>
        {error && <ErrorBanner message={error} />}
      </div>

      {run && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
            {["matched", "mismatch", "missing_in_right", "missing_in_left", "ambiguous"].map((status) => (
              <div key={status} className="card text-center">
                <div className="text-xl font-bold">{summary.counts?.[status] || 0}</div>
                <div className="text-[11px] text-slate-500">{status.replaceAll("_", " ")}</div>
              </div>
            ))}
          </div>
          {summary.amount_at_risk && Object.keys(summary.amount_at_risk).length > 0 && (
            <p className="text-sm text-red-700">
              Amount at risk: {Object.entries(summary.amount_at_risk).map(([currency, amount]) => `${amount} ${currency}`).join(", ")}
            </p>
          )}
          <div className="flex items-center gap-2">
            <span className="text-sm">Status: {run.status}</span>
            <select className="input max-w-xs" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="">All items</option>
              {["matched", "mismatch", "missing_in_right", "missing_in_left", "ambiguous"].map((s) => <option key={s}>{s}</option>)}
            </select>
          </div>
          <div className="space-y-2">
            {(run.items || []).map((item) => <ReconDiff key={item.id} item={item as never} />)}
            {run.items?.length === 0 && <EmptyState title="No items for this filter" />}
          </div>
        </div>
      )}
      {runId && !run && <Spinner label="Loading reconciliation…" />}
      {toast && <Toast message={toast} onClose={() => setToast(null)} />}
    </div>
  );
}
