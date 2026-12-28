import type { ReactNode } from "react";
import { cx } from "./ui";

export interface DagNode { id: string; render: ReactNode; column?: number; highlight?: boolean }
export interface DagEdge { source: string; target: string; tone?: "ok" | "err" | "run" | "muted" }

const W = 220, H = 58, GX = 72, GY = 18, PAD = 16;

/** Layout em camadas (caminho mais longo) — usado no DAG de jobs e no grafo de linhagem. */
export function Dag({ nodes, edges, onSelect, selected, columnLabels }: {
  nodes: DagNode[]; edges: DagEdge[]; onSelect?: (id: string) => void; selected?: string | null; columnLabels?: string[];
}) {
  const depth = new Map<string, number>();
  const incoming = new Map<string, string[]>();
  for (const e of edges) incoming.set(e.target, [...(incoming.get(e.target) ?? []), e.source]);
  const visit = (id: string, stack = new Set<string>()): number => {
    if (depth.has(id)) return depth.get(id)!;
    if (stack.has(id)) return 0;
    stack.add(id);
    const d = Math.max(-1, ...(incoming.get(id) ?? []).map((p) => visit(p, stack))) + 1;
    depth.set(id, d);
    return d;
  };
  nodes.forEach((n) => visit(n.id));
  const colOf = (n: DagNode) => n.column ?? depth.get(n.id) ?? 0;
  const columns = new Map<number, DagNode[]>();
  nodes.forEach((n) => columns.set(colOf(n), [...(columns.get(colOf(n)) ?? []), n]));
  const colKeys = [...columns.keys()].sort((a, b) => a - b);
  const pos = new Map<string, { x: number; y: number }>();
  const maxRows = Math.max(1, ...[...columns.values()].map((c) => c.length));
  const height = PAD * 2 + maxRows * H + (maxRows - 1) * GY + (columnLabels ? 24 : 0);
  colKeys.forEach((c, ci) => {
    const col = columns.get(c)!.sort((a, b) => a.id.localeCompare(b.id));
    const colH = col.length * H + (col.length - 1) * GY;
    const top = (columnLabels ? 24 : 0) + PAD + (height - PAD * 2 - (columnLabels ? 24 : 0) - colH) / 2;
    col.forEach((n, ri) => pos.set(n.id, { x: PAD + ci * (W + GX), y: top + ri * (H + GY) }));
  });
  const width = PAD * 2 + colKeys.length * W + Math.max(0, colKeys.length - 1) * GX;
  const stroke = { ok: "var(--ok)", err: "var(--err)", run: "var(--run)", muted: "var(--line)" };

  return (
    <div className="overflow-auto">
      <div className="relative" style={{ width, height }}>
        {columnLabels && colKeys.map((c, ci) => (
          <div key={c} className="absolute text-[11px] font-medium text-ink-3 uppercase tracking-wider" style={{ left: PAD + ci * (W + GX), top: 6 }}>
            {columnLabels[c] ?? ""}
          </div>
        ))}
        <svg className="absolute inset-0" width={width} height={height} aria-hidden>
          <defs>
            <marker id="dag-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
              <path d="M0,0 L8,4 L0,8 z" fill="var(--ink-3)" />
            </marker>
          </defs>
          {edges.map((e, i) => {
            const a = pos.get(e.source), b = pos.get(e.target);
            if (!a || !b) return null;
            const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x - 2, y2 = b.y + H / 2, mx = (x1 + x2) / 2;
            return <path key={i} d={`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`} fill="none"
              stroke={e.tone ? stroke[e.tone] : "var(--ink-3)"} strokeOpacity={e.tone === "muted" ? 1 : 0.55} strokeWidth={1.5} markerEnd="url(#dag-arrow)" />;
          })}
        </svg>
        {nodes.map((n) => {
          const p = pos.get(n.id)!;
          return (
            <button key={n.id} onClick={() => onSelect?.(n.id)}
              className={cx("absolute text-left rounded-md border bg-panel px-3 py-2 transition-shadow hover:shadow-md overflow-hidden",
                selected === n.id ? "border-accent ring-2 ring-accent/25" : n.highlight ? "border-ink-2" : "border-line")}
              style={{ left: p.x, top: p.y, width: W, height: H }}>
              {n.render}
            </button>
          );
        })}
      </div>
    </div>
  );
}
