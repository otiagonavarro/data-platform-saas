import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Download, Eraser, Loader2, Play, PlayCircle, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import { useParams } from "react-router-dom";
import { CodeEditor } from "../components/CodeEditor";
import { DataGrid } from "../components/DataGrid";
import { Button, cx, ErrorBox, Select, Spinner, useToast } from "../components/ui";
import { getToken, get, patch, post, put } from "../lib/api";
import { duration } from "../lib/format";
import type { Cell, CellOutput, Cluster, Notebook } from "../lib/types";

interface LocalCell extends Omit<Cell, "id" | "position" | "last_run_at"> { key: string; id: number | null; running?: boolean; editing?: boolean }

let seq = 0;
const newKey = () => `c${Date.now()}-${seq++}`;
const toLocal = (c: Cell): LocalCell => ({ ...c, key: newKey() });
const blank = (language: LocalCell["language"]): LocalCell => ({
  key: newKey(), id: null, language, source: "", outputs: [], status: null, exec_count: null, duration_ms: null, editing: true,
});

function Output({ o }: { o: CellOutput }) {
  switch (o.type) {
    case "stream":
      return <pre className="font-mono text-[12.5px] whitespace-pre-wrap text-ink-2">{o.text}</pre>;
    case "text":
      return <pre className="font-mono text-[12.5px] whitespace-pre-wrap">{o.text}</pre>;
    case "markdown":
      return <div className="prose-cell"><Markdown>{o.text ?? ""}</Markdown></div>;
    case "table":
      return <DataGrid columns={o.columns ?? []} rows={o.rows ?? []} maxHeight={340} truncated={o.truncated} />;
    case "error":
      return (
        <div className="rounded-md bg-err-soft border border-err/25 p-3">
          <div className="font-mono text-[12.5px] text-err font-medium">{o.ename}: {o.evalue}</div>
          {o.traceback && <pre className="font-mono text-[11.5px] text-err/80 whitespace-pre-wrap mt-2">{o.traceback}</pre>}
        </div>
      );
  }
}

function AddBar({ onAdd }: { onAdd: (l: LocalCell["language"]) => void }) {
  return (
    <div className="group h-6 flex items-center justify-center relative">
      <div className="absolute inset-x-0 top-1/2 border-t border-dashed border-transparent group-hover:border-line" />
      <div className="relative flex gap-1 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity">
        {(["python", "sql", "markdown"] as const).map((l) => (
          <button key={l} onClick={() => onAdd(l)} className="h-5 px-2 rounded-full bg-panel border border-line text-[11px] text-ink-2 hover:text-accent hover:border-accent inline-flex items-center gap-1">
            <Plus size={10} />{{ python: "Python", sql: "SQL", markdown: "Texto" }[l]}
          </button>
        ))}
      </div>
    </div>
  );
}

