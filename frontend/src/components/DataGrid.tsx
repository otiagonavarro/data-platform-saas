import { ArrowDown, ArrowUp, Download } from "lucide-react";
import { useMemo, useState } from "react";
import { cellText } from "../lib/format";
import type { Column } from "../lib/types";
import { cx } from "./ui";

const NUMERIC = /INT|DECIMAL|DOUBLE|FLOAT|REAL|NUMERIC|HUGEINT|int|float/;

export function DataGrid({ columns, rows, maxHeight = 420, footer = true, truncated }: {
  columns: Column[]; rows: unknown[][]; maxHeight?: number | string; footer?: boolean; truncated?: boolean;
}) {
  const [sort, setSort] = useState<{ i: number; dir: 1 | -1 } | null>(null);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    return [...rows].sort((a, b) => {
      const x = a[sort.i], y = b[sort.i];
      if (x === y) return 0;
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      return (x < y ? -1 : 1) * sort.dir;
    });
  }, [rows, sort]);

  const exportCsv = () => {
    const esc = (v: unknown) => {
      const s = v === null || v === undefined ? "" : cellText(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const csv = [columns.map((c) => esc(c.name)).join(","), ...rows.map((r) => r.map(esc).join(","))].join("\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "resultado.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  if (!columns.length) return <div className="text-ink-3 text-sm p-4">A instrução foi executada e não retornou linhas.</div>;
  return (
    <div className="flex flex-col min-h-0">
      <div className="overflow-auto border border-line rounded-md bg-panel" style={{ maxHeight }}>
        <table className="w-full text-[12.5px] border-collapse">
          <thead className="sticky top-0 z-10 bg-panel-2">
            <tr>
              <th className="w-10 text-right px-2 py-1.5 text-ink-3 font-normal border-b border-line font-mono text-[11px]">#</th>
              {columns.map((c, i) => (
                <th key={i} className="text-left px-3 py-1.5 border-b border-line font-medium whitespace-nowrap">
                  <button className="inline-flex items-center gap-1 hover:text-accent" onClick={() => setSort((s) => (s?.i === i ? (s.dir === 1 ? { i, dir: -1 } : null) : { i, dir: 1 }))}>
                    {c.name}
                    {sort?.i === i && (sort.dir === 1 ? <ArrowUp size={12} /> : <ArrowDown size={12} />)}
                  </button>
                  <div className="text-[10px] text-ink-3 font-mono font-normal">{c.type.toLowerCase()}</div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sorted.map((r, ri) => (
              <tr key={ri} className="hover:bg-panel-2/70">
                <td className="text-right px-2 py-1 text-ink-3 font-mono text-[11px] border-b border-line-2">{ri + 1}</td>
                {r.map((v, ci) => (
                  <td key={ci} className={cx("px-3 py-1 border-b border-line-2 whitespace-nowrap max-w-[420px] truncate font-mono tabular",
                    NUMERIC.test(columns[ci]?.type ?? "") && "text-right", (v === null || v === undefined) && "text-ink-3 italic")}
                    title={cellText(v)}>
                    {cellText(v)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {footer && (
        <div className="flex items-center justify-between text-xs text-ink-3 pt-2">
          <span className="tabular">{rows.length.toLocaleString("pt-BR")} linhas{truncated && " (resultado truncado)"}</span>
          <button onClick={exportCsv} className="inline-flex items-center gap-1 hover:text-ink"><Download size={12} /> CSV</button>
        </div>
      )}
    </div>
  );
}
