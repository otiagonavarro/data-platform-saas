import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Database, Eye, FileText, Folder, FolderOpen, Pencil, Plus, Search, Table2, Trash2, Upload } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { DataGrid } from "../components/DataGrid";
import { Dag } from "../components/Dag";
import { LayerTag, LAYER_LABEL, Strata } from "../components/Strata";
import { Badge, Button, Card, cx, Empty, ErrorBox, Field, Input, Modal, PageHeader, Select, Spinner, Tabs, Textarea, useToast } from "../components/ui";
import { api, del, get, patch, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, bytes, dateTime, num } from "../lib/format";
import type { CatalogNode, Layer, ResultSet } from "../lib/types";

function useTree() {
  return useQuery({ queryKey: ["catalog-tree"], queryFn: () => get<CatalogNode[]>("/api/catalog/tree") });
}

function Tree({ tree, current }: { tree: CatalogNode[]; current: string }) {
  const [open, setOpen] = useState<Record<string, boolean>>(() => ({ demo: true, "demo.gold": true }));
  const [filter, setFilter] = useState("");
  const toggle = (k: string) => setOpen((o) => ({ ...o, [k]: !(o[k] ?? false) }));
  const f = filter.toLowerCase();
  return (
    <div className="flex flex-col h-full">
      <div className="p-2 border-b border-line-2">
        <div className="relative">
          <Search size={13} className="absolute left-2 top-2.5 text-ink-3" />
          <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filtrar tabelas" className="pl-7" />
        </div>
      </div>
      <div className="flex-1 overflow-y-auto py-1 text-[13px]">
        {tree.map((cat) => {
          const catOpen = f ? true : open[cat.name];
          return (
            <div key={cat.name}>
              <div className={cx("flex items-center gap-1 h-7 px-2 hover:bg-panel-2", current === cat.name && "bg-accent-soft")}>
                <button onClick={() => toggle(cat.name)} className="text-ink-3" aria-label="Expandir">{catOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button>
                <Link to={`/catalog/${cat.name}`} className="flex items-center gap-1.5 flex-1 truncate"><Database size={13} className="text-ink-3" />{cat.name}</Link>
              </div>
              {catOpen && cat.schemas.map((sch) => {
                const tables = sch.tables.filter((t) => !f || t.full_name.includes(f));
                if (f && !tables.length) return null;
                const schOpen = f ? true : open[sch.full_name];
                return (
                  <div key={sch.full_name}>
                    <div className={cx("flex items-center gap-1 h-7 pl-6 pr-2 hover:bg-panel-2", current === sch.full_name && "bg-accent-soft")}>
                      <button onClick={() => toggle(sch.full_name)} className="text-ink-3" aria-label="Expandir">{schOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button>
                      <Link to={`/catalog/${sch.full_name}`} className="flex items-center gap-1.5 flex-1 truncate">
                        {schOpen ? <FolderOpen size={13} className="text-ink-3" /> : <Folder size={13} className="text-ink-3" />}{sch.name}
                      </Link>
                      {sch.layer && <Strata layer={sch.layer} />}
                    </div>
                    {schOpen && tables.map((t) => (
                      <Link key={t.full_name} to={`/catalog/${t.full_name}`}
                        className={cx("flex items-center gap-2 h-7 pl-[52px] pr-2 hover:bg-panel-2 truncate", current === t.full_name && "bg-accent-soft font-medium")}>
                        {t.type === "VIEW" ? <Eye size={13} className="text-ink-3 shrink-0" /> : <Table2 size={13} className="text-ink-3 shrink-0" />}
                        <span className="truncate flex-1">{t.name}</span>
                        <Strata layer={t.layer} />
                      </Link>
                    ))}
                    {schOpen && !f && sch.volumes.map((v) => (
                      <Link key={v} to={`/catalog/volume/${sch.full_name}.${v}`}
                        className={cx("flex items-center gap-2 h-7 pl-[52px] pr-2 hover:bg-panel-2 truncate text-ink-2", current === `volume/${sch.full_name}.${v}` && "bg-accent-soft")}>
                        <FileText size={13} className="text-ink-3 shrink-0" /><span className="truncate">{v}</span><span className="text-[10px] text-ink-3 ml-auto">volume</span>
                      </Link>
                    ))}
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ visão geral / catálogo / schema

function CreateModal({ kind, catalog, schema, open, onClose }: { kind: "catalog" | "schema" | "volume"; catalog?: string; schema?: string; open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [comment, setComment] = useState("");
  const [location, setLocation] = useState("");
  const locations = useQuery({ queryKey: ["managed-locations"], queryFn: () => get<{ name: string; url: string; is_default: boolean }[]>("/api/catalog/managed-locations"), enabled: open && kind === "catalog" });
  const m = useMutation({
    mutationFn: () => kind === "catalog" ? post("/api/catalog/catalogs", { name, comment, location: location || null })
      : kind === "schema" ? post("/api/catalog/schemas", { catalog, name, comment })
      : post("/api/catalog/volumes", { catalog, schema_name: schema, name, comment }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["catalog-tree"] }); toast(`${{ catalog: "Catálogo", schema: "Schema", volume: "Volume" }[kind]} ${name} criado`); setName(""); setComment(""); onClose(); },
  });
  const title = { catalog: "Criar catálogo", schema: `Criar schema em ${catalog}`, volume: `Criar volume em ${catalog}.${schema}` }[kind];
  return (
    <Modal open={open} onClose={onClose} title={title}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" loading={m.isPending} disabled={!name} onClick={() => m.mutate()}>Criar</Button></>}>
      <Field label="Nome" hint="Letras minúsculas, números e _. Use bronze, silver ou gold no nome do schema para marcar a camada.">
        <Input value={name} onChange={(e) => setName(e.target.value.toLowerCase())} autoFocus placeholder={kind === "schema" ? "silver" : kind === "volume" ? "landing" : "financeiro"} />
      </Field>
      <Field label="Descrição"><Input value={comment} onChange={(e) => setComment(e.target.value)} /></Field>
      {kind === "catalog" && (locations.data?.length ?? 0) > 1 && (
        <Field label="Armazenamento gerenciado" hint="Disco onde o arquivo do catálogo vai ficar.">
          <Select value={location} onChange={(e) => setLocation(e.target.value)}>
            {locations.data!.map((l) => <option key={l.name} value={l.is_default ? "" : l.name}>{l.name} · {l.url}{l.is_default ? " (padrão)" : ""}</option>)}
          </Select>
        </Field>
      )}
      <ErrorBox error={m.error} />
    </Modal>
  );
}

function Overview({ tree }: { tree: CatalogNode[] }) {
  const { user } = useAuth();
  const [creating, setCreating] = useState(false);
  return (
    <div className="p-6">
      <PageHeader title="Catálogo" description="Todos os dados governados do workspace, no formato catálogo.schema.tabela."
        actions={user?.role !== "analyst" && <Button variant="primary" icon={<Plus size={14} />} onClick={() => setCreating(true)}>Criar catálogo</Button>} />
      <div className="grid gap-3 sm:grid-cols-2">
        {tree.map((c) => {
          const tables = c.schemas.reduce((n, s) => n + s.tables.length, 0);
          return (
            <Link key={c.name} to={`/catalog/${c.name}`} className="bg-panel border border-line rounded-lg p-4 hover:border-ink-3">
              <div className="flex items-center gap-2 font-medium"><Database size={15} className="text-accent" />{c.name}</div>
              <p className="text-sm text-ink-2 mt-1 min-h-5">{c.comment || "Sem descrição"}</p>
              <div className="text-xs text-ink-3 mt-3 tabular">{c.schemas.length} schemas · {tables} tabelas · dono {c.owner ?? "—"}</div>
            </Link>
          );
        })}
      </div>
      <CreateModal kind="catalog" open={creating} onClose={() => setCreating(false)} />
    </div>
  );
}

function CatalogView({ catalog }: { catalog: CatalogNode }) {
  const { user } = useAuth();
  const [creating, setCreating] = useState(false);
  return (
    <div className="p-6">
      <PageHeader eyebrow="Catálogo" title={catalog.name} description={catalog.comment || undefined}
        actions={user?.role !== "analyst" && <Button icon={<Plus size={14} />} onClick={() => setCreating(true)}>Criar schema</Button>} />
      <Card title="Schemas" padded={false}>
        <table className="w-full text-[13px]">
          <thead className="text-xs text-ink-3"><tr className="border-b border-line-2"><th className="text-left font-medium px-4 py-2">Nome</th><th className="text-left font-medium">Camada</th><th className="text-right font-medium px-4">Tabelas</th><th className="text-right font-medium px-4">Volumes</th></tr></thead>
          <tbody>
            {catalog.schemas.map((s) => (
              <tr key={s.name} className="border-b border-line-2 last:border-0 hover:bg-panel-2">
                <td className="px-4 py-2.5"><Link to={`/catalog/${s.full_name}`} className="font-medium hover:text-accent">{s.name}</Link><div className="text-xs text-ink-3">{s.comment}</div></td>
                <td><LayerTag layer={s.layer} /></td>
                <td className="text-right px-4 tabular">{s.tables.length}</td>
                <td className="text-right px-4 tabular">{s.volumes.length}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <div className="mt-4"><PermissionsPanel securable={catalog.name} type="catalog" canManage={user?.role === "admin" || catalog.owner === user?.email} /></div>
      <CreateModal kind="schema" catalog={catalog.name} open={creating} onClose={() => setCreating(false)} />
    </div>
  );
}

function SchemaView({ catalog, schemaName, tree }: { catalog: string; schemaName: string; tree: CatalogNode[] }) {
  const { user } = useAuth();
  const [creating, setCreating] = useState(false);
  const schema = tree.find((c) => c.name === catalog)?.schemas.find((s) => s.name === schemaName);
  if (!schema) return <Empty title="Schema não encontrado" />;
  return (
    <div className="p-6">
      <PageHeader eyebrow={<span className="font-mono">{catalog}</span>} title={<span className="inline-flex items-center gap-3">{schema.name}<Strata layer={schema.layer} className="w-5" /></span>}
        description={schema.comment || undefined}
        actions={user?.role !== "analyst" && <Button icon={<Plus size={14} />} onClick={() => setCreating(true)}>Criar volume</Button>} />
      <Card title="Tabelas e views" padded={false}>
        {schema.tables.length === 0 ? <Empty title="Nenhuma tabela neste schema">Crie uma com <code className="font-mono">CREATE TABLE {schema.full_name}.nome AS SELECT …</code> no editor SQL ou pela Ingestão.</Empty> : (
          <table className="w-full text-[13px]">
            <thead className="text-xs text-ink-3"><tr className="border-b border-line-2"><th className="text-left font-medium px-4 py-2">Nome</th><th className="text-left font-medium">Tipo</th><th className="text-right font-medium">Colunas</th><th className="text-right font-medium px-4">Linhas (est.)</th></tr></thead>
            <tbody>
              {schema.tables.map((t) => (
                <tr key={t.name} className="border-b border-line-2 last:border-0 hover:bg-panel-2">
                  <td className="px-4 py-2.5"><Link to={`/catalog/${t.full_name}`} className="font-medium hover:text-accent inline-flex items-center gap-2"><Strata layer={t.layer} />{t.name}</Link>
                    <div className="text-xs text-ink-3 truncate max-w-md">{t.comment}</div></td>
                  <td><Badge>{t.type === "VIEW" ? "view" : "tabela"}</Badge></td>
                  <td className="text-right tabular">{t.column_count}</td>
                  <td className="text-right px-4 tabular">{num(t.estimated_rows)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {schema.volumes.length > 0 && (
        <Card title="Volumes" className="mt-4" padded={false}>
          {schema.volumes.map((v) => (
            <Link key={v} to={`/catalog/volume/${schema.full_name}.${v}`} className="flex items-center gap-2 px-4 py-2.5 border-b border-line-2 last:border-0 hover:bg-panel-2 text-[13px]">
              <FileText size={14} className="text-ink-3" /><span className="font-mono">/Volumes/{catalog}/{schema.name}/{v}</span>
            </Link>
          ))}
        </Card>
      )}
      <div className="mt-4"><PermissionsPanel securable={schema.full_name} type="schema" canManage={user?.role === "admin"} /></div>
      <CreateModal kind="volume" catalog={catalog} schema={schema.name} open={creating} onClose={() => setCreating(false)} />
    </div>
  );
}

// ------------------------------------------------------------------ volume

function VolumeView({ full }: { full: string }) {
  const [catalog, schema, volume] = full.split(".");
  const qc = useQueryClient();
  const toast = useToast();
  const fileRef = useRef<HTMLInputElement>(null);
  const key = ["volume", full];
  const { data, isLoading, error } = useQuery({ queryKey: key, queryFn: () => get(`/api/catalog/volumes/${catalog}/${schema}/${volume}`) });
  const upload = useMutation({
    mutationFn: async (files: FileList) => {
      for (const file of Array.from(files)) {
        const form = new FormData();
        form.append("file", file);
        await api(`/api/catalog/volumes/${catalog}/${schema}/${volume}/files`, { method: "POST", form });
      }
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: key }); toast("Arquivos enviados"); },
    onError: (e: Error) => toast(e.message, "err"),
  });
  const remove = useMutation({
    mutationFn: (name: string) => del(`/api/catalog/volumes/${catalog}/${schema}/${volume}/files/${encodeURIComponent(name)}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });
  if (isLoading) return <Spinner />;
  if (error) return <div className="p-6"><ErrorBox error={error} /></div>;
  return (
    <div className="p-6">
      <PageHeader eyebrow="Volume" title={<span className="font-mono text-[22px]">{data.path}</span>} description={data.meta?.comment}
        actions={<>
          <input ref={fileRef} type="file" multiple hidden onChange={(e) => e.target.files && upload.mutate(e.target.files)} />
          <Button variant="primary" icon={<Upload size={14} />} loading={upload.isPending} onClick={() => fileRef.current?.click()}>Enviar arquivos</Button>
        </>} />
      <Card padded={false}>
        {data.files.length === 0 ? <Empty title="Volume vazio">Envie CSV, Parquet ou JSON para criar tabelas a partir deles.</Empty> : (
          <table className="w-full text-[13px]">
            <thead className="text-xs text-ink-3"><tr className="border-b border-line-2"><th className="text-left font-medium px-4 py-2">Arquivo</th><th className="text-right font-medium">Tamanho</th><th className="text-right font-medium px-4">Modificado</th><th /></tr></thead>
            <tbody>
              {data.files.map((f: any) => (
                <tr key={f.name} className="border-b border-line-2 last:border-0">
                  <td className="px-4 py-2 font-mono">{f.name}</td>
                  <td className="text-right tabular text-ink-2">{bytes(f.size)}</td>
                  <td className="text-right px-4 text-ink-3">{new Date(f.modified * 1000).toLocaleString("pt-BR")}</td>
                  <td className="px-4 text-right whitespace-nowrap">
                    <Link to={`/ingest?path=${encodeURIComponent(f.path)}`} className="text-xs text-accent hover:underline mr-3">Criar tabela</Link>
                    <button onClick={() => remove.mutate(f.name)} className="text-ink-3 hover:text-err" aria-label={`Excluir ${f.name}`}><Trash2 size={14} /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <p className="text-xs text-ink-3 mt-3">Leia arquivos no SQL com <code className="font-mono">read_csv_auto('{data.path}/arquivo.csv')</code> ou em Python com <code className="font-mono">pd.read_csv(lf.volume('{data.path}/arquivo.csv'))</code>.</p>
    </div>
  );
}

// ------------------------------------------------------------------ tabela

function PermissionsPanel({ securable, type, canManage }: { securable: string; type: string; canManage: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { data = [] } = useQuery({ queryKey: ["grants", securable], queryFn: () => get<any[]>(`/api/catalog/grants?securable=${securable}`) });
  const [principal, setPrincipal] = useState("role:analyst");
  const [privilege, setPrivilege] = useState("SELECT");
  const add = useMutation({
    mutationFn: () => post("/api/catalog/grants", { principal, privilege, securable_type: type, securable_name: securable }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["grants", securable] }); toast(`${privilege} concedido a ${principal}`); },
    onError: (e: Error) => toast(e.message, "err"),
  });
  const revoke = useMutation({ mutationFn: (id: number) => del(`/api/catalog/grants/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["grants", securable] }) });
  return (
    <Card title="Permissões" padded={false}>
      <table className="w-full text-[13px]">
        <thead className="text-xs text-ink-3"><tr className="border-b border-line-2"><th className="text-left font-medium px-4 py-2">Principal</th><th className="text-left font-medium">Privilégio</th><th className="text-left font-medium">Definido em</th><th /></tr></thead>
        <tbody>
          {data.length === 0 && <tr><td colSpan={4} className="px-4 py-4 text-ink-3">Nenhuma permissão explícita. Administradores e o dono sempre têm acesso.</td></tr>}
          {data.map((g) => (
            <tr key={g.id} className="border-b border-line-2 last:border-0">
              <td className="px-4 py-2 font-mono text-[12px]">{g.principal}</td>
              <td><Badge tone={g.privilege === "SELECT" ? "neutral" : "accent"}>{g.privilege}</Badge></td>
              <td className="text-ink-2 font-mono text-[12px]">{g.inherited ? <span title="Herdado">↳ {g.securable_name}</span> : "este objeto"}</td>
              <td className="px-4 text-right">{canManage && !g.inherited && <button onClick={() => revoke.mutate(g.id)} className="text-xs text-ink-3 hover:text-err">Revogar</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {canManage && (
        <div className="flex flex-wrap items-end gap-2 p-3 border-t border-line-2 bg-panel-2 rounded-b-lg">
          <Field label="Principal"><Input value={principal} onChange={(e) => setPrincipal(e.target.value)} className="w-64" placeholder="pessoa@empresa.com ou role:analyst" /></Field>
          <Field label="Privilégio"><Select value={privilege} onChange={(e) => setPrivilege(e.target.value)}><option>SELECT</option><option>MODIFY</option><option>ALL PRIVILEGES</option></Select></Field>
          <Button onClick={() => add.mutate()} loading={add.isPending}>Conceder</Button>
        </div>
      )}
    </Card>
  );
}

const LAYER_COL: Record<string, number> = { bronze: 0, silver: 1, gold: 2 };

export function LineageGraph({ table }: { table: string }) {
  const navigate = useNavigate();
  const { data, isLoading } = useQuery({ queryKey: ["lineage", table], queryFn: () => get<any>(`/api/catalog/lineage?table=${table}&depth=4`) });
  if (isLoading) return <Spinner />;
  if (!data.edges.length) return <Empty title="Sem linhagem registrada">A linhagem aparece quando esta tabela é criada ou alimentada a partir de outras via SQL, notebook ou workflow.</Empty>;
  const allLayered = data.nodes.every((n: any) => n.layer || n.id.startsWith("external:"));
  const external = (id: string) => id.startsWith("external:");
  return (
    <Dag
      columnLabels={allLayered ? ["Bronze", "Prata", "Ouro"] : undefined}
      selected={table}
      onSelect={(id) => !external(id) && navigate(`/catalog/${id}`)}
      nodes={data.nodes.map((n: any) => external(n.id) ? {
        id: n.id, column: allLayered ? 0 : undefined,
        render: (
          <div className="min-w-0">
            <div className="text-[11px] text-ink-3 uppercase tracking-wider">origem · {n.id.split(":")[1]}</div>
            <div className="font-mono text-[12px] truncate" title={n.id}>{n.id.split(":").slice(2).join(":")}</div>
          </div>
        ),
      } : ({
        id: n.id,
        column: allLayered ? LAYER_COL[n.layer] : undefined,
        render: (
          <div className="flex items-start gap-2">
            <Strata layer={n.layer} className="mt-1" />
            <div className="min-w-0">
              <div className={cx("font-mono text-[12px] truncate", !n.exists && "line-through text-ink-3")}>{n.id.split(".").slice(1).join(".")}</div>
              <div className="text-[11px] text-ink-3 truncate">{n.id.split(".")[0]} · {n.exists ? (n.owner ?? "—") : "removida"}</div>
            </div>
          </div>
        ),
      }))}
      edges={data.edges}
    />
  );
}

function EditMeta({ open, onClose, detail }: { open: boolean; onClose: () => void; detail: any }) {
  const qc = useQueryClient();
  const [comment, setComment] = useState(detail.meta.comment ?? "");
  const [layer, setLayer] = useState<string>(detail.meta.layer ?? "");
  const [tags, setTags] = useState(Object.entries(detail.meta.tags ?? {}).map(([k, v]) => `${k}=${v}`).join(", "));
  const m = useMutation({
    mutationFn: () => patch(`/api/catalog/securables/table/${detail.full_name}`, {
      comment, layer, tags: Object.fromEntries(tags.split(",").map((t: string) => t.trim()).filter(Boolean).map((t: string) => t.split("=").map((x) => x.trim()))),
    }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["table", detail.full_name] }); qc.invalidateQueries({ queryKey: ["catalog-tree"] }); onClose(); },
  });
  return (
    <Modal open={open} onClose={onClose} title="Editar metadados"
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" loading={m.isPending} onClick={() => m.mutate()}>Salvar</Button></>}>
      <Field label="Descrição"><Textarea rows={3} value={comment} onChange={(e) => setComment(e.target.value)} className="font-sans text-[13px]" /></Field>
      <Field label="Camada medallion">
        <Select value={layer} onChange={(e) => setLayer(e.target.value)}>
          <option value="">Sem camada</option>
          {(["bronze", "silver", "gold"] as const).map((l) => <option key={l} value={l}>{LAYER_LABEL[l]}</option>)}
        </Select>
      </Field>
      <Field label="Tags" hint="chave=valor separados por vírgula, ex.: pii=email, dominio=vendas"><Input value={tags} onChange={(e) => setTags(e.target.value)} /></Field>
      <ErrorBox error={m.error} />
    </Modal>
  );
}

type TableTab = "columns" | "sample" | "profile" | "lineage" | "history" | "quality" | "permissions";

function TableView({ full }: { full: string }) {
  const [tab, setTab] = useState<TableTab>("columns");
  const [editing, setEditing] = useState(false);
  const { data: d, isLoading, error } = useQuery({ queryKey: ["table", full], queryFn: () => get<any>(`/api/catalog/tables/${full}`) });
  const sample = useQuery({ queryKey: ["sample", full], queryFn: () => get<ResultSet>(`/api/catalog/tables/${full}/sample?limit=100`), enabled: tab === "sample" });
  const profile = useQuery({ queryKey: ["profile", full], queryFn: () => get<ResultSet>(`/api/catalog/tables/${full}/profile`), enabled: tab === "profile" });
  const history = useQuery({ queryKey: ["history", full], queryFn: () => get<any[]>(`/api/catalog/tables/${full}/history`), enabled: tab === "history" });
  const rules = useQuery({ queryKey: ["rules", full], queryFn: () => get<any[]>(`/api/quality/rules?table=${full}`), enabled: tab === "quality" });
  if (isLoading) return <Spinner />;
  if (error) return <div className="p-6"><ErrorBox error={error} /></div>;
  const layer = d.meta.layer as Layer;
  return (
    <div className="p-6">
      <div className="flex flex-wrap items-start justify-between gap-4 mb-5">
        <div className="min-w-0">
          <div className="text-xs text-ink-3 font-mono mb-1">
            <Link to={`/catalog/${d.catalog}`} className="hover:text-accent">{d.catalog}</Link> . <Link to={`/catalog/${d.catalog}.${d.schema}`} className="hover:text-accent">{d.schema}</Link>
          </div>
          <h1 className="font-display text-[28px] font-bold tracking-tight flex items-center gap-3">
            <Strata layer={layer} className="w-5" />{d.name}
            {d.type === "VIEW" && <Badge>view</Badge>}
          </h1>
          <p className="text-ink-2 mt-1 max-w-2xl">{d.meta.comment || <span className="text-ink-3">Sem descrição.</span>}</p>
          {Object.keys(d.meta.tags ?? {}).length > 0 && (
            <div className="flex gap-1.5 mt-2 flex-wrap">{Object.entries(d.meta.tags).map(([k, v]) => <Badge key={k} tone="accent">{k}: {String(v)}</Badge>)}</div>
          )}
        </div>
        <div className="flex gap-2">
          {(d.can_manage || d.can_modify) && <Button icon={<Pencil size={14} />} onClick={() => setEditing(true)}>Editar</Button>}
          <Link to={`/sql?table=${full}`}><Button variant="primary">Consultar</Button></Link>
        </div>
      </div>
      <dl className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-px bg-line border border-line rounded-lg overflow-hidden mb-5">
        {[
          ["Linhas", num(d.row_count)],
          ["Colunas", d.columns.length],
          ["Versão", `v${d.version}`],
          ["Atualizada", ago(d.last_modified)],
          ["Dono", d.meta.owner],
          ["Qualidade", d.quality.rules ? `${d.quality.passing}/${d.quality.rules} ok` : "sem regras"],
        ].map(([k, v]) => (
          <div key={k as string} className="bg-panel px-4 py-3 min-w-0">
            <dt className="text-[11px] text-ink-3">{k}</dt>
            <dd className={cx("text-[13px] font-medium truncate tabular", k === "Qualidade" && d.quality.failing && "text-err")} title={String(v)}>{v}</dd>
          </div>
        ))}
      </dl>
      <Tabs value={tab} onChange={setTab} tabs={[
        { id: "columns", label: "Colunas" }, { id: "sample", label: "Amostra" }, { id: "profile", label: "Perfil" },
        { id: "lineage", label: `Linhagem · ${d.lineage.upstream + d.lineage.downstream}` }, { id: "history", label: "Histórico" },
        { id: "quality", label: "Qualidade" }, { id: "permissions", label: "Permissões" },
      ]} />
      <div className="pt-4">
        {tab === "columns" && (
          <Card padded={false}>
            <table className="w-full text-[13px]">
              <thead className="text-xs text-ink-3"><tr className="border-b border-line-2"><th className="text-left font-medium px-4 py-2">Coluna</th><th className="text-left font-medium">Tipo</th><th className="text-left font-medium">Nulo</th><th className="text-left font-medium px-4">Descrição</th></tr></thead>
              <tbody>{d.columns.map((c: any) => (
                <tr key={c.name} className="border-b border-line-2 last:border-0">
                  <td className="px-4 py-2 font-mono">{c.name}</td><td className="font-mono text-ink-2 text-[12px]">{c.type.toLowerCase()}</td>
                  <td className="text-ink-3">{c.nullable ? "sim" : "não"}</td><td className="px-4 text-ink-2">{c.comment}</td>
                </tr>
              ))}</tbody>
            </table>
            {d.view_sql && <pre className="m-4 p-3 bg-panel-2 rounded text-xs font-mono whitespace-pre-wrap">{d.view_sql}</pre>}
          </Card>
        )}
        {tab === "sample" && (sample.data ? <DataGrid columns={sample.data.columns} rows={sample.data.rows} maxHeight={520} /> : <Spinner />)}
        {tab === "profile" && (profile.data ? <DataGrid columns={profile.data.columns} rows={profile.data.rows} maxHeight={520} footer={false} /> : <Spinner label="Calculando estatísticas…" />)}
        {tab === "lineage" && <Card padded><LineageGraph table={full} /></Card>}
        {tab === "history" && (
          <Card padded={false}>
            {(history.data ?? []).length === 0 ? <Empty title="Sem histórico">As alterações feitas pela plataforma aparecem aqui como versões.</Empty> : (
              <table className="w-full text-[13px]">
                <thead className="text-xs text-ink-3"><tr className="border-b border-line-2"><th className="text-left font-medium px-4 py-2">Versão</th><th className="text-left font-medium">Operação</th><th className="text-left font-medium">Usuário</th><th className="text-left font-medium">Origem</th><th className="text-right font-medium px-4">Quando</th></tr></thead>
                <tbody>{history.data!.map((h) => (
                  <tr key={h.id} className="border-b border-line-2 last:border-0 align-top">
                    <td className="px-4 py-2 font-mono">v{h.version}</td>
                    <td><div className="font-medium">{h.operation}</div><div className="font-mono text-[11px] text-ink-3 max-w-xl truncate" title={h.statement}>{h.statement}</div></td>
                    <td className="text-ink-2">{h.user}</td><td><Badge>{h.source}</Badge></td>
                    <td className="px-4 text-right text-ink-3 whitespace-nowrap">{dateTime(h.ts)}</td>
                  </tr>
                ))}</tbody>
              </table>
            )}
          </Card>
        )}
        {tab === "quality" && (
          <Card padded={false} actions={<Link to={`/quality?table=${full}`} className="text-xs text-accent">Gerenciar regras</Link>} title="Expectativas">
            {(rules.data ?? []).length === 0 ? <Empty title="Nenhuma expectativa definida" action={<Link to={`/quality?table=${full}`}><Button>Adicionar regra</Button></Link>} /> : (
              <ul>{rules.data!.map((r) => (
                <li key={r.id} className="flex items-center gap-3 px-4 py-2.5 border-b border-line-2 last:border-0">
                  <span className={cx("size-2 rounded-full", !r.latest ? "bg-line" : r.latest.passed ? "bg-ok" : r.severity === "warn" ? "bg-warn" : "bg-err")} />
                  <span className="flex-1"><span className="font-medium">{r.name}</span> <span className="text-xs text-ink-3">· {r.rule_type}{r.column ? ` em ${r.column}` : ""}</span></span>
                  <span className="text-xs text-ink-2">{r.latest?.message}</span>
                </li>
              ))}</ul>
            )}
          </Card>
        )}
        {tab === "permissions" && <PermissionsPanel securable={full} type="table" canManage={d.can_manage} />}
      </div>
      {editing && <EditMeta open onClose={() => setEditing(false)} detail={d} />}
    </div>
  );
}

export function CatalogPage() {
  const params = useParams();
  const path = params["*"] ?? "";
  const { data: tree, isLoading } = useTree();
  const view = useMemo(() => {
    if (!tree) return null;
    if (!path) return <Overview tree={tree} />;
    if (path.startsWith("volume/")) return <VolumeView full={path.slice(7)} />;
    const parts = path.split(".");
    if (parts.length === 1) {
      const cat = tree.find((c) => c.name === parts[0]);
      return cat ? <CatalogView catalog={cat} /> : <Empty title="Catálogo não encontrado" />;
    }
    if (parts.length === 2) return <SchemaView catalog={parts[0]} schemaName={parts[1]} tree={tree} />;
    return <TableView key={path} full={path} />;
  }, [tree, path]);
  return (
    <div className="-mx-4 sm:-mx-6 -my-6 flex min-h-[calc(100vh-48px)]">
      <div className="hidden md:block w-72 shrink-0 border-r border-line bg-panel sticky top-0 h-[calc(100vh-48px)]">
        {isLoading ? <Spinner /> : <Tree tree={tree ?? []} current={path} />}
      </div>
      <div className="flex-1 min-w-0">{isLoading ? <Spinner /> : view}</div>
    </div>
  );
}
