import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, CalendarClock, FileUp, Pencil, Play, Plus, ShieldCheck, Square, Terminal, Trash2, Workflow } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Dag } from "../components/Dag";
import { Badge, Button, Card, cx, Empty, ErrorBox, Field, Input, Modal, PageHeader, Select, Spinner, StatusPill, Textarea, useToast } from "../components/ui";
import { del, get, post, put } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, dateTime, duration } from "../lib/format";
import type { Cluster, Job, JobRun, JobTask, Notebook } from "../lib/types";

const TASK_ICON = { notebook: <BookOpen size={13} />, sql: <Terminal size={13} />, quality: <ShieldCheck size={13} />, ingest: <FileUp size={13} /> };
const TASK_LABEL = { notebook: "Notebook", sql: "SQL", quality: "Qualidade", ingest: "Ingestão" };
const SQUARE: Record<string, string> = { SUCCESS: "bg-ok", FAILED: "bg-err", RUNNING: "bg-run animate-pulse", PENDING: "bg-line", SKIPPED: "bg-line-2 border border-line", CANCELED: "bg-ink-3" };

function describeCron(cron: string | null) {
  if (!cron) return "Sem agendamento";
  const p = cron.split(" ");
  if (p.length === 5 && p[2] === "*" && p[3] === "*" && p[4] === "*" && /^\d+$/.test(p[0]) && /^\d+$/.test(p[1])) return `Todo dia às ${p[1].padStart(2, "0")}:${p[0].padStart(2, "0")} UTC`;
  if (cron === "0 * * * *") return "A cada hora";
  return `cron ${cron}`;
}

