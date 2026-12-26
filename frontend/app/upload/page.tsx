"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, uploadFile } from "@/lib/api";
import { ACCEPT, precheckFile } from "@/lib/upload";
import { ErrorBanner, Toast } from "@/components/ui";

type Row = {
  file: File;
  progress: number;
  status: "queued" | "uploading" | "accepted" | "duplicate" | "rejected";
  message?: string;
  documentId?: string;
  duplicateOf?: string;
};

export default function UploadPage() {
  const [rows, setRows] = useState<Row[]>([]);
  const [maxMb, setMaxMb] = useState(200);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [batchId, setBatchId] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.health().then((h) => setMaxMb(h.max_upload_mb)).catch(() => {});
  }, []);

  function addFiles(fileList: FileList | File[]) {
    const next: Row[] = [];
    for (const file of Array.from(fileList)) {
      const rejection = precheckFile(file, maxMb);
      if (rejection) {
        next.push({ file, progress: 0, status: "rejected", message: rejection });
      } else {
        next.push({ file, progress: 0, status: "queued" });
      }
    }
    setRows((prev) => [...prev, ...next]);
    setBatchId(null);
    setError(null);
  }

  async function startUpload() {
    const uploadable = rows.map((row, index) => ({ row, index })).filter(({ row }) => row.status === "queued");
    if (!uploadable.length) return;
    setUploading(true);
    setError(null);
    let batch: string | null = null;

    for (const { row, index } of uploadable) {
      setRows((prev) => prev.map((r, i) => i === index ? { ...r, status: "uploading" } : r));
      try {
        const result = await uploadFile(row.file, (percent) => {
          setRows((prev) => prev.map((r, i) => i === index ? { ...r, progress: percent } : r));
        });
        batch = result.batch_id || batch;
        setRows((prev) => prev.map((r, i) => i === index ? {
          ...r,
          progress: 100,
          status: result.outcome,
          documentId: result.document_id || undefined,
          duplicateOf: result.duplicate_of || undefined,
          message: result.error?.error?.message,
        } : r));
      } catch (e) {
        setRows((prev) => prev.map((r, i) => i === index ? {
          ...r, status: "rejected", message: e instanceof Error ? e.message : "Upload failed",
        } : r));
      }
    }
    setUploading(false);
    setBatchId(batch);
    setToast("Upload finished");
  }

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Upload documents</h1>
      <p className="text-sm text-slate-600">
        PDF, JPG, PNG, TIFF, XLSX, XLS or CSV. Each file is uploaded separately so it gets its own progress bar.
      </p>

      {error && <ErrorBanner message={error} />}

      <div
        className={`rounded-lg border-2 border-dashed p-8 text-center ${dragging ? "border-blue-500 bg-blue-50" : "border-slate-300 bg-white"}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(e.dataTransfer.files); }}
      >
        <p className="font-medium">Drag files here</p>
        <p className="mt-1 text-sm text-slate-500">or</p>
        <button className="btn-secondary mt-2" onClick={() => inputRef.current?.click()}>Choose files</button>
        <input ref={inputRef} type="file" multiple accept={ACCEPT} className="hidden"
          onChange={(e) => e.target.files && addFiles(e.target.files)} />
      </div>

      {rows.length > 0 && (
        <div className="card space-y-2">
          {rows.map((row, index) => (
            <div key={index} className="flex flex-wrap items-center gap-3 border-b border-slate-100 pb-2 text-sm last:border-0">
              <span className="min-w-48 flex-1 truncate font-medium">{row.file.name}</span>
              <span className="text-xs text-slate-500">{(row.file.size / 1024).toFixed(1)} KB</span>
              <span className={`rounded px-2 py-0.5 text-xs ${row.status === "accepted" ? "bg-emerald-100 text-emerald-800" : row.status === "duplicate" ? "bg-amber-100 text-amber-900" : row.status === "rejected" ? "bg-red-100 text-red-800" : "bg-slate-100 text-slate-600"}`}>
                {row.status}
              </span>
              {row.status === "uploading" && (
                <span className="h-2 w-32 overflow-hidden rounded bg-slate-200">
                  <span className="block h-full bg-blue-500" style={{ width: `${row.progress}%` }} />
                </span>
              )}
              {row.documentId && (
                <Link className="text-xs text-blue-700 hover:underline" href={`/documents/${row.documentId}`}>Open</Link>
              )}
              {row.duplicateOf && (
                <Link className="text-xs text-amber-700 hover:underline" href={`/documents/${row.duplicateOf}`}>Duplicate of existing file</Link>
              )}
              {row.message && <span className="text-xs text-red-700">{row.message}</span>}
            </div>
          ))}
          <div className="flex flex-wrap gap-2">
            <button className="btn" onClick={startUpload} disabled={uploading || !rows.some((r) => r.status === "queued")}>
              {uploading ? "Uploading…" : "Upload files"}
            </button>
            {batchId && (
              <Link className="btn-secondary" href={`/documents?batch_id=${batchId}`}>View processing</Link>
            )}
          </div>
        </div>
      )}

      {toast && <Toast message={toast} onClose={() => setToast(null)} />}
    </div>
  );
}
