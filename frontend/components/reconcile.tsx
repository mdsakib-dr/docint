"use client";

import { ReconItem } from "@/lib/api";

export function ReconDiff({ item }: { item: ReconItem }) {
  return (
    <div className="rounded border border-slate-200 p-2 text-xs">
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <span className={`rounded px-1 font-medium ${item.match_status === "matched" ? "bg-emerald-100 text-emerald-800" : item.match_status === "ambiguous" ? "bg-amber-100 text-amber-900" : "bg-red-100 text-red-800"}`}>
          {item.match_status}
        </span>
        {item.match_method && <span className="text-slate-500">via {item.match_method}</span>}
        {item.score !== null && <span className="text-slate-400">score {item.score.toFixed(3)}</span>}
      </div>
      {item.diffs.length > 0 && (
        <table className="w-full text-left">
          <thead className="text-slate-500"><tr><th className="p-1">Field</th><th className="p-1">Left</th><th className="p-1">Right</th><th className="p-1">Δ</th></tr></thead>
          <tbody>
            {item.diffs.map((diff, i) => (
              <tr key={i} className="border-t border-slate-100">
                <td className="p-1">{diff.field}</td>
                <td className="p-1">{diff.left ?? "—"}</td>
                <td className="p-1">{diff.right ?? "—"}</td>
                <td className="p-1">{diff.delta ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