export function WorkflowsPage() {
  const { user } = useAuth();
  const [editing, setEditing] = useState(false);
  const { data: jobs, isLoading } = useQuery({ queryKey: ["jobs"], queryFn: () => get<Job[]>("/api/jobs"), refetchInterval: 5000 });
  const runs = useQuery({ queryKey: ["runs"], queryFn: () => get<JobRun[]>("/api/runs?limit=30"), refetchInterval: 5000 });
  return (
    <>
      <PageHeader title="Workflows" description="Pipelines com dependências entre tarefas, agendamento por cron, retentativas e histórico de execução."
        actions={user?.role !== "analyst" && <Button variant="primary" icon={<Plus size={14} />} onClick={() => setEditing(true)}>Criar workflow</Button>} />
      {isLoading ? <Spinner /> : !jobs?.length ? (
        <Card><Empty icon={<Workflow size={28} />} title="Nenhum workflow" action={<Button variant="primary" onClick={() => setEditing(true)}>Criar workflow</Button>}>Encadeie notebooks, SQL e validações de qualidade em um pipeline agendado.</Empty></Card>
      ) : (
        <Card padded={false}>
          <table className="w-full text-[13px]">
            <thead className="text-xs text-ink-3"><tr className="border-b border-line-2"><th className="text-left font-medium px-4 py-2">Nome</th><th className="text-left font-medium">Tarefas</th><th className="text-left font-medium hidden md:table-cell">Agendamento</th><th className="text-left font-medium">Último run</th><th className="text-right font-medium px-4 hidden sm:table-cell">Próximo</th></tr></thead>
            <tbody>
              {jobs.map((j) => (
                <tr key={j.id} className="border-b border-line-2 last:border-0 hover:bg-panel-2">
                  <td className="px-4 py-3"><Link to={`/workflows/${j.id}`} className="font-medium hover:text-accent">{j.name}</Link><div className="text-xs text-ink-3">{j.owner}</div></td>
                  <td><div className="flex gap-1">{j.tasks.map((t) => <span key={t.key} title={`${t.key} (${TASK_LABEL[t.type]})`} className="text-ink-3">{TASK_ICON[t.type]}</span>)}</div></td>
                  <td className="hidden md:table-cell text-ink-2">{j.schedule_enabled ? describeCron(j.schedule_cron) : <span className="text-ink-3">{j.schedule_cron ? "Pausado" : "Manual"}</span>}</td>
                  <td>{j.last_run ? <span className="inline-flex items-center gap-2"><StatusPill status={j.last_run.status} /><span className="text-xs text-ink-3">{ago(j.last_run.started_at)}</span></span> : <span className="text-ink-3 text-xs">nunca executado</span>}</td>
                  <td className="px-4 text-right text-ink-3 hidden sm:table-cell">{j.schedule_enabled ? ago(j.next_run_at) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      <Card title="Execuções recentes" className="mt-4" padded={false}>
        <table className="w-full text-[13px]">
          <tbody>
            {(runs.data ?? []).map((r) => (
              <tr key={r.id} className="border-b border-line-2 last:border-0">
                <td className="px-4 py-2"><Link to={`/workflows/${r.job_id}?run=${r.id}`} className="hover:text-accent">{r.job_name}</Link> <span className="text-xs text-ink-3">#{r.id}</span></td>
                <td><StatusPill status={r.status} /></td>
                <td className="text-ink-2 hidden sm:table-cell">{r.trigger === "schedule" ? "agendado" : r.triggered_by}</td>
                <td className="text-right tabular text-ink-2">{duration(r.duration_ms)}</td>
                <td className="px-4 text-right text-ink-3">{ago(r.started_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      {editing && <JobEditor onClose={() => setEditing(false)} />}
    </>
  );
}

function RunDetail({ runId, job, onClose }: { runId: number; job: Job; onClose: () => void }) {
  const qc = useQueryClient();
  const { data: run } = useQuery({ queryKey: ["run", runId], queryFn: () => get<JobRun>(`/api/runs/${runId}`),
    refetchInterval: (q) => (q.state.data && ["SUCCESS", "FAILED", "CANCELED"].includes(q.state.data.status) ? false : 1000) });
  const [task, setTask] = useState<string | null>(null);
  const cancel = useMutation({ mutationFn: () => post(`/api/runs/${runId}/cancel`), onSuccess: () => qc.invalidateQueries({ queryKey: ["run", runId] }) });
  if (!run) return <Spinner />;
  const byKey = Object.fromEntries((run.task_runs ?? []).map((t) => [t.task_key, t]));
  const selected = task ? byKey[task] : run.task_runs?.find((t) => t.status === "FAILED") ?? run.task_runs?.[0];
  const tone = (s?: string) => (s === "SUCCESS" ? "ok" : s === "FAILED" ? "err" : s === "RUNNING" ? "run" : "muted") as "ok";
  return (
    <Card title={<span className="inline-flex items-center gap-2">Run #{run.id} <StatusPill status={run.status} /></span>}
      actions={<>
        <span className="text-xs text-ink-3">{dateTime(run.started_at)} · {duration(run.duration_ms)} · {run.trigger === "schedule" ? "agendado" : `por ${run.triggered_by}`}</span>
        {run.status === "RUNNING" && <Button size="sm" icon={<Square size={11} />} onClick={() => cancel.mutate()}>Cancelar</Button>}
        <Button size="sm" variant="ghost" onClick={onClose}>Fechar</Button>
      </>}>
      <Dag selected={selected?.task_key} onSelect={setTask}
        nodes={job.tasks.map((t) => {
          const tr = byKey[t.key];
          return { id: t.key, render: (
            <div>
              <div className="flex items-center justify-between gap-2"><span className="font-mono text-[12px] truncate">{t.key}</span>{tr && <StatusPill status={tr.status} />}</div>
              <div className="text-[11px] text-ink-3 mt-1 inline-flex items-center gap-1">{TASK_ICON[t.type]} {TASK_LABEL[t.type]}{tr?.attempt ? ` · tentativa ${tr.attempt + 1}` : ""}</div>
            </div>
          ) };
        })}
        edges={job.tasks.flatMap((t) => t.depends_on.map((d) => ({ source: d, target: t.key, tone: tone(byKey[d]?.status) })))} />
      {selected && (
        <div className="mt-4">
          <div className="text-xs font-medium text-ink-2 mb-1">Log de <span className="font-mono">{selected.task_key}</span></div>
          {selected.error && <div className="mb-2"><ErrorBox error={selected.error} /></div>}
          <pre className="bg-rail text-rail-ink rounded-md p-3 text-[12px] font-mono whitespace-pre-wrap max-h-80 overflow-auto">{selected.log || "Sem saída ainda."}</pre>
        </div>
      )}
    </Card>
  );
}

export function JobDetailPage() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const { user } = useAuth();
  const [editing, setEditing] = useState(false);
  const { data: job, isLoading, error } = useQuery({ queryKey: ["job", id], queryFn: () => get<Job>(`/api/jobs/${id}`), refetchInterval: 3000 });
  const runId = params.get("run") ? Number(params.get("run")) : null;
  const runNow = useMutation({
    mutationFn: () => post<{ run_id: number }>(`/api/jobs/${id}/run`),
    onSuccess: (r) => { setParams({ run: String(r.run_id) }); qc.invalidateQueries({ queryKey: ["job", id] }); toast(`Run #${r.run_id} iniciado`); },
    onError: (e: Error) => toast(e.message, "err"),
  });
  const remove = useMutation({ mutationFn: () => del(`/api/jobs/${id}`), onSuccess: () => { qc.invalidateQueries({ queryKey: ["jobs"] }); navigate("/workflows"); } });
  if (isLoading) return <Spinner />;
  if (error || !job) return <ErrorBox error={error} />;
  const runs = [...(job.runs ?? [])].slice(0, 20).reverse();
  const canEdit = user?.role !== "analyst";
  return (
    <>
      <PageHeader eyebrow={<Link to="/workflows" className="hover:text-accent">Workflows</Link>} title={job.name} description={job.description}
        actions={canEdit && <>
          <Button variant="ghost" icon={<Trash2 size={14} />} onClick={() => confirm(`Excluir o workflow "${job.name}"?`) && remove.mutate()} aria-label="Excluir" />
          <Button icon={<Pencil size={14} />} onClick={() => setEditing(true)}>Editar</Button>
          <Button variant="primary" icon={<Play size={14} />} loading={runNow.isPending} onClick={() => runNow.mutate()}>Executar agora</Button>
        </>} />
      <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
        <div className="space-y-4 min-w-0">
          {runId ? <RunDetail key={runId} runId={runId} job={job} onClose={() => setParams({})} /> : (
            <Card title="Tarefas">
              <Dag nodes={job.tasks.map((t) => ({ id: t.key, render: (
                <div><div className="font-mono text-[12px] truncate">{t.key}</div>
                  <div className="text-[11px] text-ink-3 mt-1 inline-flex items-center gap-1">{TASK_ICON[t.type]} {TASK_LABEL[t.type]}{t.max_retries ? ` · ${t.max_retries} retentativa(s)` : ""}</div></div>
              ) }))} edges={job.tasks.flatMap((t) => t.depends_on.map((d) => ({ source: d, target: t.key })))} />
            </Card>
          )}
          <Card title="Matriz de execuções" padded>
            {runs.length === 0 ? <Empty title="Ainda não executado">Clique em Executar agora para o primeiro run.</Empty> : (
              <div className="overflow-x-auto">
                <table className="text-[12px]">
                  <thead><tr><th />{runs.map((r) => (
                    <th key={r.id} className="px-0.5 pb-1"><button onClick={() => setParams({ run: String(r.id) })} title={`Run #${r.id} · ${dateTime(r.started_at)}`}
                      className="w-5 rounded-sm bg-panel-2 hover:bg-line flex items-end justify-center" style={{ height: 8 + Math.min(40, (r.duration_ms ?? 0) / 500) }}>
                      <span className={cx("w-full rounded-sm", SQUARE[r.status])} style={{ height: 4 }} />
                    </button></th>
                  ))}</tr></thead>
                  <tbody>{job.tasks.map((t) => (
                    <tr key={t.key}><td className="pr-3 font-mono text-ink-2 whitespace-nowrap py-0.5">{t.key}</td>
                      {runs.map((r) => {
                        const tr = r.task_runs?.find((x) => x.task_key === t.key);
                        return <td key={r.id} className="px-0.5"><button onClick={() => setParams({ run: String(r.id) })} aria-label={`${t.key} no run ${r.id}: ${tr?.status ?? "—"}`}
                          className={cx("size-5 rounded-sm block", tr ? SQUARE[tr.status] : "bg-panel-2", runId === r.id && "ring-2 ring-accent ring-offset-1 ring-offset-panel")} /></td>;
                      })}
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
        <Card title="Detalhes">
          <dl className="space-y-3 text-[13px]">
            <div><dt className="text-xs text-ink-3">Agendamento</dt><dd className="flex items-center gap-1.5"><CalendarClock size={13} className="text-ink-3" />{describeCron(job.schedule_cron)} {job.schedule_cron && !job.schedule_enabled && <Badge tone="warn">pausado</Badge>}</dd></div>
            {job.schedule_enabled && <div><dt className="text-xs text-ink-3">Próxima execução</dt><dd>{dateTime(job.next_run_at)} ({ago(job.next_run_at)})</dd></div>}
            <div><dt className="text-xs text-ink-3">Compute</dt><dd>{job.cluster_id ? `Cluster #${job.cluster_id}` : "Cluster de job (efêmero, criado por run)"}</dd></div>
            <div><dt className="text-xs text-ink-3">Executa como</dt><dd>{job.owner}</dd></div>
            <div><dt className="text-xs text-ink-3">Taxa de sucesso</dt><dd>{job.stats?.success_rate != null ? `${Math.round(job.stats.success_rate * 100)}% de ${job.stats.total_runs} runs` : "—"}</dd></div>
            {Object.keys(job.tags).length > 0 && <div><dt className="text-xs text-ink-3 mb-1">Tags</dt><dd className="flex flex-wrap gap-1">{Object.entries(job.tags).map(([k, v]) => <Badge key={k}>{k}: {v}</Badge>)}</dd></div>}
          </dl>
        </Card>
      </div>
      {editing && <JobEditor job={job} onClose={() => setEditing(false)} />}
    </>
  );
}

const emptyTask = (n: number): JobTask => ({ key: `tarefa_${n}`, type: "sql", notebook_id: null, sql: "", quality_table: null, depends_on: [], max_retries: 0 });

function JobEditor({ job, onClose }: { job?: Job; onClose: () => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const notebooks = useQuery({ queryKey: ["notebooks"], queryFn: () => get<Notebook[]>("/api/notebooks") });
  const clusters = useQuery({ queryKey: ["clusters"], queryFn: () => get<Cluster[]>("/api/compute/clusters") });
  const tables = useQuery({ queryKey: ["columns"], queryFn: () => get<{ table: string }[]>("/api/catalog/columns") });
  const sources = useQuery({ queryKey: ["ingest-sources"], queryFn: () => get<any>("/api/ingest/sources") });
  const [form, setForm] = useState({
    name: job?.name ?? "", description: job?.description ?? "", cluster_id: job?.cluster_id ?? null as number | null,
    schedule_cron: job?.schedule_cron ?? "", schedule_enabled: job?.schedule_enabled ?? false, tags: job?.tags ?? {},
  });
  const [tasks, setTasks] = useState<JobTask[]>(job?.tasks.map(({ id: _id, ...t }) => t as JobTask) ?? [emptyTask(1)]);
  useEffect(() => { if (!form.schedule_cron) setForm((f) => ({ ...f, schedule_enabled: false })); }, [form.schedule_cron]);
  const save = useMutation({
    mutationFn: () => {
      const body = { ...form, schedule_cron: form.schedule_cron || null, tasks };
      return job ? put<Job>(`/api/jobs/${job.id}`, body) : post<Job>("/api/jobs", body);
    },
    onSuccess: (j) => { qc.invalidateQueries({ queryKey: ["jobs"] }); qc.invalidateQueries({ queryKey: ["job", String(j.id)] }); onClose(); if (!job) navigate(`/workflows/${j.id}`); },
  });
  const setTask = (i: number, changes: Partial<JobTask>) => setTasks((ts) => ts.map((t, j) => {
    if (j === i) return { ...t, ...changes };
    if (changes.key && t.depends_on.includes(ts[i].key)) return { ...t, depends_on: t.depends_on.map((d) => (d === ts[i].key ? changes.key! : d)) };
    return t;
  }));
  return (
    <Modal open wide onClose={onClose} title={job ? `Editar ${job.name}` : "Criar workflow"}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" loading={save.isPending} disabled={!form.name || !tasks.length} onClick={() => save.mutate()}>Salvar workflow</Button></>}>
      <div className="grid sm:grid-cols-2 gap-3">
        <Field label="Nome"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} autoFocus /></Field>
        <Field label="Compute"><Select value={form.cluster_id ?? ""} onChange={(e) => setForm({ ...form, cluster_id: e.target.value ? Number(e.target.value) : null })}>
          <option value="">Cluster de job (efêmero)</option>
          {(clusters.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select></Field>
      </div>
      <Field label="Descrição"><Input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
      <div className="grid sm:grid-cols-[1fr_auto] gap-3 items-end">
        <Field label="Agendamento (cron, UTC)" hint="Ex.: 0 6 * * * (diário às 06:00), */15 * * * * (a cada 15 min). Vazio = só manual.">
          <Input value={form.schedule_cron} onChange={(e) => setForm({ ...form, schedule_cron: e.target.value })} className="font-mono" placeholder="0 6 * * *" />
        </Field>
        <label className="flex items-center gap-2 h-8 text-[13px] mb-5"><input type="checkbox" checked={form.schedule_enabled} disabled={!form.schedule_cron} onChange={(e) => setForm({ ...form, schedule_enabled: e.target.checked })} /> Agendamento ativo</label>
      </div>
      <div>
        <div className="flex items-center justify-between mb-2"><span className="text-xs font-medium text-ink-2">Tarefas</span>
          <Button size="sm" icon={<Plus size={12} />} onClick={() => setTasks((ts) => [...ts, { ...emptyTask(ts.length + 1), depends_on: ts.length ? [ts[ts.length - 1].key] : [] }])}>Adicionar tarefa</Button></div>
        <div className="space-y-3">
          {tasks.map((t, i) => (
            <div key={i} className="border border-line rounded-md p-3 bg-panel-2 space-y-2">
              <div className="grid sm:grid-cols-[1fr_140px_100px_auto] gap-2 items-end">
                <Field label="Chave"><Input value={t.key} onChange={(e) => setTask(i, { key: e.target.value.replace(/\s/g, "_") })} className="font-mono" /></Field>
                <Field label="Tipo"><Select value={t.type} onChange={(e) => setTask(i, { type: e.target.value as JobTask["type"] })}><option value="notebook">Notebook</option><option value="sql">SQL</option><option value="quality">Qualidade</option><option value="ingest">Ingestão</option></Select></Field>
                <Field label="Retentativas"><Input type="number" min={0} max={5} value={t.max_retries} onChange={(e) => setTask(i, { max_retries: Number(e.target.value) })} /></Field>
                <Button variant="ghost" icon={<Trash2 size={14} />} aria-label="Remover tarefa" onClick={() => setTasks((ts) => ts.filter((_, j) => j !== i).map((x) => ({ ...x, depends_on: x.depends_on.filter((d) => d !== t.key) })))} />
              </div>
              {t.type === "notebook" && <Field label="Notebook"><Select value={t.notebook_id ?? ""} onChange={(e) => setTask(i, { notebook_id: Number(e.target.value) })}>
                <option value="">Escolha um notebook</option>{(notebooks.data ?? []).map((n) => <option key={n.id} value={n.id}>{n.folder}/{n.name}</option>)}</Select></Field>}
              {t.type === "sql" && <Field label="SQL"><Textarea rows={4} value={t.sql ?? ""} onChange={(e) => setTask(i, { sql: e.target.value })} /></Field>}
              {t.type === "ingest" && (() => {
                const c = t.config ?? { source: "storage", mode: "append" };
                const setC = (patch: Record<string, any>) => setTask(i, { config: { ...c, ...patch } });
                return (
                  <div className="grid sm:grid-cols-2 gap-2">
                    <Field label="Origem"><Select value={c.source === "connection" ? `c${c.connection_id ?? ""}` : `l${c.location_id ?? ""}`}
                      onChange={(e) => { const v = e.target.value; setC(v.startsWith("c") ? { source: "connection", connection_id: Number(v.slice(1)), location_id: null } : { source: "storage", location_id: Number(v.slice(1)), connection_id: null }); }}>
                      <option value="l">Escolha uma origem</option>
                      {(sources.data?.locations ?? []).map((l: any) => <option key={`l${l.id}`} value={`l${l.id}`}>Armazenamento · {l.name}</option>)}
                      {(sources.data?.connections ?? []).map((x: any) => <option key={`c${x.id}`} value={`c${x.id}`}>Banco · {x.name}</option>)}
                    </Select></Field>
                    <Field label={c.source === "connection" ? "Tabela de origem (schema.tabela)" : "Objeto ou padrão"}><Input value={c.object ?? ""} onChange={(e) => setC({ object: e.target.value })} className="font-mono" /></Field>
                    <Field label="Tabela de destino"><Input value={c.target ?? ""} onChange={(e) => setC({ target: e.target.value })} className="font-mono" placeholder="catalogo.bronze.tabela" /></Field>
                    <Field label="Modo"><Select value={c.mode ?? "append"} onChange={(e) => setC({ mode: e.target.value })}><option value="append">Acrescentar</option><option value="overwrite">Substituir</option></Select></Field>
                    {c.source === "connection" && c.mode === "append" && <Field label="Coluna incremental"><Input value={c.incremental_column ?? ""} onChange={(e) => setC({ incremental_column: e.target.value || null })} className="font-mono" placeholder="atualizado_em" /></Field>}
                  </div>
                );
              })()}
              {t.type === "quality" && <Field label="Tabela a validar" hint="Executa todas as expectativas ativas da tabela; falha se alguma de severidade 'falha' for violada.">
                <Select value={t.quality_table ?? ""} onChange={(e) => setTask(i, { quality_table: e.target.value })}><option value="">Escolha uma tabela</option>{(tables.data ?? []).map((x) => <option key={x.table}>{x.table}</option>)}</Select></Field>}
              {tasks.length > 1 && (
                <div className="flex flex-wrap gap-3 text-[12px] items-center"><span className="text-ink-3">Depende de:</span>
                  {tasks.filter((_, j) => j !== i).map((o) => (
                    <label key={o.key} className="inline-flex items-center gap-1 font-mono"><input type="checkbox" checked={t.depends_on.includes(o.key)}
                      onChange={(e) => setTask(i, { depends_on: e.target.checked ? [...t.depends_on, o.key] : t.depends_on.filter((d) => d !== o.key) })} />{o.key}</label>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
      <ErrorBox error={save.error} />
    </Modal>
  );
}
