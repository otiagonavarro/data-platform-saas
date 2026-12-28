import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, CheckCircle2, Database, FolderOpen, Globe, HardDrive, Upload } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { DataGrid } from "../components/DataGrid";
import { Strata } from "../components/Strata";
import { Badge, Button, Card, cx, Empty, ErrorBox, Field, Input, PageHeader, Select, Spinner } from "../components/ui";
import { api, get, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { bytes, num } from "../lib/format";
import type { CatalogNode, ResultSet } from "../lib/types";

type Step = 1 | 2 | 3;
type Kind = "file" | "storage" | "connection";
interface Preview { format: string; sample: ResultSet; schema: { name: string; type: string }[] }
interface Sources { locations: { id: number; name: string; type: string; url: string; comment: string }[]; connections: { id: number; name: string; type: string; host: string; database: string; comment: string }[] }

const KINDS: { id: Kind; label: string; desc: string; icon: React.ReactNode }[] = [
  { id: "file", label: "Arquivo", desc: "Envio do computador ou download de uma URL", icon: <Upload size={16} /> },
  { id: "storage", label: "Armazenamento externo", desc: "Buckets e compartilhamentos cadastrados pelo administrador", icon: <HardDrive size={16} /> },
  { id: "connection", label: "Banco de dados", desc: "Tabelas de PostgreSQL ou MySQL de origem", icon: <Database size={16} /> },
];

const slug = (s: string) => s.toLowerCase().replace(/\.[^.]+$/, "").replace(/[^a-z0-9_]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 60);

export function IngestPage() {
  const { user } = useAuth();
  const [params] = useSearchParams();
  const qc = useQueryClient();
  const tree = useQuery({ queryKey: ["catalog-tree"], queryFn: () => get<CatalogNode[]>("/api/catalog/tree") });
  const sources = useQuery({ queryKey: ["ingest-sources"], queryFn: () => get<Sources>("/api/ingest/sources") });
  const volumes = useMemo(() => (tree.data ?? []).flatMap((c) => c.schemas.flatMap((s) => s.volumes.map((v) => `/Volumes/${c.name}/${s.name}/${v}`))), [tree.data]);
  const schemas = useMemo(() => (tree.data ?? []).flatMap((c) => c.schemas.map((s) => ({ full: s.full_name, layer: s.layer }))), [tree.data]);

  const [kind, setKind] = useState<Kind>("file");
  const [step, setStep] = useState<Step>(params.get("path") ? 2 : 1);
  const [path, setPath] = useState<string | null>(params.get("path"));
  const [volume, setVolume] = useState("");
  const [url, setUrl] = useState("");
  const [locationId, setLocationId] = useState<number | null>(null);
  const [connectionId, setConnectionId] = useState<number | null>(null);
  const [object, setObject] = useState("");
  const [prefix, setPrefix] = useState("");
  const [target, setTarget] = useState({ schema: "", name: "", mode: "overwrite", add_metadata: true, incremental_column: "" });
  const [nameTouched, setNameTouched] = useState(false);
  const [schedule, setSchedule] = useState({ open: false, job_name: "", cron: "0 5 * * *" });
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => { if (!volume && volumes.length) setVolume(volumes[0]); }, [volumes, volume]);
  useEffect(() => {
    if (!target.schema && schemas.length) setTarget((t) => ({ ...t, schema: schemas.find((s) => s.layer === "bronze")?.full ?? schemas[0].full }));
  }, [schemas, target.schema]);
  useEffect(() => {
    const base = kind === "file" ? path?.split("/").pop() : object.split("/").filter((p) => p && !p.includes("*")).pop() ?? object.split(".").pop();
    if (!nameTouched) setTarget((t) => ({ ...t, name: base ? slug(base) : "" }));
  }, [kind, path, object, nameTouched]);

  const browse = useQuery({ queryKey: ["browse", locationId, prefix], enabled: kind === "storage" && !!locationId,
    queryFn: () => get<{ location: string; objects: { path: string; size: number | null }[] }>(`/api/ingest/browse?location_id=${locationId}&prefix=${encodeURIComponent(prefix)}`) });
  const tables = useQuery({ queryKey: ["source-tables", connectionId], enabled: kind === "connection" && !!connectionId,
    queryFn: () => get<{ tables: string[] }>(`/api/ingest/tables?connection_id=${connectionId}`) });

  const external = () => ({ source: kind, location_id: locationId, connection_id: connectionId, object });
  const upload = useMutation({
    mutationFn: (file: File) => {
      const [, , cat, sch, vol] = volume.split("/");
      const form = new FormData();
      form.append("file", file);
      return api<{ path: string }>(`/api/catalog/volumes/${cat}/${sch}/${vol}/files`, { method: "POST", form });
    },
    onSuccess: (r) => { setPath(r.path); setStep(2); },
  });
  const download = useMutation({
    mutationFn: () => post<{ path: string }>("/api/ingest/from-url", { url, volume_path: volume }),
    onSuccess: (r) => { setPath(r.path); setStep(2); },
  });
  const preview = useQuery({
    queryKey: ["ingest-preview", kind, path, locationId, connectionId, object], enabled: step >= 2 && (kind === "file" ? !!path : !!object),
    queryFn: () => kind === "file" ? get<Preview>(`/api/ingest/preview?path=${encodeURIComponent(path!)}`) : post<Preview>("/api/ingest/external/preview", external()),
  });
  const fullTarget = `${target.schema}.${target.name}`;
  const load = useMutation({
    mutationFn: () => kind === "file"
      ? post<any>("/api/ingest/load", { path, table: fullTarget, mode: target.mode, add_metadata: target.add_metadata })
      : post<any>("/api/ingest/external/run", { ...external(), target: fullTarget, mode: target.mode, add_metadata: target.add_metadata, incremental_column: target.incremental_column || null }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["catalog-tree"] }),
  });
  const scheduleJob = useMutation({
    mutationFn: () => post<{ job_id: number }>("/api/ingest/external/schedule", { ...external(), target: fullTarget, mode: target.mode,
      add_metadata: target.add_metadata, incremental_column: target.incremental_column || null, job_name: schedule.job_name, cron: schedule.cron }),
  });

  const reset = () => { setNameTouched(false); load.reset(); scheduleJob.reset(); setPath(null); setObject(""); setStep(1); setTarget((t) => ({ ...t, name: "", incremental_column: "" })); };
  const sourceLabel = kind === "file" ? path : kind === "storage" ? `${sources.data?.locations.find((l) => l.id === locationId)?.name}/${object}` : `${sources.data?.connections.find((c) => c.id === connectionId)?.name} · ${object}`;
  const steps = [{ n: 1, label: "Origem" }, { n: 2, label: "Pré-visualização" }, { n: 3, label: "Destino" }];
  const canWrite = user?.role !== "analyst";

  return (
    <>
      <PageHeader title="Ingestão" description="Traga dados de arquivos, buckets e bancos do cliente para tabelas governadas — com linhagem até a origem e, se quiser, como um workflow agendado." />
      <ol className="flex items-center gap-2 mb-5 text-[13px]">
        {steps.map((s, i) => (
          <li key={s.n} className="flex items-center gap-2">
            <button onClick={() => (s.n === 1 || (kind === "file" ? path : object)) && setStep(s.n as Step)} className={cx("inline-flex items-center gap-2", step === s.n ? "text-ink font-medium" : "text-ink-3")}>
              <span className={cx("size-6 rounded-full grid place-items-center text-xs border", step === s.n ? "bg-accent text-accent-ink border-transparent" : step > s.n ? "bg-ok-soft text-ok border-transparent" : "border-line")}>{s.n}</span>{s.label}
            </button>
            {i < steps.length - 1 && <span className="w-8 h-px bg-line" />}
          </li>
        ))}
      </ol>

      {step === 1 && <>
        <div className="grid gap-2 sm:grid-cols-3 mb-4">
          {KINDS.map((k) => (
            <button key={k.id} onClick={() => setKind(k.id)} className={cx("text-left rounded-lg border p-3 transition-colors", kind === k.id ? "border-accent bg-accent-soft" : "border-line bg-panel hover:border-ink-3")}>
              <div className="flex items-center gap-2 text-[13px] font-medium">{k.icon}{k.label}</div>
              <div className="text-xs text-ink-2 mt-1">{k.desc}</div>
            </button>
          ))}
        </div>

        {kind === "file" && (
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Enviar arquivo">
              <Field label="Volume de destino" hint="Arquivos ficam disponíveis em /Volumes para SQL e notebooks.">
                <Select value={volume} onChange={(e) => setVolume(e.target.value)} className="font-mono">{volumes.map((v) => <option key={v}>{v}</option>)}</Select>
              </Field>
              <input ref={fileRef} type="file" accept=".csv,.parquet,.json,.jsonl,.ndjson,.tsv,.txt" hidden onChange={(e) => e.target.files?.[0] && upload.mutate(e.target.files[0])} />
              <button onClick={() => fileRef.current?.click()} onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) upload.mutate(f); }}
                className="mt-4 w-full border-2 border-dashed border-line rounded-lg py-10 flex flex-col items-center gap-2 text-ink-2 hover:border-accent hover:text-accent transition-colors">
                {upload.isPending ? <Spinner label="Enviando…" /> : <><Upload size={22} /><span className="text-sm">Arraste um arquivo ou clique para escolher</span><span className="text-xs text-ink-3">CSV, Parquet, JSON ou NDJSON</span></>}
              </button>
              <div className="mt-3"><ErrorBox error={upload.error} /></div>
            </Card>
            <Card title="Baixar de uma URL">
              <Field label="URL pública (http/https)"><Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://exemplo.com/dados.csv" /></Field>
              <p className="text-xs text-ink-3 mt-2">O servidor baixa o arquivo para <span className="font-mono">{volume || "o volume escolhido"}</span>.</p>
              <Button className="mt-4" icon={<Globe size={14} />} disabled={!url || !volume} loading={download.isPending} onClick={() => download.mutate()}>Baixar para o volume</Button>
              <div className="mt-3"><ErrorBox error={download.error} /></div>
            </Card>
          </div>
        )}

        {kind === "storage" && (
          !sources.data?.locations.length ? <Card><Empty icon={<HardDrive size={26} />} title="Nenhum local externo disponível para você">
            {user?.role === "admin" ? <>Cadastre buckets e compartilhamentos em <Link to="/admin?s=storage" className="text-accent">Administração → Armazenamento</Link>.</> : "Peça a um administrador para cadastrar ou liberar um local."}</Empty></Card> : (
            <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
              <Card title="Local" padded={false}>
                <ul>{sources.data.locations.map((l) => (
                  <li key={l.id}><button onClick={() => { setLocationId(l.id); setPrefix(""); setObject(""); }}
                    className={cx("w-full text-left px-4 py-2.5 border-b border-line-2 last:border-0", locationId === l.id ? "bg-accent-soft" : "hover:bg-panel-2")}>
                    <div className="text-[13px] font-medium">{l.name}</div><div className="font-mono text-[11px] text-ink-3 break-all">{l.url}</div>
                  </button></li>
                ))}</ul>
              </Card>
              <Card title={locationId ? "Objetos" : "Escolha um local"} actions={locationId && <Button size="sm" variant="primary" disabled={!object} onClick={() => setStep(2)}>Continuar</Button>}>
                {locationId && <>
                  <div className="grid sm:grid-cols-2 gap-3 mb-3">
                    <Field label="Filtrar por prefixo"><Input value={prefix} onChange={(e) => setPrefix(e.target.value)} placeholder="vendas/2026/" className="font-mono" /></Field>
                    <Field label="Objeto ou padrão a ingerir" hint="Use * para vários arquivos, ex.: vendas/*.parquet"><Input value={object} onChange={(e) => setObject(e.target.value)} className="font-mono" /></Field>
                  </div>
                  {browse.isLoading ? <Spinner label="Listando objetos…" /> : browse.error ? <ErrorBox error={browse.error} /> : (
                    <ul className="max-h-80 overflow-y-auto border border-line rounded-md">
                      {(browse.data?.objects ?? []).length === 0 && <li className="px-3 py-4 text-sm text-ink-3">Nenhum objeto com esse prefixo.</li>}
                      {(browse.data?.objects ?? []).map((o) => (
                        <li key={o.path}><button onClick={() => setObject(o.path)} className={cx("w-full flex justify-between gap-3 px-3 py-1.5 text-left font-mono text-[12px] border-b border-line-2 last:border-0", object === o.path ? "bg-accent-soft" : "hover:bg-panel-2")}>
                          <span className="truncate inline-flex items-center gap-1.5"><FolderOpen size={12} className="text-ink-3 shrink-0" />{o.path}</span><span className="text-ink-3 shrink-0">{o.size != null ? bytes(o.size) : ""}</span>
                        </button></li>
                      ))}
                    </ul>
                  )}
                </>}
              </Card>
            </div>
          )
        )}

        {kind === "connection" && (
          !sources.data?.connections.length ? <Card><Empty icon={<Database size={26} />} title="Nenhuma conexão de banco disponível para você">
            {user?.role === "admin" ? <>Cadastre bancos de origem em <Link to="/admin?s=connections" className="text-accent">Administração → Conexões</Link>.</> : "Peça a um administrador para cadastrar ou liberar uma conexão."}</Empty></Card> : (
            <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
              <Card title="Conexão" padded={false}>
                <ul>{sources.data.connections.map((c) => (
                  <li key={c.id}><button onClick={() => { setConnectionId(c.id); setObject(""); }}
                    className={cx("w-full text-left px-4 py-2.5 border-b border-line-2 last:border-0", connectionId === c.id ? "bg-accent-soft" : "hover:bg-panel-2")}>
                    <div className="text-[13px] font-medium">{c.name}</div><div className="font-mono text-[11px] text-ink-3">{c.type} · {c.host}/{c.database}</div>
                  </button></li>
                ))}</ul>
              </Card>
              <Card title={connectionId ? "Tabelas" : "Escolha uma conexão"} actions={connectionId && <Button size="sm" variant="primary" disabled={!object} onClick={() => setStep(2)}>Continuar</Button>}>
                {connectionId && (tables.isLoading ? <Spinner label="Conectando…" /> : tables.error ? <ErrorBox error={tables.error} /> : (
                  <ul className="max-h-96 overflow-y-auto border border-line rounded-md">
                    {(tables.data?.tables ?? []).map((t) => (
                      <li key={t}><button onClick={() => setObject(t)} className={cx("w-full text-left px-3 py-1.5 font-mono text-[12px] border-b border-line-2 last:border-0", object === t ? "bg-accent-soft" : "hover:bg-panel-2")}>{t}</button></li>
                    ))}
                  </ul>
                ))}
              </Card>
            </div>
          )
        )}
      </>}

      {step === 2 && (
        <Card title={<span className="font-mono text-[12.5px]">{sourceLabel}</span>} actions={<Button variant="primary" onClick={() => setStep(3)} disabled={!preview.data}>Continuar</Button>}>
          {preview.isLoading ? <Spinner label="Lendo a origem…" /> : preview.error ? <ErrorBox error={preview.error} /> : preview.data && (
            <div className="space-y-4">
              <div className="flex flex-wrap gap-1.5 items-center"><Badge tone="accent">{preview.data.format}</Badge>
                {preview.data.schema.map((c) => <span key={c.name} className="text-[11px] font-mono border border-line rounded px-1.5 py-0.5"><b className="font-medium">{c.name}</b> <span className="text-ink-3">{c.type.toLowerCase()}</span></span>)}
              </div>
              <DataGrid columns={preview.data.sample.columns} rows={preview.data.sample.rows} maxHeight={360} footer={false} />
              <p className="text-xs text-ink-3">Primeiras {preview.data.sample.row_count} linhas. Tipos inferidos automaticamente.</p>
            </div>
          )}
        </Card>
      )}

      {step === 3 && (
        <Card title="Tabela de destino">
          {load.data || scheduleJob.data ? (
            <div className="flex flex-col items-center text-center py-6">
              <CheckCircle2 size={32} className="text-ok" />
              {load.data && <div className="font-medium mt-2">{num(load.data.rows_loaded ?? load.data.row_count)} linhas carregadas em <span className="font-mono">{load.data.table}</span> ({num(load.data.row_count)} no total)</div>}
              {scheduleJob.data && <div className="font-medium mt-2">Workflow de ingestão agendado</div>}
              <div className="flex gap-2 mt-4">
                {load.data && <Link to={`/catalog/${load.data.table}`}><Button variant="primary">Abrir no catálogo</Button></Link>}
                {scheduleJob.data && <Link to={`/workflows/${scheduleJob.data.job_id}`}><Button variant="primary">Abrir o workflow</Button></Link>}
                <Button onClick={reset}>Ingerir outra origem</Button>
              </div>
            </div>
          ) : (
            <div className="space-y-4 max-w-xl">
              <div className="grid grid-cols-2 gap-3">
                <Field label="Schema"><Select value={target.schema} onChange={(e) => setTarget({ ...target, schema: e.target.value })} className="font-mono">
                  {schemas.map((s) => <option key={s.full} value={s.full}>{s.full}</option>)}</Select></Field>
                <Field label="Nome da tabela"><Input value={target.name} onChange={(e) => { setNameTouched(true); setTarget({ ...target, name: e.target.value.toLowerCase() }); }} className="font-mono" /></Field>
              </div>
              <div className="flex items-center gap-2 text-xs text-ink-2"><Strata layer={schemas.find((s) => s.full === target.schema)?.layer ?? null} /> <span className="font-mono">{fullTarget}</span></div>
              <Field label="Modo">
                <div className="flex gap-4 text-[13px]">
                  {[["overwrite", "Substituir a tabela"], ["append", "Acrescentar linhas"]].map(([v, l]) => (
                    <label key={v} className="inline-flex items-center gap-1.5"><input type="radio" checked={target.mode === v} onChange={() => setTarget({ ...target, mode: v })} />{l}</label>
                  ))}
                </div>
              </Field>
              {kind === "connection" && target.mode === "append" && (
                <Field label="Coluna incremental (opcional)" hint="Só traz linhas com valor maior que o máximo já carregado, ex.: atualizado_em ou id.">
                  <Select value={target.incremental_column} onChange={(e) => setTarget({ ...target, incremental_column: e.target.value })}>
                    <option value="">Carga completa</option>{(preview.data?.schema ?? []).map((c) => <option key={c.name}>{c.name}</option>)}
                  </Select>
                </Field>
              )}
              <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={target.add_metadata} onChange={(e) => setTarget({ ...target, add_metadata: e.target.checked })} />
                Adicionar colunas de auditoria (<code className="font-mono text-xs">{kind === "file" ? "_source_file" : "_source"}</code>, <code className="font-mono text-xs">_ingested_at</code>)</label>
              <ErrorBox error={load.error ?? scheduleJob.error} />
              <div className="flex flex-wrap gap-2">
                <Button variant="primary" disabled={!target.name} loading={load.isPending} onClick={() => load.mutate()}>Carregar agora</Button>
                {kind !== "file" && canWrite && <Button icon={<CalendarClock size={14} />} disabled={!target.name} onClick={() => setSchedule({ ...schedule, open: !schedule.open, job_name: schedule.job_name || `Ingestão ${target.name}` })}>Agendar como workflow</Button>}
              </div>
              {schedule.open && (
                <div className="rounded-md border border-line bg-panel-2 p-3 grid sm:grid-cols-[1fr_160px_auto] gap-2 items-end">
                  <Field label="Nome do workflow"><Input value={schedule.job_name} onChange={(e) => setSchedule({ ...schedule, job_name: e.target.value })} /></Field>
                  <Field label="Cron (UTC)"><Input value={schedule.cron} onChange={(e) => setSchedule({ ...schedule, cron: e.target.value })} className="font-mono" /></Field>
                  <Button variant="primary" loading={scheduleJob.isPending} onClick={() => scheduleJob.mutate()}>Criar workflow</Button>
                </div>
              )}
            </div>
          )}
        </Card>
      )}
    </>
  );
}
