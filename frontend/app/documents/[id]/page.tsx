"use client";

import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import useSWR from "swr";
import { api, DocumentResult, Invoice } from "@/lib/api";
import { PageViewer, SpreadsheetViewer, Timeline } from "@/components/documents";
import { FieldEditor, FIELD_LABELS, FindingsPanel, InvoiceList, LineItemsEditor, money } from "@/components/invoice";
import { EmptyState, ErrorBanner, ProgressBar, Spinner, StatusBadge, Toast } from "@/components/ui";

const FIELDS = Object.keys(FIELD_LABELS);

function DocumentDetailInner() {
  const { id } = useParams<{ id: string }>();
  const query = useSearchParams();
  const [selectedId, setSelectedId] = useState<string | null>(query.get("invoice"));
  const [pageNo, setPageNo] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [showTimeline, setShowTimeline] = useState(false);
  const [editField, setEditField] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const { data: status, error: statusError, mutate: mutateStatus } = useSWR(
    id ? `/documents/${id}/status` : null, () => api.getStatus(id), { refreshInterval: 2000 });
  const finished = status && ["processed", "needs_review", "reviewed", "failed"].includes(status.status);

  const { data: result, error: resultError, isLoading, mutate } = useSWR<DocumentResult>(
    id && finished ? `/documents/${id}/result` : null, () => api.getResult(id, 200),
    { refreshInterval: finished ? 0 : 3000 });
  const { data: pages } = useSWR(id ? `/documents/${id}/pages` : null, () => api.getPages(id, 200));
  const { data: history } = useSWR(id ? `/documents/${id}/history` : null, () => api.getHistory(id), {
    refreshInterval: finished ? 0 : 5000,
  });

  const invoices = useMemo(() => result?.invoices || [], [result]);
  const selected = useMemo(
    () => invoices.find((invoice) => invoice.id === selectedId) || invoices[0] || null,
    [invoices, selectedId]);

  useEffect(() => {
    if (selected && selected.id !== selectedId) setSelectedId(selected.id);
  }, [selected, selectedId]);

  useEffect(() => {
    setEditField(null);
  }, [selected?.id]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      if (target && (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement
        || target instanceof HTMLSelectElement || target.isContentEditable)) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (!selected) return;
      if (event.key === "j" || event.key === "k") {
        const index = invoices.findIndex((invoice) => invoice.id === selected.id);
        const next = event.key === "j" ? index + 1 : index - 1;
        if (invoices[next]) setSelectedId(invoices[next].id);
      } else if (event.key === "e") {
        event.preventDefault();
        setEditField(FIELDS[0]);
      } else if (event.key === "a") {
        event.preventDefault();
        approveSelected();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [invoices, selected]);

  function invoiceChanged(updated: Invoice) {
    mutate((current) => current ? {
      ...current, invoices: current.invoices.map((invoice) => invoice.id === updated.id ? updated : invoice),
    } : current, false);
    mutateStatus();
  }

  async function approveSelected() {
    if (!selected) return;
    try {
      invoiceChanged(await api.approveInvoice(selected.id));
      setToast("Invoice approved");
    } catch (e) {
      setToast(e instanceof Error ? e.message : "Approve failed");
    }
  }

  async function reprocess(force: boolean) {
    try {
      await api.reprocess(id, { force });
      setToast("Reprocessing started");
      mutateStatus();
    } catch (e) {
      setToast(e instanceof Error ? e.message : "Reprocess failed");
    }
  }

  if (statusError) return <ErrorBanner message={statusError instanceof Error ? statusError.message : "Document not found"} />;
  if (!status) return <Spinner label="Loading document…" />;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">{result?.document.filename || `Document ${id.slice(0, 8)}`}</h1>
          <p className="text-xs text-slate-500">ID {id}</p>
        </div>
        <div className="flex items-center gap-3">
          <StatusBadge status={status.status} progress={status.progress} count={result?.document.needs_review_count} />
          {status.error_code && <span className="text-xs text-red-700">{status.error_code}</span>}
          <button className="btn-secondary" onClick={() => setShowTimeline((v) => !v)}>Timeline</button>
          {status.status === "failed" && (
            <button className="btn" onClick={() => reprocess(false)}>Reprocess</button>
          )}
        </div>
      </div>

      {!finished && (
        <div className="card space-y-2">
          <div className="flex items-center gap-3">
            <ProgressBar value={status.progress} />
            <span className="text-sm text-slate-600">Stage: {status.stage || "queued"}</span>
          </div>
          <p className="text-xs text-slate-500">Pages done: {status.pages_done} / {status.page_count ?? "?"}</p>
        </div>
      )}

      {status.status === "failed" && !result && (
        <EmptyState title="Processing failed" hint={`${status.error_code || "Error"}${status.retryable ? " — safe to reprocess." : ""}`} />
      )}

      {showTimeline && (
        <div className="card">
          <h2 className="mb-2 text-sm font-semibold">Processing timeline</h2>
          <Timeline entries={history || []} />
        </div>
      )}

      {resultError && <ErrorBanner message={resultError instanceof Error ? resultError.message : "Could not load result"} onRetry={() => mutate()} />}
      {isLoading && <Spinner label="Loading extraction…" />}

      {result && (
        <div className="grid gap-4 lg:grid-cols-12">
          <section className="card space-y-2 lg:col-span-5" aria-label="Source">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold">Source</h2>
              <label className="text-xs text-slate-500">Zoom
                <input type="range" min={0.5} max={2} step={0.1} value={zoom}
                  onChange={(e) => setZoom(Number(e.target.value))} className="ml-1 align-middle" />
              </label>
            </div>
            {result.document.kind === "spreadsheet" || result.document.kind === "csv" ? (
              <>
                <select className="input" value={pageNo} onChange={(e) => setPageNo(Number(e.target.value))}>
                  {(pages?.items || []).map((page) => <option key={page.page_no} value={page.page_no}>{page.label || `Sheet ${page.page_no}`}</option>)}
                </select>
                <SpreadsheetViewer page={pages?.items.find((page) => page.page_no === pageNo)} />
              </>
            ) : (
              <PageViewer documentId={id} pageNo={pageNo} pageCount={status.page_count || 1}
                onChange={setPageNo} zoom={zoom} />
            )}
            <div className="text-xs text-slate-500">
              {pages?.items.find((p) => p.page_no === pageNo)?.warnings?.map((w) => <div key={w}>{w}</div>)}
            </div>
            {result.failed_pages.length > 0 && (
              <p className="text-xs text-red-700">Failed pages: {result.failed_pages.join(", ")}</p>
            )}
            {result.skipped_pages.length > 0 && (
              <p className="text-xs text-slate-500">Skipped non-invoice pages: {result.skipped_pages.join(", ")}</p>
            )}
          </section>

          <section className="card lg:col-span-3" aria-label="Invoices">
            <h2 className="mb-2 text-sm font-semibold">Invoices ({invoices.length})</h2>
            <InvoiceList invoices={invoices} selectedId={selected?.id || null} onSelect={(inv) => setSelectedId(inv.id)} />
          </section>

          <section className="card space-y-3 lg:col-span-4" aria-label="Fields">
            {!selected && <p className="text-sm text-slate-500">Select an invoice.</p>}
            {selected && (
              <>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-semibold">{selected.invoice_number || "Invoice"}</h2>
                    <p className="text-xs text-slate-500">
                      {selected.page_start ? `Pages ${selected.page_start}–${selected.page_end || selected.page_start}` : ""}
                      {selected.extraction_model ? ` · ${selected.extraction_model}` : ""}
                    </p>
                  </div>
                  <div className="text-right text-sm font-semibold">{money(selected.total, selected.currency)}</div>
                </div>

                <div>
                  {FIELDS.map((field) => (
                    <FieldEditor key={field} invoice={selected} field={field}
                      value={(selected as unknown as Record<string, string | null>)[field] ?? null}
                      onSaved={invoiceChanged} onJump={setPageNo}
                      autoEdit={editField === field} onAutoEdit={() => setEditField(null)} />
                  ))}
                </div>

                <div>
                  <h3 className="mb-1 text-sm font-semibold">Line items</h3>
                  <LineItemsEditor invoice={selected} onSaved={invoiceChanged} />
                </div>

                <FindingsPanel invoice={selected} onChanged={invoiceChanged} onError={setToast} />
              </>
            )}
          </section>
        </div>
      )}

      {toast && <Toast message={toast} onClose={() => setToast(null)} />}
    </div>
  );
}


export default function DocumentDetailPage() {
  return <Suspense fallback={<div className="p-4 text-sm text-slate-500">Loading…</div>}><DocumentDetailInner /></Suspense>;
}
