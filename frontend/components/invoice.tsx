"use client";

import { useEffect, useState } from "react";
import { ApiError, Finding, Invoice, api } from "@/lib/api";
import { ConfidenceMeter } from "./ui";

export const FIELD_LABELS: Record<string, string> = {
  invoice_number: "Invoice number",
  invoice_date: "Invoice date",
  supplier_name: "Supplier",
  customer_name: "Customer",
  subtotal: "Subtotal",
  tax: "Tax",
  total: "Total",
  currency: "Currency",
  discount: "Discount",
  shipping: "Shipping",
};

const AMOUNT_FIELDS = new Set(["subtotal", "tax", "total", "discount", "shipping"]);
const AMOUNT_RE = /^-?\d+(\.\d+)?$/;

export function money(value: string | null, currency: string | null) {
  if (value === null || value === "") return "Not found";
  const number = Number(value);
  if (!Number.isFinite(number)) return value;
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "USD" }).format(number);
  } catch {
    return `${value} ${currency || ""}`;
  }
}

export function EvidenceQuote({ evidence, page, onJump }: {
  evidence: string | null; page: number | null; onJump?: (page: number) => void;
}) {
  if (!evidence) return null;
  return (
    <button type="button" onClick={() => page && onJump?.(page)}
      className="mt-1 block max-w-full truncate rounded bg-yellow-50 px-2 py-1 text-left text-[11px] text-slate-700 hover:bg-yellow-100"
      title={evidence}>
      “{evidence}” {page ? `· page ${page}` : ""}
    </button>
  );
}

