import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { compact, money, num } from "../lib/format";
import type { ResultSet } from "../lib/types";
import { DataGrid } from "./DataGrid";

export type VizType = "table" | "bar" | "line" | "area" | "pie" | "counter";
export interface VizConfig { x?: string; y?: string; format?: "currency" | "number" }

// Paleta categórica derivada dos estratos; a primeira série usa a cor de destaque.
const SERIES = ["var(--accent)", "var(--gold)", "var(--bronze)", "var(--silver)", "#6b8f71", "#5b6f8f"];

export function guessConfig(res: ResultSet): VizConfig {
  const numeric = res.columns.findIndex((c) => /INT|DECIMAL|DOUBLE|FLOAT|NUMERIC/.test(c.type));
  const other = res.columns.findIndex((_, i) => i !== numeric);
  return { x: res.columns[other]?.name, y: res.columns[numeric >= 0 ? numeric : 0]?.name };
}

const axisTick = { fill: "var(--ink-3)", fontSize: 11, fontFamily: "IBM Plex Mono" };

export function Viz({ type, data, config, height = 260 }: { type: VizType; data: ResultSet; config: VizConfig; height?: number }) {
  if (type === "table") return <DataGrid columns={data.columns} rows={data.rows} maxHeight={height + 40} truncated={data.truncated} />;
  const cfg = { ...guessConfig(data), ...Object.fromEntries(Object.entries(config).filter(([, v]) => v)) };
  const xi = data.columns.findIndex((c) => c.name === cfg.x);
  const yi = data.columns.findIndex((c) => c.name === cfg.y);
  const fmtValue = (v: unknown) => (cfg.format === "currency" ? money(v) : num(v, 2));
  if (type === "counter") {
    const v = data.rows[0]?.[yi >= 0 ? yi : 0];
    return (
      <div className="flex flex-col justify-end h-full min-h-[88px]">
        <div className="font-display text-[40px] leading-none font-bold tabular tracking-tight">{fmtValue(v)}</div>
        <div className="text-xs text-ink-3 mt-2 font-mono">{cfg.y}</div>
      </div>
    );
  }
  if (xi < 0 || yi < 0) return <div className="text-sm text-ink-3 p-4">Escolha as colunas dos eixos X e Y.</div>;
  const rows = data.rows.map((r) => ({ x: r[xi] as string, y: Number(r[yi]) }));
  const tooltip = (
    <Tooltip
      contentStyle={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 6, fontSize: 12 }}
      labelStyle={{ color: "var(--ink-2)" }} formatter={(v: number) => [fmtValue(v), cfg.y]} />
  );
  return (
    <ResponsiveContainer width="100%" height={height}>
      {type === "pie" ? (
        <PieChart>
          <Pie data={rows} dataKey="y" nameKey="x" innerRadius="55%" outerRadius="85%" paddingAngle={2} stroke="var(--panel)">
            {rows.map((_, i) => <Cell key={i} fill={SERIES[i % SERIES.length]} />)}
          </Pie>
          {tooltip}
        </PieChart>
      ) : type === "bar" ? (
        <BarChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--line-2)" />
          <XAxis dataKey="x" tick={axisTick} tickLine={false} axisLine={{ stroke: "var(--line)" }} />
          <YAxis tick={axisTick} tickLine={false} axisLine={false} tickFormatter={(v) => compact(v)} width={48} />
          {tooltip}
          <Bar dataKey="y" fill={SERIES[0]} radius={[3, 3, 0, 0]} maxBarSize={48} />
        </BarChart>
      ) : type === "line" ? (
        <LineChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--line-2)" />
          <XAxis dataKey="x" tick={axisTick} tickLine={false} axisLine={{ stroke: "var(--line)" }} minTickGap={24} />
          <YAxis tick={axisTick} tickLine={false} axisLine={false} tickFormatter={(v) => compact(v)} width={48} />
          {tooltip}
          <Line dataKey="y" stroke={SERIES[0]} strokeWidth={2} dot={false} />
        </LineChart>
      ) : (
        <AreaChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <defs>
            <linearGradient id="vizfill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--accent)" stopOpacity={0.28} />
              <stop offset="100%" stopColor="var(--accent)" stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} stroke="var(--line-2)" />
          <XAxis dataKey="x" tick={axisTick} tickLine={false} axisLine={{ stroke: "var(--line)" }} minTickGap={24} />
          <YAxis tick={axisTick} tickLine={false} axisLine={false} tickFormatter={(v) => compact(v)} width={48} />
          {tooltip}
          <Area dataKey="y" stroke={SERIES[0]} strokeWidth={2} fill="url(#vizfill)" />
        </AreaChart>
      )}
    </ResponsiveContainer>
  );
}
