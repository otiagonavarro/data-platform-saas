import { useQuery } from "@tanstack/react-query";
import { BookOpen, Terminal } from "lucide-react";
import { Link } from "react-router-dom";
import { Area, AreaChart, ResponsiveContainer } from "recharts";
import { Card, Empty, PageHeader, Spinner, StatusPill } from "../components/ui";
import { get } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, duration, num } from "../lib/format";
import type { JobRun } from "../lib/types";

interface Summary {
  catalogs: number; tables: number; layers: Record<"bronze" | "silver" | "gold" | "none", number>;
  notebooks: number; jobs: number; dashboards: number; clusters_running: number;
  runs_24h: Record<string, number>; queries_24h: number; quality_failures: number; dbu_7d: number;
  dbu_by_day: { day: string; dbu: number }[]; recent_runs: JobRun[];
  recent_queries: { id: number; sql: string; status: string; duration_ms: number; started_at: string }[];
  recent_notebooks: { id: number; name: string; folder: string; updated_at: string }[];
}

const STRATA = [
  { key: "gold", label: "Ouro", desc: "agregados de negócio", color: "bg-gold" },
  { key: "silver", label: "Prata", desc: "limpo e conformado", color: "bg-silver" },
  { key: "bronze", label: "Bronze", desc: "bruto, como chegou", color: "bg-bronze" },
] as const;

/** O lakehouse como corte geológico: a espessura de cada estrato é o número de tabelas da camada. */
function LakehouseStrata({ s }: { s: Summary }) {
  const max = Math.max(1, s.layers.bronze, s.layers.silver, s.layers.gold);
  return (
    <div className="bg-panel border border-line rounded-lg p-5 sm:p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2 mb-5">
        <h2 className="font-display text-xl font-bold tracking-tight">Estratos do lakehouse</h2>
        <span className="text-xs text-ink-3 tabular">{s.tables} tabelas em {s.catalogs} catálogos{s.layers.none ? ` · ${s.layers.none} sem camada` : ""}</span>
      </div>
      <div className="space-y-2">
        {STRATA.map((layer) => {
          const n = s.layers[layer.key];
          return (
            <Link key={layer.key} to="/catalog" className="group grid grid-cols-[88px_1fr_auto] items-center gap-4">
              <div>
                <div className="text-sm font-medium">{layer.label}</div>
                <div className="text-[11px] text-ink-3">{layer.desc}</div>
              </div>
              <div className="h-7 bg-panel-2 rounded-sm overflow-hidden">
                <div className={`${layer.color} h-full rounded-sm transition-all group-hover:brightness-110`}
                  style={{ width: `${Math.max(4, (n / max) * 100)}%` }} />
              </div>
              <div className="font-mono text-sm tabular w-8 text-right">{n}</div>
            </Link>
          );
        })}
      </div>
    </div>
  );
}

function Stat({ label, value, sub, to, tone }: { label: string; value: React.ReactNode; sub?: React.ReactNode; to: string; tone?: "err" }) {
  return (
    <Link to={to} className="bg-panel border border-line rounded-lg p-4 hover:border-ink-3 transition-colors block">
      <div className="text-xs text-ink-3">{label}</div>
      <div className={`font-display text-[28px] font-bold leading-tight tabular mt-1 ${tone === "err" ? "text-err" : ""}`}>{value}</div>
      {sub && <div className="text-xs text-ink-2 mt-0.5">{sub}</div>}
    </Link>
  );
}

