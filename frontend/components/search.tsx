"use client";

import Link from "next/link";
import { SearchHit } from "@/lib/api";

export interface Filters {
  supplier: string;
  customer: string;
  invoice_number: string;
  date_from: string;
  date_to: string;
  min_total: string;
  max_total: string;
  currency: string;
  review_status: string;
}

export const emptyFilters: Filters = {
  supplier: "", customer: "", invoice_number: "", date_from: "", date_to: "",
  min_total: "", max_total: "", currency: "", review_status: "",
};

export function SearchBar({ q, mode, onChange, onSearch }: {
  q: string;
  mode: string;
  onChange: (q: string, mode: string) => void;
  onSearch: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <input className="input max-w-xl" placeholder="Search invoices, suppliers, page text…"
        value={q} onChange={(e) => onChange(e.target.value, mode)}
        onKeyDown={(e) => e.key === "Enter" && onSearch()} aria-label="Search query" />
      <select className="input w-40" value={mode} onChange={(e) => onChange(q, e.target.value)} aria-label="Search mode">
        <option value="hybrid">Hybrid</option>
        <option value="keyword">Keyword</option>
        <option value="semantic">Semantic</option>
      </select>
      <button className="btn" onClick={onSearch}>Search</button>
    </div>
  );
}

const FILTER_KEYS: { key: keyof Filters; label: string; type?: string }[] = [
  { key: "supplier", label: "Supplier" },
  { key: "customer", label: "Customer" },
  { key: "invoice_number", label: "Invoice number" },
  { key: "date_from", label: "From", type: "date" },
  { key: "date_to", label: "To", type: "date" },
  { key: "min_total", label: "Min total" },
  { key: "max_total", label: "Max total" },
  { key: "currency", label: "Currency" },
];

export function FilterChips({ filters, onChange }: {
  filters: Filters;
  onChange: (filters: Filters) => void;
}) {
  return (
    <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
      {FILTER_KEYS.map(({ key, label, type }) => (
        <label key={key} className="text-xs">
          <span className="label">{label}</span>
          <input className="input" type={type || "text"} value={filters[key]}
            onChange={(e) => onChange({ ...filters, [key]: e.target.value })} />
        </label>
      ))}
      <label className="text-xs">
        <span className="label">Review status</span>
        <select className="input" value={filters.review_status}
          onChange={(e) => onChange({ ...filters, review_status: e.target.value })}>
          <option value="">Any</option>
          <option value="ok">ok</option>
          <option value="needs_review">needs_review</option>
          <option value="corrected">corrected</option>
          <option value="approved">approved</option>
        </select>
      </label>
    </div>
  );
}

export function ResultCard({ hit }: { hit: SearchHit }) {
  return (
    <div className="card space-y-1">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <Link className="font-semibold text-blue-700 hover:underline"
            href={hit.invoice_id ? `/documents/${hit.document_id}?invoice=${hit.invoice_id}` : `/documents/${hit.document_id}`}>
            {hit.invoice_number || hit.filename}
          </Link>
          <span className="ml-2 text-sm text-slate-600">{hit.supplier_name || ""}</span>
        </div>
        <div className="text-sm font-medium">
          {hit.total ? `${hit.total} ${hit.currency || ""}` : ""}
        </div>
      </div>
      <div className="flex flex-wrap gap-1 text-[11px] text-slate-500">
        <span>{hit.invoice_date || "no date"}</span>
        {hit.review_status && <span className="rounded bg-slate-100 px-1">{hit.review_status}</span>}
        {hit.page_no && <span>page {hit.page_no}</span>}
        {hit.matched_by.map((m) => <span key={m} className="rounded bg-blue-50 px-1 text-blue-700">{m}</span>)}
      </div>
      {hit.snippet && (
        <div className="mark-highlight text-xs text-slate-700"
          // Snippet is HTML-escaped by the API; only <mark> tags are re-allowed.
          dangerouslySetInnerHTML={{ __html: hit.snippet }} />
      )}
    </div>
  );
}
