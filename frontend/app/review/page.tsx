"use client";

import useSWR from "swr";
import { api } from "@/lib/api";
import { ResultCard } from "@/components/search";
import { EmptyState, ErrorBanner, Spinner } from "@/components/ui";

export default function ReviewQueuePage() {
  const { data, error, isLoading } = useSWR(
    "/search?review_status=needs_review:queue",
    () => api.search({ review_status: "needs_review", mode: "keyword", limit: 100 }),
    { refreshInterval: 5000 });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Review queue</h1>
        <p className="text-sm text-slate-600">Invoices flagged by validation, lowest confidence first.</p>
      </div>
      {error && <ErrorBanner message={error instanceof Error ? error.message : "Could not load review queue"} />}
      {isLoading && <Spinner />}
      {!isLoading && !error && !data?.items.length && (
        <EmptyState title="Nothing to review" hint="All current invoices passed validation." />
      )}
      <div className="space-y-2">
        {(data?.items || []).map((hit) => <ResultCard key={hit.invoice_id || `${hit.document_id}-${hit.page_no}`} hit={hit} />)}
      </div>
    </div>
  );
}
