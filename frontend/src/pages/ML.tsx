import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical } from "lucide-react";
import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge, Card, cx, Empty, PageHeader, Select, Spinner, StatusPill, Tabs } from "../components/ui";
import { get, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, dateTime, num } from "../lib/format";

const STAGE_TONE: Record<string, "ok" | "warn" | "neutral"> = { Production: "ok", Staging: "warn", Archived: "neutral", None: "neutral" };
const STAGE_LABEL: Record<string, string> = { Production: "Produção", Staging: "Homologação", Archived: "Arquivado", None: "Sem estágio" };

function Experiments() {
  const list = useQuery({ queryKey: ["experiments"], queryFn: () => get<any[]>("/api/ml/experiments") });
  const [selected, setSelected] = useState<number | null>(null);
  const expId = selected ?? list.data?.[0]?.id;
  const exp = useQuery({ queryKey: ["experiment", expId], queryFn: () => get<any>(`/api/ml/experiments/${expId}`), enabled: !!expId });
  const metrics = useMemo(() => [...new Set((exp.data?.runs ?? []).flatMap((r: any) => Object.keys(r.metrics)))] as string[], [exp.data]);
  const params = useMemo(() => [...new Set((exp.data?.runs ?? []).flatMap((r: any) => Object.keys(r.params)))] as string[], [exp.data]);
  const [metric, setMetric] = useState<string>("");
  const m = metric || metrics[0];
  if (list.isLoading) return <Spinner />;
  if (!list.data?.length) return <Card><Empty icon={<FlaskConical size={28} />} title="Nenhum experimento">Em um notebook, use <code className="font-mono">lf.start_run("meu-experimento")</code> e <code className="font-mono">lf.log_metric("rmse", 0.42)</code>.</Empty></Card>;
  const runs = exp.data?.runs ?? [];
  return (
    <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
      <Card title="Experimentos" padded={false}>
        <ul>{list.data.map((e) => (
          <li key={e.id}><button onClick={() => setSelected(e.id)} className={cx("w-full text-left px-4 py-2.5 border-b border-line-2 last:border-0 hover:bg-panel-2", expId === e.id && "bg-accent-soft")}>
            <div className="font-medium text-[13px] font-mono">{e.name}</div><div className="text-[11px] text-ink-3">{e.run_count} runs · {ago(e.last_run_at)}</div>
          </button></li>
        ))}</ul>
      </Card>
      <div className="space-y-4 min-w-0">
        {exp.data && <>
          <Card title={<>Comparar runs por <Select value={m} onChange={(e) => setMetric(e.target.value)} className="w-auto inline-block h-7 ml-1">{metrics.map((x) => <option key={x}>{x}</option>)}</Select></>}>
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={[...runs].reverse().map((r: any) => ({ name: r.name, v: r.metrics[m] }))}>
                  <CartesianGrid vertical={false} stroke="var(--line-2)" />
                  <XAxis dataKey="name" tick={{ fill: "var(--ink-3)", fontSize: 11 }} tickLine={false} axisLine={{ stroke: "var(--line)" }} />
                  <YAxis tick={{ fill: "var(--ink-3)", fontSize: 11 }} tickLine={false} axisLine={false} width={48} />
                  <Tooltip contentStyle={{ background: "var(--panel)", border: "1px solid var(--line)", fontSize: 12 }} />
                  <Bar dataKey="v" name={m} fill="var(--accent)" radius={[3, 3, 0, 0]} maxBarSize={40} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>
          <Card title="Runs" padded={false}>
            <div className="overflow-x-auto">
              <table className="w-full text-[13px]">
                <thead className="text-xs text-ink-3"><tr className="border-b border-line-2">
                  <th className="text-left font-medium px-4 py-2">Run</th><th className="text-left font-medium">Status</th>
                  {params.map((p) => <th key={p} className="text-left font-medium px-2 font-mono">{p}</th>)}
                  {metrics.map((x) => <th key={x} className="text-right font-medium px-2 font-mono">{x}</th>)}
                  <th className="text-right font-medium px-4">Início</th>
                </tr></thead>
                <tbody>{runs.map((r: any) => (
                  <tr key={r.id} className="border-b border-line-2 last:border-0">
                    <td className="px-4 py-2 font-medium whitespace-nowrap">{r.name}<div className="text-[11px] text-ink-3 font-normal">{r.user}</div></td>
                    <td><StatusPill status={r.status} /></td>
                    {params.map((p) => <td key={p} className="px-2 font-mono text-[12px] text-ink-2">{r.params[p] ?? "—"}</td>)}
                    {metrics.map((x) => <td key={x} className="px-2 text-right font-mono tabular text-[12px]">{num(r.metrics[x], 3)}</td>)}
                    <td className="px-4 text-right text-ink-3 whitespace-nowrap">{dateTime(r.started_at)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          </Card>
        </>}
      </div>
    </div>
  );
}

function Models() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["models"], queryFn: () => get<any[]>("/api/ml/models") });
  const stage = useMutation({
    mutationFn: ({ mid, version, stage }: { mid: number; version: number; stage: string }) => post(`/api/ml/models/${mid}/versions/${version}/stage`, { stage }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["models"] }),
  });
  if (isLoading) return <Spinner />;
  if (!data?.length) return <Card><Empty title="Nenhum modelo registrado">Registre um modelo a partir de um run promissor para controlar versões e estágios.</Empty></Card>;
  return (
    <div className="space-y-4">
      {data.map((m) => (
        <Card key={m.id} title={<span className="font-mono">{m.name}</span>} actions={<span className="text-xs text-ink-3">{m.owner}</span>} padded={false}>
          <p className="px-4 pt-3 text-sm text-ink-2">{m.description}</p>
          <table className="w-full text-[13px] mt-2">
            <tbody>{[...m.versions].reverse().map((v: any) => (
              <tr key={v.id} className="border-t border-line-2">
                <td className="px-4 py-2 font-mono">v{v.version}</td>
                <td><Badge tone={STAGE_TONE[v.stage]}>{STAGE_LABEL[v.stage]}</Badge></td>
                <td className="text-ink-2">run #{v.run_id ?? "—"}</td>
                <td className="text-ink-3">{dateTime(v.created_at)}</td>
                <td className="px-4 text-right">
                  {user?.role !== "analyst" && (
                    <Select value={v.stage} onChange={(e) => stage.mutate({ mid: m.id, version: v.version, stage: e.target.value })} className="w-auto h-7 text-xs" aria-label="Estágio">
                      {Object.entries(STAGE_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                    </Select>
                  )}
                </td>
              </tr>
            ))}</tbody>
          </table>
        </Card>
      ))}
    </div>
  );
}

export function MLPage() {
  const [tab, setTab] = useState<"exp" | "models">("exp");
  return (
    <>
      <PageHeader title="Experimentos e modelos" description="Acompanhe parâmetros e métricas de cada treino e promova versões de modelo entre homologação e produção." />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "exp", label: "Experimentos" }, { id: "models", label: "Registro de modelos" }]} />
      <div className="pt-4">{tab === "exp" ? <Experiments /> : <Models />}</div>
    </>
  );
}
