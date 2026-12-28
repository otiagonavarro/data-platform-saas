import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, Play, Save, Sparkles, Square, Table2, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CodeEditor } from "../components/CodeEditor";
import { Viz, type VizConfig, type VizType } from "../components/Viz";
import { Badge, Button, cx, Empty, ErrorBox, Field, Input, Modal, Select, Spinner, Textarea, useToast } from "../components/ui";
import { ApiError, get, post, put, del } from "../lib/api";
import { duration, num } from "../lib/format";
import type { Cluster, ResultSet } from "../lib/types";

const DRAFT_KEY = "lakeforge.sql.draft";
const VIZ_TYPES: { id: VizType; label: string }[] = [
  { id: "table", label: "Tabela" }, { id: "bar", label: "Barras" }, { id: "line", label: "Linha" },
  { id: "area", label: "Área" }, { id: "pie", label: "Pizza" }, { id: "counter", label: "Contador" },
];

function loadDraft() {
  try { return localStorage.getItem(DRAFT_KEY) ?? ""; } catch { return ""; }
}

function Assistant({ sql, error, onUse, onClose }: { sql: string; error: string | null; onUse: (s: string) => void; onClose: () => void }) {
  const { data: status } = useQuery({ queryKey: ["assistant-status"], queryFn: () => get<{ enabled: boolean; model: string; provider_label: string }>("/api/assistant/status") });
  const [prompt, setPrompt] = useState("");
  const ask = useMutation({ mutationFn: (mode: string) => post<{ sql: string; explanation: string }>("/api/assistant/sql", { prompt, mode, sql: mode === "generate" ? null : sql, error }) });
  return (
    <aside className="w-full sm:w-96 shrink-0 border-l border-line bg-panel flex flex-col absolute sm:static inset-0 z-20">
      <header className="flex items-center justify-between px-4 h-11 border-b border-line-2">
        <span className="font-medium text-[13px] inline-flex items-center gap-2"><Sparkles size={14} className="text-accent" /> Assistente de dados</span>
        <button onClick={onClose} aria-label="Fechar assistente" className="text-ink-3 hover:text-ink"><X size={16} /></button>
      </header>
      <div className="p-4 space-y-3 overflow-y-auto flex-1">
        {status && !status.enabled && (
          <div className="rounded-md bg-warn-soft text-warn text-xs p-3">O assistente está desativado nesta instalação. Um administrador pode ativá-lo em Administração → Assistente de IA, escolhendo o provedor do Claude.</div>
        )}
        <Textarea rows={4} value={prompt} onChange={(e) => setPrompt(e.target.value)} className="font-sans text-[13px]"
          placeholder="Ex.: receita por categoria nos últimos 30 dias, só pedidos entregues" />
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" size="sm" disabled={!status?.enabled || !prompt} loading={ask.isPending && ask.variables === "generate"} onClick={() => ask.mutate("generate")}>Gerar SQL</Button>
          <Button size="sm" disabled={!status?.enabled || !error} loading={ask.isPending && ask.variables === "fix"} onClick={() => ask.mutate("fix")}>Corrigir erro</Button>
          <Button size="sm" disabled={!status?.enabled || !sql.trim()} loading={ask.isPending && ask.variables === "explain"} onClick={() => ask.mutate("explain")}>Explicar consulta</Button>
        </div>
        <ErrorBox error={ask.error} />
        {ask.data && (
          <div className="space-y-2">
            <p className="text-[13px] text-ink-2 leading-relaxed">{ask.data.explanation}</p>
            <pre className="bg-panel-2 border border-line rounded p-3 text-xs font-mono whitespace-pre-wrap">{ask.data.sql}</pre>
            <Button size="sm" onClick={() => onUse(ask.data!.sql)}>Usar no editor</Button>
          </div>
        )}
        <p className="text-[11px] text-ink-3">O assistente vê apenas o esquema das tabelas que você pode ler, nunca os dados. {status?.enabled && `${status.provider_label} · ${status.model}.`}</p>
      </div>
    </aside>
  );
}