export function FieldEditor({ invoice, field, value, onSaved, onJump, autoEdit, onAutoEdit }: {
  invoice: Invoice;
  field: string;
  value: string | null;
  onSaved: (invoice: Invoice) => void;
  onJump?: (page: number) => void;
  autoEdit?: boolean;
  onAutoEdit?: () => void;
}) {
  const meta = invoice.fields?.[field];
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value ?? "");
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState<Invoice | null>(null);
  const [saving, setSaving] = useState(false);

  function start() {
    setDraft(value ?? "");
    setEditing(true);
    setError(null);
    setConflict(null);
  }

  useEffect(() => {
    if (autoEdit) {
      start();
      onAutoEdit?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoEdit]);

  async function save(version = invoice.version) {
    if (AMOUNT_FIELDS.has(field) && draft !== "" && !AMOUNT_RE.test(draft)) {
      setError("Use a decimal string such as -123.45");
      return;
    }
    setSaving(true);
    try {
      const updated = await api.patchInvoice(invoice.id, version, { [field]: draft === "" ? null : draft });
      onSaved(updated);
      setEditing(false);
      setConflict(null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 412) {
        const current = (e.details as { current?: Invoice }).current;
        if (current) setConflict(current);
        setError("Someone else changed this invoice.");
      } else if (e instanceof ApiError && e.status === 422) {
        const fields = (e.details as { fields?: Record<string, string> }).fields || {};
        setError(fields[field] || e.message);
      } else {
        setError(e instanceof Error ? e.message : "Save failed");
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <div data-field={field} className="border-b border-slate-100 py-2 last:border-0">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">{FIELD_LABELS[field] || field}</span>
        <span className="flex items-center gap-2">
          {meta?.source === "user" && <span className="rounded bg-emerald-50 px-1 text-[10px] text-emerald-700">corrected by you</span>}
          {meta && <ConfidenceMeter value={meta.confidence} />}
        </span>
      </div>

      {!editing ? (
        <div className="flex items-start justify-between gap-2">
          <div>
            <div className={value === null ? "text-sm text-slate-400" : "text-sm font-medium"}>
              {value === null ? "Not found" : AMOUNT_FIELDS.has(field) ? money(value, invoice.currency) : value}
            </div>
            <EvidenceQuote evidence={meta?.evidence || null} page={meta?.page || null} onJump={onJump} />
            {meta?.rejected_value && (
              <div className="text-[11px] text-red-600">Rejected model value: {meta.rejected_value}</div>
            )}
          </div>
          <button className="text-xs text-blue-700 hover:underline" onClick={start}>Edit</button>
        </div>
      ) : (
        <div className="space-y-1">
          <input className="input" value={draft} autoFocus
            type={field === "invoice_date" ? "date" : "text"}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === "Enter") save();
              if (e.key === "Escape") setEditing(false);
            }} />
          {error && <p className="text-xs text-red-700">{error}</p>}
          {conflict && (
            <div className="flex gap-2 text-xs">
              <button className="btn-secondary" onClick={() => { onSaved(conflict); setEditing(false); }}>Reload</button>
              <button className="btn-secondary" onClick={() => save(conflict.version)}>Overwrite</button>
            </div>
          )}
          <div className="flex gap-2">
            <button className="btn" onClick={() => save()} disabled={saving}>{saving ? "Saving…" : "Save"}</button>
            <button className="btn-secondary" onClick={() => setEditing(false)}>Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

export function InvoiceList({ invoices, selectedId, onSelect }: {
  invoices: Invoice[];
  selectedId: string | null;
  onSelect: (invoice: Invoice) => void;
}) {
  if (!invoices.length) return <p className="text-sm text-slate-500">No invoices extracted.</p>;
  return (
    <ul className="space-y-1">
      {invoices.map((invoice) => (
        <li key={invoice.id}>
          <button onClick={() => onSelect(invoice)}
            className={`w-full rounded border p-2 text-left text-sm ${selectedId === invoice.id ? "border-blue-400 bg-blue-50" : "border-slate-200 hover:bg-slate-50"}`}>
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium">{invoice.invoice_number || "No number"}</span>
              <span className={`rounded px-1 text-[10px] ${invoice.review_status === "needs_review" ? "bg-amber-100 text-amber-900" : "bg-slate-100 text-slate-600"}`}>
                {invoice.review_status}
              </span>
            </div>
            <div className="text-xs text-slate-500">{invoice.supplier_name || "Unknown supplier"}</div>
            <div className="text-xs text-slate-500">
              {invoice.invoice_date || "No date"} · {money(invoice.total, invoice.currency)}
              {invoice.page_start ? ` · p.${invoice.page_start}` : ""}
            </div>
          </button>
        </li>
      ))}
    </ul>
  );
}

export function LineItemsTable({ invoice }: { invoice: Invoice }) {
  if (!invoice.line_items.length) return <p className="text-sm text-slate-500">No line items extracted.</p>;
  return (
    <table className="w-full text-left text-xs">
      <thead className="text-slate-500">
        <tr><th className="p-1">Description</th><th className="p-1">Qty</th><th className="p-1">Unit</th><th className="p-1">Amount</th></tr>
      </thead>
      <tbody>
        {invoice.line_items.map((line) => (
          <tr key={line.position} className="border-t border-slate-100">
            <td className="p-1">{line.description || "—"}</td>
            <td className="p-1">{line.quantity || "—"}</td>
            <td className="p-1">{line.unit_price || "—"}</td>
            <td className="p-1 font-medium">{line.amount || "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

type DraftLine = { description: string; quantity: string; unit_price: string; amount: string };

const LINE_AMOUNT_FIELDS = ["quantity", "unit_price", "amount"] as const;

function draftsFrom(invoice: Invoice): DraftLine[] {
  return invoice.line_items.map((line) => ({
    description: line.description ?? "",
    quantity: line.quantity ?? "",
    unit_price: line.unit_price ?? "",
    amount: line.amount ?? "",
  }));
}

export function LineItemsEditor({ invoice, onSaved }: {
  invoice: Invoice;
  onSaved: (invoice: Invoice) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [rows, setRows] = useState<DraftLine[]>(() => draftsFrom(invoice));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  function start() {
    setRows(draftsFrom(invoice));
    setError(null);
    setEditing(true);
  }

  function update(index: number, field: keyof DraftLine, value: string) {
    setRows((current) => current.map((row, i) => (i === index ? { ...row, [field]: value } : row)));
  }

  function addRow() {
    setRows((current) => [...current, { description: "", quantity: "", unit_price: "", amount: "" }]);
  }

  function removeRow(index: number) {
    setRows((current) => current.filter((_, i) => i !== index));
  }

  async function save() {
    for (const [index, row] of rows.entries()) {
      for (const field of LINE_AMOUNT_FIELDS) {
        if (row[field] !== "" && !AMOUNT_RE.test(row[field])) {
          setError(`Line ${index + 1} ${field.replace("_", " ")} must be a decimal string.`);
          return;
        }
      }
    }
    setSaving(true);
    setError(null);
    try {
      const line_items = rows
        .map((row) => ({
          description: row.description === "" ? null : row.description,
          quantity: row.quantity === "" ? null : row.quantity,
          unit_price: row.unit_price === "" ? null : row.unit_price,
          amount: row.amount === "" ? null : row.amount,
        }))
        .filter((row) => Object.values(row).some((value) => value !== null));
      const updated = await api.patchInvoice(invoice.id, invoice.version, { line_items });
      onSaved(updated);
      setEditing(false);
    } catch (e) {
      if (e instanceof ApiError && e.status === 412) {
        setError("Someone else changed this invoice. Reload before editing line items.");
      } else if (e instanceof ApiError && e.status === 422) {
        const fields = (e.details as { fields?: Record<string, string> }).fields || {};
        setError(Object.values(fields)[0] || e.message);
      } else {
        setError(e instanceof Error ? e.message : "Could not save line items");
      }
    } finally {
      setSaving(false);
    }
  }

  if (!editing) {
    return (
      <div className="space-y-1">
        <LineItemsTable invoice={invoice} />
        <button className="text-xs text-blue-700 hover:underline" onClick={start}>Edit line items</button>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="text-slate-500">
            <tr><th className="p-1">Description</th><th className="p-1">Qty</th><th className="p-1">Unit</th><th className="p-1">Amount</th><th /></tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={index} className="border-t border-slate-100">
                {(["description", "quantity", "unit_price", "amount"] as const).map((field) => (
                  <td key={field} className="p-1">
                    <input className="input !p-1" value={row[field]} aria-label={`Line ${index + 1} ${field.replace("_", " ")}`}
                      onChange={(e) => update(index, field, e.target.value)} />
                  </td>
                ))}
                <td className="p-1">
                  <button className="text-xs text-red-700 hover:underline" onClick={() => removeRow(index)}
                    aria-label={`Remove line ${index + 1}`}>Remove</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && <p className="text-xs text-slate-500">No line items. Add one below.</p>}
      {error && <p className="text-xs text-red-700">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <button className="btn-secondary" onClick={addRow}>Add line</button>
        <button className="btn" onClick={save} disabled={saving}>{saving ? "Saving…" : "Save line items"}</button>
        <button className="btn-secondary" onClick={() => { setEditing(false); setError(null); }}>Cancel</button>
      </div>
    </div>
  );
}

export function FindingsPanel({ invoice, onChanged, onError }: {
  invoice: Invoice;
  onChanged: (invoice: Invoice) => void;
  onError?: (message: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [ackId, setAckId] = useState<number | null>(null);
  const errors = invoice.findings.filter((f) => f.severity === "error");
  const groups: Record<string, Finding[]> = { error: [], warning: [], info: [] };
  invoice.findings.forEach((f) => groups[f.severity]?.push(f));

  async function acknowledge(finding: Finding) {
    try {
      await api.acknowledgeFinding(invoice.id, finding.id, note);
      const refreshed = await api.getInvoice(invoice.id);
      onChanged(refreshed);
      setAckId(null);
      setNote("");
    } catch (e) {
      onError?.(e instanceof Error ? e.message : "Could not acknowledge");
    }
  }

  async function approve() {
    setBusy(true);
    try {
      onChanged(await api.approveInvoice(invoice.id));
    } catch (e) {
      onError?.(e instanceof Error ? e.message : "Approve failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold">Validation</h3>
        <button className="btn" onClick={approve} disabled={busy || errors.length > 0}
          title={errors.length ? "Fix error-level findings before approving" : "Approve invoice"}>
          Approve
        </button>
      </div>
      {errors.length > 0 && <p className="text-xs text-red-700">Approve is disabled: fix {errors.length} error finding(s).</p>}
      {!invoice.findings.length && <p className="text-sm text-emerald-700">No findings. This invoice looks clean.</p>}
      {(["error", "warning", "info"] as const).map((severity) => groups[severity].length > 0 && (
        <div key={severity}>
          <h4 className={`text-xs font-semibold uppercase ${severity === "error" ? "text-red-700" : severity === "warning" ? "text-amber-700" : "text-slate-500"}`}>
            {severity} ({groups[severity].length})
          </h4>
          <ul className="space-y-1">
            {groups[severity].map((finding) => (
              <li key={finding.id} className="rounded border border-slate-200 p-2 text-xs">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <span className="font-medium">{finding.rule}</span>
                    {finding.field ? ` · ${finding.field}` : ""}
                    <p className="text-slate-600">{finding.message}</p>
                    {Object.keys(finding.context || {}).length > 0 && (
                      <pre className="mt-1 overflow-x-auto rounded bg-slate-50 p-1 text-[10px]">{JSON.stringify(finding.context, null, 2)}</pre>
                    )}
                    {finding.acknowledged_at && <p className="text-emerald-700">Acknowledged</p>}
                  </div>
                  {severity === "warning" && !finding.acknowledged_at && (
                    <button className="btn-secondary whitespace-nowrap" onClick={() => setAckId(finding.id)}>Acknowledge</button>
                  )}
                </div>
                {ackId === finding.id && (
                  <div className="mt-2 flex gap-2">
                    <input className="input" placeholder="Note (why is this acceptable?)" value={note}
                      onChange={(e) => setNote(e.target.value)} />
                    <button className="btn" onClick={() => acknowledge(finding)}>Save</button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
