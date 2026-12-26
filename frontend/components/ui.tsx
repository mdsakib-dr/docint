"use client";

import { DocumentStatus } from "@/lib/api";

const STATUS_STYLE: Record<string, string> = {
  uploaded: "bg-slate-100 text-slate-700",
  queued: "bg-slate-100 text-slate-700",
  processing: "bg-blue-100 text-blue-800",
  processed: "bg-emerald-100 text-emerald-800",
  needs_review: "bg-amber-100 text-amber-900",
  failed: "bg-red-100 text-red-800",
  reviewed: "bg-emerald-100 text-emerald-900",
};

const STATUS_LABEL: Record<string, string> = {
  uploaded: "Queued",
  queued: "Queued",
  processing: "Processing",
  processed: "Done",
  needs_review: "Needs review",
  failed: "Failed",
  reviewed: "Reviewed",
};

export function StatusBadge({ status, progress, count }: {
  status: DocumentStatus | string;
  progress?: number;
  count?: number;
}) {
  const label = STATUS_LABEL[status] || status;
  const suffix = status === "processing" && progress !== undefined
    ? ` ${Math.round(progress * 100)}%`
    : status === "needs_review" && count ? ` (${count})` : "";
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_STYLE[status] || "bg-slate-100"}`}
      aria-label={`Status: ${label}${suffix}`}>
      <span aria-hidden="true">{status === "failed" ? "!" : status === "reviewed" ? "✓" : "•"}</span>
      {label}{suffix}
    </span>
  );
}

export function ProgressBar({ value, label }: { value: number; label?: string }) {
  const percent = Math.max(0, Math.min(100, Math.round(value * 100)));
  return (
    <div aria-live="polite" className="w-32" role="progressbar" aria-valuenow={percent}
      aria-valuemin={0} aria-valuemax={100} aria-label={label || "Processing progress"}>
      <div className="h-2 overflow-hidden rounded-full bg-slate-200">
        <div className="h-full rounded-full bg-blue-500 transition-all" style={{ width: `${percent}%` }} />
      </div>
      <span className="text-[10px] text-slate-500">{percent}%</span>
    </div>
  );
}

export function ConfidenceMeter({ value }: { value: number }) {
  const percent = Math.round((value || 0) * 100);
  const color = percent >= 90 ? "bg-emerald-500" : percent >= 75 ? "bg-amber-500" : "bg-red-500";
  return (
    <span className="inline-flex items-center gap-1" title={`Confidence ${percent}%`}>
      <span className="h-1.5 w-16 overflow-hidden rounded-full bg-slate-200">
        <span className={`block h-full ${color}`} style={{ width: `${percent}%` }} />
      </span>
      <span className="text-[11px] text-slate-500">{percent}%</span>
    </span>
  );
}

export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-center justify-between rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">
      <span>{message}</span>
      {onRetry && <button className="btn-secondary" onClick={onRetry}>Retry</button>}
    </div>
  );
}

export function EmptyState({ title, hint, action }: { title: string; hint?: string; action?: React.ReactNode }) {
  return (
    <div className="card text-center text-slate-600">
      <p className="font-medium">{title}</p>
      {hint && <p className="mt-1 text-sm">{hint}</p>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

export function Spinner({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 text-sm text-slate-500" role="status">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-slate-700" />
      {label}
    </div>
  );
}

export function Toast({ message, onClose }: { message: string; onClose: () => void }) {
  return (
    <div aria-live="polite" className="fixed bottom-4 right-4 z-50 flex items-center gap-3 rounded-md bg-slate-900 px-4 py-3 text-sm text-white shadow-lg">
      <span>{message}</span>
      <button onClick={onClose} aria-label="Dismiss">×</button>
    </div>
  );
}
