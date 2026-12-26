"use client";

import Link from "next/link";
import { DocumentSummary, HistoryEntry, Page } from "@/lib/api";
import { ProgressBar, StatusBadge } from "./ui";

const KIND_ICON: Record<string, string> = {
  pdf: "PDF", image: "IMG", spreadsheet: "XLS", csv: "CSV", unknown: "?",
};

export function DocumentTable({ documents, onReprocess }: {
  documents: DocumentSummary[];
  onReprocess?: (doc: DocumentSummary) => void;
}) {
  if (!documents.length) return null;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
          <tr>
            <th className="p-2">File</th><th className="p-2">Type</th><th className="p-2">Status</th>
            <th className="p-2">Progress</th><th className="p-2">Pages</th><th className="p-2">Invoices</th>
            <th className="p-2">Uploaded</th><th className="p-2">Actions</th>
          </tr>
        </thead>
        <tbody>
          {documents.map((doc) => (
            <tr key={doc.id} className="border-b border-slate-100 align-top hover:bg-slate-50">
              <td className="p-2">
                <Link className="font-medium text-blue-700 hover:underline" href={`/documents/${doc.id}`}>
                  {doc.filename}
                </Link>
                {doc.error_code && <div className="text-xs text-red-700">{doc.error_code}: {doc.error_message}</div>}
              </td>
              <td className="p-2"><span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">{KIND_ICON[doc.kind] || doc.kind}</span></td>
              <td className="p-2"><StatusBadge status={doc.status} count={doc.needs_review_count} /></td>
              <td className="p-2">
                {(doc.status === "processing" || doc.status === "queued") && doc.page_count
                  ? <ProgressBar value={doc.pages_done / doc.page_count} /> : <span className="text-slate-400">—</span>}
              </td>
              <td className="p-2">{doc.page_count ?? "—"}</td>
              <td className="p-2">{doc.invoice_count}{doc.needs_review_count ? ` (${doc.needs_review_count} review)` : ""}</td>
              <td className="p-2 text-slate-500">{new Date(doc.uploaded_at).toLocaleString()}</td>
              <td className="p-2">
                {doc.status === "failed" && onReprocess && (
                  <button className="btn-secondary" onClick={() => onReprocess(doc)}>Reprocess</button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PageViewer({ documentId, pageNo, pageCount, onChange, zoom = 1 }: {
  documentId: string;
  pageNo: number;
  pageCount: number;
  onChange: (page: number) => void;
  zoom?: number;
}) {
  const width = Math.round(1000 * zoom);
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-sm">
        <button className="btn-secondary" disabled={pageNo <= 1} onClick={() => onChange(pageNo - 1)}>Prev</button>
        <span>Page {pageNo} / {pageCount || "?"}</span>
        <button className="btn-secondary" disabled={pageNo >= pageCount} onClick={() => onChange(pageNo + 1)}>Next</button>
      </div>
      <div className="overflow-auto rounded border border-slate-200 bg-white">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1"}/documents/${documentId}/pages/${pageNo}/image?width=${width}`}
          alt={`Page ${pageNo}`} className="max-w-none" />
      </div>
    </div>
  );
}

export function SpreadsheetViewer({ page }: { page: Page | undefined }) {
  if (!page?.table) return <p className="text-sm text-slate-500">No table data for this sheet.</p>;
  return (
    <div className="max-h-[60vh] overflow-auto rounded border border-slate-200">
      <table className="w-full text-left text-xs">
        <thead className="sticky top-0 bg-slate-100">
          <tr>{page.table.header.map((h, i) => <th key={i} className="border p-1">{h}</th>)}</tr>
        </thead>
        <tbody>
          {page.table.rows.slice(0, 500).map((row, r) => (
            <tr key={r}>{row.map((cell, c) => <td key={c} className="border p-1">{cell === null ? "" : String(cell)}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Timeline({ entries }: { entries: HistoryEntry[] }) {
  if (!entries.length) return <p className="text-sm text-slate-500">No processing history yet.</p>;
  return (
    <ol className="space-y-1 text-sm">
      {entries.map((entry, i) => (
        <li key={i} className="flex items-center gap-2">
          <span className={`h-2 w-2 rounded-full ${entry.status === "failed" ? "bg-red-500" : entry.status === "succeeded" ? "bg-emerald-500" : "bg-blue-500"}`} />
          <span className="font-medium">{entry.stage}</span>
          <span className="text-slate-500">{entry.status}</span>
          {entry.duration_ms !== null && <span className="text-slate-400">{entry.duration_ms} ms</span>}
          {entry.error_code && <span className="text-red-700">{entry.error_code}</span>}
        </li>
      ))}
    </ol>
  );
}
