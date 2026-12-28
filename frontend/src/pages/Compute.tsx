import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Cpu, Plus, Power, PowerOff } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge, Button, Card, cx, ErrorBox, Field, Input, Modal, PageHeader, Select, Spinner, StatusPill, useToast } from "../components/ui";
import { get, patch, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, dateTime, num } from "../lib/format";
import type { Cluster } from "../lib/types";

const KIND = { all_purpose: "Cluster interativo", sql_warehouse: "SQL warehouse", job: "Cluster de job" };
const SIZES = ["XS", "S", "M", "L", "XL"];
const DBU = { XS: 0.5, S: 1, M: 2, L: 4, XL: 8 } as Record<string, number>;

function hours(s: number) {
  return s < 3600 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;
}

export function ComputePage() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);
  const { data, isLoading } = useQuery({ queryKey: ["clusters"], queryFn: () => get<Cluster[]>("/api/compute/clusters"), refetchInterval: 3000 });
  const usage = useQuery({ queryKey: ["usage"], queryFn: () => get<any>("/api/compute/usage?days=14") });
  const events = useQuery({ queryKey: ["events", selected], queryFn: () => get<any[]>(`/api/compute/clusters/${selected}/events`), enabled: !!selected });
  const action = useMutation({
    mutationFn: ({ id, op }: { id: number; op: "start" | "stop" }) => post(`/api/compute/clusters/${id}/${op}`),
    onSuccess: (_, v) => { qc.invalidateQueries({ queryKey: ["clusters"] }); toast(v.op === "start" ? "Iniciando compute" : "Compute desligado"); },
  });
  const resize = useMutation({
    mutationFn: ({ id, size }: { id: number; size: string }) => patch(`/api/compute/clusters/${id}`, { size }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["clusters"] }),
  });
  const canEdit = user?.role !== "analyst";
  return (
    <>
      <PageHeader title="Compute" description="Clusters interativos para notebooks e SQL warehouses para consultas e dashboards. Desligam sozinhos quando ociosos."
        actions={canEdit && <Button variant="primary" icon={<Plus size={14} />} onClick={() => setCreating(true)}>Criar compute</Button>} />
      {isLoading ? <Spinner /> : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data!.map((c) => (
            <div key={c.id} className={cx("bg-panel border rounded-lg p-4 flex flex-col", selected === c.id ? "border-accent" : "border-line")}>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <button onClick={() => setSelected(c.id)} className="font-medium hover:text-accent text-left truncate block">{c.name}</button>
                  <div className="text-xs text-ink-3">{KIND[c.kind]} · {c.runtime_version}</div>
                </div>
                <StatusPill status={c.state} />
              </div>
              <dl className="grid grid-cols-3 gap-2 my-4 text-[13px]">
                <div><dt className="text-[11px] text-ink-3">Tamanho</dt><dd>
                  {canEdit ? <select value={c.size} onChange={(e) => resize.mutate({ id: c.id, size: e.target.value })} className="bg-transparent font-medium outline-none" aria-label="Tamanho">
                    {SIZES.map((s) => <option key={s}>{s}</option>)}</select> : c.size}
                </dd></div>
                <div><dt className="text-[11px] text-ink-3">DBU/h</dt><dd className="tabular">{c.dbu_per_hour}</dd></div>
                <div><dt className="text-[11px] text-ink-3">Ligado por</dt><dd className="tabular">{hours(c.uptime_seconds)}</dd></div>
                <div><dt className="text-[11px] text-ink-3">Auto-desligar</dt><dd>{c.autoterminate_minutes ? `${c.autoterminate_minutes} min` : "nunca"}</dd></div>
                <div><dt className="text-[11px] text-ink-3">Notebooks</dt><dd className="tabular">{c.attached_notebooks}</dd></div>
                <div><dt className="text-[11px] text-ink-3">Última atividade</dt><dd>{ago(c.last_activity_at)}</dd></div>
              </dl>
              <div className="mt-auto flex gap-2">
                {c.state === "TERMINATED" ? (
                  <Button size="sm" icon={<Power size={12} />} onClick={() => action.mutate({ id: c.id, op: "start" })}>Ligar</Button>
                ) : (
                  <Button size="sm" icon={<PowerOff size={12} />} onClick={() => action.mutate({ id: c.id, op: "stop" })} disabled={c.state === "STARTING"}>Desligar</Button>
                )}
                <Button size="sm" variant="ghost" onClick={() => setSelected(c.id)}>Eventos</Button>
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-[1.4fr_1fr] mt-4">
        <Card title={<>Consumo · 14 dias <span className="text-ink-3 font-normal ml-2 tabular">{num(usage.data?.total_dbu, 1)} DBU</span></>}>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={usage.data?.days ?? []}>
                <CartesianGrid vertical={false} stroke="var(--line-2)" />
                <XAxis dataKey="day" tick={{ fill: "var(--ink-3)", fontSize: 11 }} tickFormatter={(d) => d.slice(5)} tickLine={false} axisLine={{ stroke: "var(--line)" }} />
                <YAxis tick={{ fill: "var(--ink-3)", fontSize: 11 }} tickLine={false} axisLine={false} width={36} />
                <Tooltip contentStyle={{ background: "var(--panel)", border: "1px solid var(--line)", fontSize: 12 }} formatter={(v: number) => [`${v.toFixed(2)} DBU`, "Consumo"]} />
                <Bar dataKey="dbu" fill="var(--accent)" radius={[3, 3, 0, 0]} maxBarSize={32} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <table className="w-full text-[13px] mt-3">
            <tbody>{(usage.data?.clusters ?? []).slice(0, 6).map((c: any) => (
              <tr key={c.cluster_id} className="border-t border-line-2"><td className="py-1.5">{c.name}</td><td><Badge>{c.size}</Badge></td><td className="text-right tabular">{num(c.dbu, 2)} DBU</td></tr>
            ))}</tbody>
          </table>
        </Card>
        <Card title={selected ? `Eventos · ${data?.find((c) => c.id === selected)?.name}` : "Eventos"} padded={false}>
          {!selected ? <div className="p-4 text-sm text-ink-3">Escolha um compute para ver o histórico de eventos.</div> : (
            <ul className="max-h-80 overflow-y-auto">{(events.data ?? []).map((e) => (
              <li key={e.id} className="px-4 py-2 border-b border-line-2 last:border-0 text-[13px]">
                <div className="flex justify-between"><Badge tone={e.type === "RUNNING" ? "ok" : e.type === "TERMINATED" ? "neutral" : "accent"}>{e.type}</Badge><span className="text-xs text-ink-3">{dateTime(e.ts)}</span></div>
                <div className="text-ink-2 text-xs mt-1">{e.message}</div>
              </li>
            ))}</ul>
          )}
        </Card>
      </div>
      {creating && <CreateCompute onClose={() => setCreating(false)} />}
    </>
  );
}

function CreateCompute({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({ name: "", kind: "all_purpose", size: "S", autoterminate_minutes: 60 });
  const m = useMutation({ mutationFn: () => post("/api/compute/clusters", form), onSuccess: () => { qc.invalidateQueries({ queryKey: ["clusters"] }); onClose(); } });
  return (
    <Modal open onClose={onClose} title="Criar compute"
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" icon={<Cpu size={14} />} disabled={!form.name} loading={m.isPending} onClick={() => m.mutate()}>Criar e ligar</Button></>}>
      <Field label="Nome"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} autoFocus placeholder="Cluster do time de dados" /></Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Tipo"><Select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}><option value="all_purpose">Cluster interativo</option><option value="sql_warehouse">SQL warehouse</option></Select></Field>
        <Field label="Tamanho" hint={`${DBU[form.size]} DBU por hora ligado`}><Select value={form.size} onChange={(e) => setForm({ ...form, size: e.target.value })}>{SIZES.map((s) => <option key={s}>{s}</option>)}</Select></Field>
      </div>
      <Field label="Desligar após inatividade (minutos)" hint="0 mantém ligado até alguém desligar."><Input type="number" min={0} value={form.autoterminate_minutes} onChange={(e) => setForm({ ...form, autoterminate_minutes: Number(e.target.value) })} /></Field>
      <ErrorBox error={m.error} />
    </Modal>
  );
}