export function NotebookPage() {
  const { id } = useParams();
  const qc = useQueryClient();
  const toast = useToast();
  const { data: nb, isLoading, error } = useQuery({ queryKey: ["notebook", id], queryFn: () => get<Notebook>(`/api/notebooks/${id}`) });
  const clusters = useQuery({ queryKey: ["clusters"], queryFn: () => get<Cluster[]>("/api/compute/clusters"), refetchInterval: 5000 });
  const [cells, setCells] = useState<LocalCell[]>([]);
  const [name, setName] = useState("");
  const [saveState, setSaveState] = useState<"saved" | "dirty" | "saving">("saved");
  const cellsRef = useRef(cells);
  cellsRef.current = cells;
  const saveTimer = useRef<ReturnType<typeof setTimeout>>(undefined);

  useEffect(() => {
    if (nb?.cells) {
      setCells(nb.cells.map(toLocal));
      setName(nb.name);
    }
  }, [nb?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = useCallback(async () => {
    clearTimeout(saveTimer.current);
    setSaveState("saving");
    const snapshot = cellsRef.current;
    const res = await put<Notebook>(`/api/notebooks/${id}/cells`, snapshot.map((c) => ({ id: c.id, language: c.language, source: c.source })));
    const idByKey = new Map(snapshot.map((c, i) => [c.key, res.cells![i].id]));
    setCells((cur) => cur.map((c) => (idByKey.has(c.key) ? { ...c, id: idByKey.get(c.key)! } : c)));
    setSaveState("saved");
    return idByKey;
  }, [id]);

  const update = (key: string, changes: Partial<LocalCell>, persist = true) => {
    setCells((cs) => cs.map((c) => (c.key === key ? { ...c, ...changes } : c)));
    if (persist) {
      setSaveState("dirty");
      clearTimeout(saveTimer.current);
      saveTimer.current = setTimeout(() => save().catch((e) => toast(e.message, "err")), 800);
    }
  };

  const structural = (fn: (cs: LocalCell[]) => LocalCell[]) => {
    setCells(fn);
    setSaveState("dirty");
    clearTimeout(saveTimer.current);
    saveTimer.current = setTimeout(() => save().catch((e) => toast(e.message, "err")), 300);
  };

  const runCell = useCallback(async (key: string): Promise<boolean> => {
    const idByKey = await save();
    const cell = cellsRef.current.find((c) => c.key === key);
    const cellId = idByKey.get(key);
    if (!cell || !cellId || !cell.source.trim()) return true;
    setCells((cs) => cs.map((c) => (c.key === key ? { ...c, running: true, editing: c.language === "markdown" ? false : c.editing } : c)));
    try {
      const res = await post<Cell>(`/api/notebooks/${id}/cells/${cellId}/run`, {});
      setCells((cs) => cs.map((c) => (c.key === key ? { ...c, running: false, outputs: res.outputs, status: res.status, exec_count: res.exec_count, duration_ms: res.duration_ms } : c)));
      qc.invalidateQueries({ queryKey: ["clusters"] });
      return res.status !== "error";
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setCells((cs) => cs.map((c) => (c.key === key ? { ...c, running: false, status: "error", outputs: [{ type: "error", ename: "Erro", evalue: msg }] } : c)));
      return false;
    }
  }, [id, save, qc]);

  const runAll = async () => {
    for (const c of cellsRef.current) {
      if (c.language === "markdown") { update(c.key, { editing: false }, false); continue; }
      if (!(await runCell(c.key))) break;
    }
  };

  const restart = async () => {
    await post(`/api/notebooks/${id}/restart`);
    setCells((cs) => cs.map((c) => ({ ...c, outputs: c.language === "markdown" ? c.outputs : [], status: null, exec_count: null })));
    toast("Estado do notebook limpo");
  };

  const attach = async (clusterId: string) => {
    await patch(`/api/notebooks/${id}`, clusterId ? { cluster_id: Number(clusterId) } : { detach: true });
    qc.invalidateQueries({ queryKey: ["notebook", id] });
  };

  const rename = async () => {
    if (name && name !== nb?.name) {
      await patch(`/api/notebooks/${id}`, { name });
      qc.invalidateQueries({ queryKey: ["notebooks"] });
    }
  };

  const exportNb = async () => {
    const res = await fetch(`/api/notebooks/${id}/export`, { headers: { Authorization: `Bearer ${getToken()}` } });
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = `${nb?.name ?? "notebook"}.py`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (isLoading) return <Spinner />;
  if (error || !nb) return <div className="p-6"><ErrorBox error={error} /></div>;
  const cluster = clusters.data?.find((c) => c.id === nb.cluster_id);
  const anyRunning = cells.some((c) => c.running);

  return (
    <div className="h-full flex flex-col">
      <div className="flex flex-wrap items-center gap-2 px-4 py-2 border-b border-line bg-panel">
        <div className="min-w-0 mr-auto">
          <div className="text-[11px] text-ink-3 font-mono truncate">{nb.folder}</div>
          <input value={name} onChange={(e) => setName(e.target.value)} onBlur={rename} aria-label="Nome do notebook"
            className="font-display font-bold text-lg tracking-tight bg-transparent outline-none focus:bg-panel-2 rounded px-1 -mx-1 w-full max-w-md" />
        </div>
        <span className="text-xs text-ink-3 w-20 text-right">{saveState === "saved" ? "Salvo" : saveState === "saving" ? "Salvando…" : "Alterado"}</span>
        <div className="flex items-center gap-1.5">
          <span className={cx("size-2 rounded-full", cluster?.state === "RUNNING" ? "bg-ok" : cluster?.state === "STARTING" ? "bg-warn animate-pulse" : "bg-line")} title={cluster?.state ?? "Sem compute"} />
          <Select value={nb.cluster_id ?? ""} onChange={(e) => attach(e.target.value)} className="w-auto max-w-56" aria-label="Compute do notebook">
            <option value="">Sem compute</option>
            {(clusters.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name} · {c.state === "RUNNING" ? "ligado" : c.state === "STARTING" ? "iniciando" : "desligado"}</option>)}
          </Select>
        </div>
        <Button variant="primary" icon={<PlayCircle size={14} />} onClick={runAll} disabled={anyRunning}>Executar tudo</Button>
        <Button icon={<Eraser size={14} />} onClick={restart} title="Limpa variáveis e saídas">Limpar estado</Button>
        <Button variant="ghost" icon={<Download size={14} />} onClick={exportNb} aria-label="Exportar notebook" />
      </div>
      <div className="flex-1 overflow-y-auto">
        <div className="max-w-5xl mx-auto px-4 sm:px-8 py-6">
          {cluster?.state === "TERMINATED" && (
            <div className="mb-4 text-xs text-ink-2 bg-panel border border-line rounded-md px-3 py-2">O cluster <b>{cluster.name}</b> está desligado e liga automaticamente na primeira execução.</div>
          )}
          <AddBar onAdd={(l) => structural((cs) => [blank(l), ...cs])} />
          {cells.map((c, i) => (
            <div key={c.key}>
              <div className={cx("group relative rounded-lg border bg-panel transition-colors",
                c.running ? "border-run" : c.status === "error" ? "border-err/50" : "border-line focus-within:border-accent/60")}>
                <div className="flex items-center gap-2 px-2 h-8 border-b border-line-2">
                  <button onClick={() => runCell(c.key)} disabled={c.running} aria-label="Executar célula"
                    className="size-6 grid place-items-center rounded hover:bg-panel-2 text-ink-2 hover:text-accent">
                    {c.running ? <Loader2 size={14} className="animate-spin" /> : <Play size={13} />}
                  </button>
                  <span className="font-mono text-[11px] text-ink-3 w-8">[{c.running ? "*" : c.exec_count ?? " "}]</span>
                  <select value={c.language} onChange={(e) => update(c.key, { language: e.target.value as LocalCell["language"], editing: true })}
                    className="text-[11px] bg-transparent text-ink-3 hover:text-ink outline-none" aria-label="Linguagem da célula">
                    <option value="python">Python</option><option value="sql">SQL</option><option value="markdown">Texto</option>
                  </select>
                  <div className="flex-1" />
                  {c.duration_ms !== null && c.language !== "markdown" && <span className="text-[11px] text-ink-3 tabular">{duration(c.duration_ms)}</span>}
                  <div className="flex opacity-0 group-hover:opacity-100 focus-within:opacity-100">
                    <button disabled={i === 0} onClick={() => structural((cs) => { const n = [...cs]; [n[i - 1], n[i]] = [n[i], n[i - 1]]; return n; })} className="p-1 text-ink-3 hover:text-ink disabled:opacity-30" aria-label="Mover para cima"><ArrowUp size={13} /></button>
                    <button disabled={i === cells.length - 1} onClick={() => structural((cs) => { const n = [...cs]; [n[i + 1], n[i]] = [n[i], n[i + 1]]; return n; })} className="p-1 text-ink-3 hover:text-ink disabled:opacity-30" aria-label="Mover para baixo"><ArrowDown size={13} /></button>
                    <button onClick={() => structural((cs) => cs.filter((x) => x.key !== c.key))} className="p-1 text-ink-3 hover:text-err" aria-label="Excluir célula"><Trash2 size={13} /></button>
                  </div>
                </div>
                {c.language === "markdown" && !c.editing && c.source ? (
                  <div className="prose-cell px-4 py-3 cursor-text" onDoubleClick={() => update(c.key, { editing: true }, false)}>
                    <Markdown>{c.source}</Markdown>
                  </div>
                ) : (
                  <div className="py-1">
                    <CodeEditor value={c.source} language={c.language} onChange={(v) => update(c.key, { source: v })} onRun={() => runCell(c.key)}
                      placeholder={c.language === "python" ? "lf.table('demo.gold.daily_revenue')" : c.language === "sql" ? "SELECT * FROM demo.gold.customer_ltv LIMIT 10" : "Escreva em Markdown e pressione Shift+Enter"} />
                  </div>
                )}
                {c.language !== "markdown" && c.outputs.length > 0 && (
                  <div className="border-t border-line-2 px-4 py-3 space-y-2 bg-panel-2/40 rounded-b-lg">
                    {c.outputs.map((o, oi) => <Output key={oi} o={o} />)}
                  </div>
                )}
              </div>
              <AddBar onAdd={(l) => structural((cs) => [...cs.slice(0, i + 1), blank(l), ...cs.slice(i + 1)])} />
            </div>
          ))}
          <div className="text-xs text-ink-3 mt-6 space-y-1">
            <p><b className="text-ink-2">Atalhos:</b> Shift+Enter ou ⌘/Ctrl+Enter executa a célula. Duplo clique em um texto para editar.</p>
            <p><b className="text-ink-2">Helpers:</b> <code className="font-mono">lf.sql()</code>, <code className="font-mono">lf.table()</code>, <code className="font-mono">lf.write_table(df, "cat.schema.tabela")</code>, <code className="font-mono">display(df)</code>, <code className="font-mono">lf.secret("escopo", "chave")</code>, <code className="font-mono">lf.start_run()</code> / <code className="font-mono">lf.log_metric()</code>. Após uma célula SQL, o resultado fica em <code className="font-mono">_sqldf</code>.</p>
          </div>
        </div>
      </div>
    </div>
  );
}