export function SqlEditorPage() {
  const [params, setParams] = useSearchParams();
  const qc = useQueryClient();
  const toast = useToast();
  const [sql, setSql] = useState<string>(() => loadDraft() || "SELECT *\nFROM demo.gold.daily_revenue\nORDER BY order_date DESC\nLIMIT 100");
  const [saved, setSaved] = useState<{ id: number; name: string; description: string } | null>(null);
  const [clusterId, setClusterId] = useState<number | null>(null);
  const [catalog, setCatalog] = useState("workspace");
  const [result, setResult] = useState<ResultSet | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [view, setView] = useState<"result" | "viz">("result");
  const [viz, setViz] = useState<VizType>("bar");
  const [vizCfg, setVizCfg] = useState<VizConfig>({});
  const [assistant, setAssistant] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveName, setSaveName] = useState("");
  const queryId = useRef<string | null>(null);

  const clusters = useQuery({ queryKey: ["clusters"], queryFn: () => get<Cluster[]>("/api/compute/clusters") });
  const queries = useQuery({ queryKey: ["queries"], queryFn: () => get<any[]>("/api/queries") });
  const columns = useQuery({ queryKey: ["columns"], queryFn: () => get<{ table: string; columns: string[] }[]>("/api/catalog/columns") });
  const schema = useMemo(() => Object.fromEntries((columns.data ?? []).map((t) => [t.table, t.columns])), [columns.data]);
  const catalogs = useMemo(() => [...new Set((columns.data ?? []).map((t) => t.table.split(".")[0]))], [columns.data]);

  useEffect(() => {
    if (clusterId === null && clusters.data?.length) {
      setClusterId((clusters.data.find((c) => c.kind === "sql_warehouse") ?? clusters.data[0]).id);
    }
  }, [clusters.data, clusterId]);

  useEffect(() => {
    try { localStorage.setItem(DRAFT_KEY, sql); } catch { /* sem armazenamento */ }
  }, [sql]);

  useEffect(() => {
    const table = params.get("table");
    const qid = params.get("query");
    const hid = params.get("history");
    if (table) setSql(`SELECT *\nFROM ${table}\nLIMIT 100`);
    if (qid && queries.data) {
      const q = queries.data.find((x) => String(x.id) === qid);
      if (q) { setSql(q.sql); setSaved(q); }
    }
    if (hid) get<any[]>("/api/sql/history?limit=200").then((h) => { const q = h.find((x) => String(x.id) === hid); if (q) setSql(q.sql); });
    if (table || hid) setParams({}, { replace: true });
  }, [params, queries.data, setParams]);

  const run = useCallback(async () => {
    if (running || !sql.trim()) return;
    setRunning(true);
    setError(null);
    queryId.current = crypto.randomUUID();
    try {
      const res = await post<ResultSet>("/api/sql/execute", { sql, cluster_id: clusterId, query_id: queryId.current, catalog });
      setResult(res);
      qc.invalidateQueries({ queryKey: ["catalog-tree"] });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
      setResult(null);
    } finally {
      setRunning(false);
      queryId.current = null;
    }
  }, [running, sql, clusterId, catalog, qc]);

  const cancel = () => queryId.current && post(`/api/sql/cancel/${queryId.current}`);

  const save = useMutation({
    mutationFn: () => saved ? put(`/api/queries/${saved.id}`, { name: saved.name, sql, description: saved.description })
      : post("/api/queries", { name: saveName, sql }),
    onSuccess: (q: any) => { setSaved(q); setSaving(false); qc.invalidateQueries({ queryKey: ["queries"] }); toast("Consulta salva"); },
  });
  const remove = useMutation({ mutationFn: (id: number) => del(`/api/queries/${id}`), onSuccess: () => { qc.invalidateQueries({ queryKey: ["queries"] }); setSaved(null); } });

  const current = clusters.data?.find((c) => c.id === clusterId);

  return (
    <div className="flex h-full relative">
      <aside className="hidden lg:flex w-64 shrink-0 border-r border-line bg-panel flex-col">
        <div className="px-3 h-10 flex items-center text-xs font-semibold text-ink-3 uppercase tracking-wider border-b border-line-2">Consultas salvas</div>
        <ul className="overflow-y-auto max-h-[40%]">
          {(queries.data ?? []).map((q) => (
            <li key={q.id} className={cx("group flex items-center", saved?.id === q.id && "bg-accent-soft")}>
              <button onClick={() => { setSql(q.sql); setSaved(q); }} className="flex-1 text-left px-3 py-1.5 text-[13px] truncate hover:text-accent">{q.name}</button>
              <button onClick={() => remove.mutate(q.id)} className="opacity-0 group-hover:opacity-100 px-2 text-ink-3 hover:text-err" aria-label={`Excluir ${q.name}`}><Trash2 size={12} /></button>
            </li>
          ))}
        </ul>
        <div className="px-3 h-10 flex items-center text-xs font-semibold text-ink-3 uppercase tracking-wider border-y border-line-2 mt-2">Tabelas</div>
        <ul className="overflow-y-auto flex-1 pb-3">
          {(columns.data ?? []).map((t) => (
            <li key={t.table}>
              <button onClick={() => setSql((s) => s + (s.endsWith("\n") || !s ? "" : "\n") + t.table)} title={t.columns.join(", ")}
                className="w-full text-left px-3 py-1 text-[12px] font-mono truncate hover:bg-panel-2 text-ink-2">{t.table}</button>
            </li>
          ))}
        </ul>
      </aside>

      <div className="flex-1 min-w-0 flex flex-col">
        <div className="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-line bg-panel">
          <span className="font-medium text-[13px] mr-2 truncate max-w-48">{saved?.name ?? "Nova consulta"}</span>
          <Button variant="primary" icon={<Play size={13} />} onClick={run} loading={running}>Executar</Button>
          {running && <Button icon={<Square size={12} />} onClick={cancel}>Cancelar</Button>}
          <Button icon={<Save size={13} />} onClick={() => (saved ? save.mutate() : setSaving(true))}>Salvar</Button>
          <span className="text-[11px] text-ink-3 hidden md:inline">⌘/Ctrl + Enter executa</span>
          <div className="flex-1" />
          <Select value={catalog} onChange={(e) => setCatalog(e.target.value)} className="w-auto" aria-label="Catálogo padrão">
            {[...new Set(["workspace", ...catalogs])].map((c) => <option key={c}>{c}</option>)}
          </Select>
          <Select value={clusterId ?? ""} onChange={(e) => setClusterId(Number(e.target.value))} className="w-auto max-w-56" aria-label="Compute">
            {(clusters.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name} · {c.size}</option>)}
          </Select>
          {current && <span className={cx("size-2 rounded-full", current.state === "RUNNING" ? "bg-ok" : current.state === "STARTING" ? "bg-warn animate-pulse" : "bg-line")} title={current.state} />}
          <Button variant={assistant ? "primary" : "secondary"} icon={<Sparkles size={13} />} onClick={() => setAssistant((a) => !a)}>Assistente</Button>
        </div>
        <div className="h-[38%] min-h-40 overflow-auto bg-panel border-b border-line">
          <CodeEditor value={sql} onChange={setSql} language="sql" onRun={run} schema={schema} minHeight="100%" autoFocus />
        </div>
        <div className="flex-1 min-h-0 flex flex-col bg-bg">
          <div className="flex items-center gap-1 px-3 h-10 border-b border-line bg-panel">
            <button onClick={() => setView("result")} className={cx("inline-flex items-center gap-1.5 px-2.5 h-7 rounded text-[13px]", view === "result" ? "bg-panel-2 font-medium" : "text-ink-3")}><Table2 size={13} /> Resultado</button>
            <button onClick={() => setView("viz")} className={cx("inline-flex items-center gap-1.5 px-2.5 h-7 rounded text-[13px]", view === "viz" ? "bg-panel-2 font-medium" : "text-ink-3")}><BarChart3 size={13} /> Visualização</button>
            <div className="flex-1" />
            {result && <span className="text-xs text-ink-3 tabular">{num(result.row_count)} linhas · {duration(result.duration_ms)} · <Badge>{result.statement_type}</Badge></span>}
          </div>
          <div className="flex-1 min-h-0 overflow-auto p-3">
            {running && <Spinner label="Executando consulta…" />}
            {!running && error && <ErrorBox error={error} />}
            {!running && !error && !result && <Empty title="Execute uma consulta">Os resultados aparecem aqui. Use nomes completos como <code className="font-mono">demo.gold.daily_revenue</code>, ou comandos da plataforma como <code className="font-mono">SHOW CATALOGS</code>, <code className="font-mono">DESCRIBE HISTORY</code> e <code className="font-mono">GRANT</code>.</Empty>}
            {!running && result && view === "result" && <Viz type="table" data={result} config={{}} height={380} />}
            {!running && result && view === "viz" && (
              <div className="bg-panel border border-line rounded-lg p-4">
                <div className="flex flex-wrap gap-3 mb-4">
                  <Field label="Tipo"><Select value={viz} onChange={(e) => setViz(e.target.value as VizType)}>{VIZ_TYPES.filter((v) => v.id !== "table").map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}</Select></Field>
                  {viz !== "counter" && <Field label="Eixo X"><Select value={vizCfg.x ?? ""} onChange={(e) => setVizCfg({ ...vizCfg, x: e.target.value })}><option value="">automático</option>{result.columns.map((c) => <option key={c.name}>{c.name}</option>)}</Select></Field>}
                  <Field label="Valor"><Select value={vizCfg.y ?? ""} onChange={(e) => setVizCfg({ ...vizCfg, y: e.target.value })}><option value="">automático</option>{result.columns.map((c) => <option key={c.name}>{c.name}</option>)}</Select></Field>
                </div>
                <Viz type={viz} data={result} config={vizCfg} height={320} />
              </div>
            )}
          </div>
        </div>
      </div>
      {assistant && <Assistant sql={sql} error={error} onUse={(s) => setSql(s)} onClose={() => setAssistant(false)} />}
      <Modal open={saving} onClose={() => setSaving(false)} title="Salvar consulta"
        footer={<><Button onClick={() => setSaving(false)}>Cancelar</Button><Button variant="primary" disabled={!saveName} loading={save.isPending} onClick={() => save.mutate()}>Salvar</Button></>}>
        <Field label="Nome"><Input value={saveName} onChange={(e) => setSaveName(e.target.value)} autoFocus placeholder="Receita por UF" /></Field>
        <ErrorBox error={save.error} />
      </Modal>
    </div>
  );
}
