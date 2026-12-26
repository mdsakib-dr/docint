"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useState } from "react";
import useSWR from "swr";
import { api } from "@/lib/api";
import { FilterChips, Filters, ResultCard, SearchBar, emptyFilters } from "@/components/search";
import { EmptyState, ErrorBanner, Spinner, Toast } from "@/components/ui";

function SearchInner() {
  const router = useRouter();
  const params = useSearchParams();
  const [q, setQ] = useState(params.get("q") || "");
  const [mode, setMode] = useState(params.get("mode") || "hybrid");
  const [filters, setFilters] = useState<Filters>(() => {
    const initial: Filters = { ...emptyFilters };
    Object.keys(emptyFilters).forEach((key) => {
      const value = params.get(key);
      if (value) initial[key as keyof Filters] = value;
    });
    return initial;
  });
  const [submitted, setSubmitted] = useState(0);
  const [toast, setToast] = useState<string | null>(null);

  const hasInitialQuery = Boolean(params.get("q")) || Object.values(filters).some(Boolean);
  const key = submitted === 0 && !hasInitialQuery ? null : ["search", q, mode, filters, submitted];

  const { data, error, isLoading, mutate } = useSWR(key, () => {
    const query = new URLSearchParams({ q, mode, limit: "50" });
    Object.entries(filters).forEach(([k, v]) => v && query.set(k, v));
    if (typeof window !== "undefined") router.replace(`/search?${query.toString()}`);
    return api.search(Object.fromEntries(query.entries()));
  });

  const search = useCallback(() => {
    if (!q && !Object.values(filters).some(Boolean)) {
      setToast("Enter a query or a filter");
      return;
    }
    setSubmitted((n) => n + 1);
    mutate();
  }, [q, filters, mutate]);

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Search</h1>
      <div className="card space-y-3">
        <SearchBar q={q} mode={mode} onChange={(nextQ, nextMode) => { setQ(nextQ); setMode(nextMode); }} onSearch={search} />
        <FilterChips filters={filters} onChange={setFilters} />
        <div className="flex gap-2">
          <button className="btn" onClick={search}>Search</button>
          <button className="btn-secondary" onClick={() => { setFilters(emptyFilters); setQ(""); }}>Clear</button>
        </div>
      </div>

      {error && <ErrorBanner message={error instanceof Error ? error.message : "Search failed"} onRetry={() => mutate()} />}
      {isLoading && <Spinner label="Searching…" />}
      {data && data.items.length === 0 && !isLoading && (
        <EmptyState title="No matches" hint="Try fewer filters or a different phrase. Exact numbers are better as filters." />
      )}
      {data && data.items.length > 0 && (
        <p className="text-xs text-slate-500">{data.total} result(s) · mode: {data.mode}</p>
      )}
      <div className="space-y-2">
        {(data?.items || []).map((hit) => <ResultCard key={hit.invoice_id || `${hit.document_id}-${hit.page_no}`} hit={hit} />)}
      </div>
      {toast && <Toast message={toast} onClose={() => setToast(null)} />}
    </div>
  );
}


export default function SearchPage() {
  return <Suspense fallback={<div className="p-4 text-sm text-slate-500">Loading…</div>}><SearchInner /></Suspense>;
}