export function HomePage() {
  const { user } = useAuth();
  const { data: s, isLoading } = useQuery({ queryKey: ["home"], queryFn: () => get<Summary>("/api/home"), refetchInterval: 15_000 });
  if (isLoading || !s) return <Spinner />;
  const runs = s.runs_24h;
  return (
    <>
      <PageHeader eyebrow={new Date().toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" })}
        title={`Olá, ${user?.name.split(" ")[0]}`} description="O estado da plataforma agora: camadas de dados, execuções e consumo." />
      <div className="grid gap-4 lg:grid-cols-[1.4fr_1fr]">
        <LakehouseStrata s={s} />
        <div className="grid grid-cols-2 gap-4">
          <Stat label="Runs nas últimas 24 h" value={num((runs.SUCCESS ?? 0) + (runs.FAILED ?? 0) + (runs.RUNNING ?? 0))}
            sub={<><span className="text-ok">{runs.SUCCESS ?? 0} ok</span> · <span className={runs.FAILED ? "text-err" : ""}>{runs.FAILED ?? 0} falhas</span></>} to="/workflows" />
          <Stat label="Expectativas violadas" value={s.quality_failures} sub="últimos 7 dias" to="/quality" tone={s.quality_failures ? "err" : undefined} />
          <Stat label="Consultas em 24 h" value={num(s.queries_24h)} sub={`${s.clusters_running} computes ligados`} to="/history" />
          <Link to="/compute" className="bg-panel border border-line rounded-lg p-4 hover:border-ink-3 transition-colors flex flex-col">
            <div className="text-xs text-ink-3">Consumo · 7 dias</div>
            <div className="font-display text-[28px] font-bold leading-tight tabular mt-1">{num(s.dbu_7d, 1)} <span className="text-sm font-sans font-normal text-ink-3">DBU</span></div>
            <div className="flex-1 min-h-8 -mx-1">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={s.dbu_by_day}><Area dataKey="dbu" stroke="var(--accent)" fill="var(--accent-soft)" strokeWidth={1.5} /></AreaChart>
              </ResponsiveContainer>
            </div>
          </Link>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-3 mt-4">
        <Card title="Execuções recentes" className="lg:col-span-2" padded={false}
          actions={<Link to="/workflows" className="text-xs text-accent hover:underline">Ver workflows</Link>}>
          {s.recent_runs.length === 0 ? <Empty title="Nenhum workflow executado ainda">Crie um workflow e execute-o para ver o histórico aqui.</Empty> : (
            <table className="w-full text-[13px]">
              <tbody>
                {s.recent_runs.map((r) => (
                  <tr key={r.id} className="border-b border-line-2 last:border-0">
                    <td className="px-4 py-2.5"><Link to={`/workflows/${r.job_id}?run=${r.id}`} className="hover:text-accent font-medium">{r.job_name}</Link>
                      <div className="text-[11px] text-ink-3">run #{r.id} · {r.trigger === "schedule" ? "agendado" : r.trigger === "manual" ? `manual por ${r.triggered_by}` : r.trigger}</div></td>
                    <td className="px-4"><StatusPill status={r.status} /></td>
                    <td className="px-4 text-ink-2 tabular text-right">{duration(r.duration_ms)}</td>
                    <td className="px-4 text-ink-3 text-right whitespace-nowrap">{ago(r.started_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <div className="space-y-4">
          <Card title="Notebooks recentes" padded={false}>
            <ul>
              {s.recent_notebooks.map((n) => (
                <li key={n.id}><Link to={`/workspace/${n.id}`} className="flex items-center gap-2.5 px-4 py-2 hover:bg-panel-2 border-b border-line-2 last:border-0">
                  <BookOpen size={14} className="text-ink-3 shrink-0" />
                  <span className="flex-1 min-w-0"><span className="block truncate text-[13px]">{n.name}</span><span className="block text-[11px] text-ink-3 truncate">{n.folder}</span></span>
                  <span className="text-[11px] text-ink-3 whitespace-nowrap">{ago(n.updated_at)}</span>
                </Link></li>
              ))}
            </ul>
          </Card>
          <Card title="Suas últimas consultas" padded={false}>
            {s.recent_queries.length === 0 ? <Empty title="Nenhuma consulta ainda" action={<Link to="/sql" className="text-accent text-sm">Abrir o editor SQL</Link>} /> : (
              <ul>
                {s.recent_queries.map((q) => (
                  <li key={q.id}><Link to={`/sql?history=${q.id}`} className="flex items-center gap-2.5 px-4 py-2 hover:bg-panel-2 border-b border-line-2 last:border-0">
                    <Terminal size={14} className={q.status === "FAILED" ? "text-err shrink-0" : "text-ink-3 shrink-0"} />
                    <span className="flex-1 truncate font-mono text-[12px]">{q.sql.replace(/\s+/g, " ")}</span>
                    <span className="text-[11px] text-ink-3 whitespace-nowrap">{ago(q.started_at)}</span>
                  </Link></li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}
