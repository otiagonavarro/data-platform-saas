import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LayoutDashboard, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Viz, type VizType } from "../components/Viz";
import { Button, Card, cx, Empty, ErrorBox, Field, Input, Modal, PageHeader, Select, Spinner, Textarea } from "../components/ui";
import { del, get, post, put } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago } from "../lib/format";
import type { ResultSet } from "../lib/types";

interface Widget { id: number; title: string; sql: string; viz: VizType; config: Record<string, string>; width: number; position: number }

export function DashboardsPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["dashboards"], queryFn: () => get<any[]>("/api/dashboards") });
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const create = useMutation({ mutationFn: () => post("/api/dashboards", { name }), onSuccess: (d: any) => { qc.invalidateQueries({ queryKey: ["dashboards"] }); navigate(`/dashboards/${d.id}`); } });
  return (
    <>
      <PageHeader title="Dashboards" description="Painéis montados com consultas SQL sobre as tabelas do catálogo, sempre com os dados atuais."
        actions={<Button variant="primary" icon={<Plus size={14} />} onClick={() => setOpen(true)}>Novo dashboard</Button>} />
      {isLoading ? <Spinner /> : !data?.length ? (
        <Card><Empty icon={<LayoutDashboard size={28} />} title="Nenhum dashboard" action={<Button variant="primary" onClick={() => setOpen(true)}>Criar dashboard</Button>} /></Card>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {data.map((d) => (
            <Link key={d.id} to={`/dashboards/${d.id}`} className="bg-panel border border-line rounded-lg p-4 hover:border-ink-3">
              <div className="font-medium">{d.name}</div>
              <p className="text-sm text-ink-2 mt-1 line-clamp-2 min-h-10">{d.description || "Sem descrição"}</p>
              <div className="text-xs text-ink-3 mt-3">{d.widget_count} visualizações · {d.owner} · {ago(d.updated_at)}</div>
            </Link>
          ))}
        </div>
      )}
      <Modal open={open} onClose={() => setOpen(false)} title="Novo dashboard"
        footer={<><Button onClick={() => setOpen(false)}>Cancelar</Button><Button variant="primary" disabled={!name} loading={create.isPending} onClick={() => create.mutate()}>Criar</Button></>}>
        <Field label="Nome"><Input value={name} onChange={(e) => setName(e.target.value)} autoFocus /></Field>
      </Modal>
    </>
  );
}

function WidgetCard({ dashId, w, editable, onEdit, onDelete, tick }: { dashId: number; w: Widget; editable: boolean; onEdit: () => void; onDelete: () => void; tick: number }) {
  const { data, isLoading, isFetching } = useQuery({ queryKey: ["widget", w.id, w.sql, tick], queryFn: () => get<ResultSet>(`/api/dashboards/${dashId}/widgets/${w.id}/data`) });
  const span = { 1: "lg:col-span-1", 2: "lg:col-span-2", 3: "lg:col-span-3" }[w.width] ?? "";
  return (
    <section className={cx("bg-panel border border-line rounded-lg p-4 flex flex-col min-w-0", span)}>
      <header className="flex items-center justify-between gap-2 mb-3">
        <h3 className="text-[13px] font-medium text-ink-2 truncate">{w.title}</h3>
        <div className="flex items-center gap-1">
          {isFetching && <RefreshCw size={12} className="animate-spin text-ink-3" />}
          {editable && <>
            <button onClick={onEdit} className="p-1 text-ink-3 hover:text-ink" aria-label={`Editar ${w.title}`}><Pencil size={12} /></button>
            <button onClick={onDelete} className="p-1 text-ink-3 hover:text-err" aria-label={`Remover ${w.title}`}><Trash2 size={12} /></button>
          </>}
        </div>
      </header>
      <div className="flex-1">
        {isLoading ? <Spinner /> : data?.error ? <ErrorBox error={data.error} /> : data && <Viz type={w.viz} data={data} config={w.config} height={w.viz === "table" ? 260 : 220} />}
      </div>
    </section>
  );
}

function WidgetEditor({ dashId, widget, onClose }: { dashId: number; widget: Partial<Widget> | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({ title: widget?.title ?? "", sql: widget?.sql ?? "SELECT …", viz: widget?.viz ?? "bar", width: widget?.width ?? 1, x: widget?.config?.x ?? "", y: widget?.config?.y ?? "", format: widget?.config?.format ?? "" });
  const preview = useMutation({ mutationFn: () => post<ResultSet>("/api/sql/execute", { sql: form.sql, limit: 500 }) });
  const save = useMutation({
    mutationFn: () => {
      const body = { title: form.title, sql: form.sql, viz: form.viz, width: form.width, config: { x: form.x, y: form.y, format: form.format } };
      return widget?.id ? put(`/api/dashboards/${dashId}/widgets/${widget.id}`, body) : post(`/api/dashboards/${dashId}/widgets`, body);
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["dashboard", String(dashId)] }); onClose(); },
  });
  const cols = preview.data?.columns ?? [];
  return (
    <Modal open wide onClose={onClose} title={widget?.id ? "Editar visualização" : "Nova visualização"}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" disabled={!form.title} loading={save.isPending} onClick={() => save.mutate()}>Salvar</Button></>}>
      <div className="grid sm:grid-cols-[1fr_140px_120px] gap-3">
        <Field label="Título"><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} autoFocus /></Field>
        <Field label="Tipo"><Select value={form.viz} onChange={(e) => setForm({ ...form, viz: e.target.value as VizType })}>
          {[["counter", "Contador"], ["bar", "Barras"], ["line", "Linha"], ["area", "Área"], ["pie", "Pizza"], ["table", "Tabela"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
        <Field label="Largura"><Select value={form.width} onChange={(e) => setForm({ ...form, width: Number(e.target.value) })}><option value={1}>1/3</option><option value={2}>2/3</option><option value={3}>Inteira</option></Select></Field>
      </div>
      <Field label="SQL"><Textarea rows={5} value={form.sql} onChange={(e) => setForm({ ...form, sql: e.target.value })} /></Field>
      <div className="flex flex-wrap gap-3 items-end">
        <Button onClick={() => preview.mutate()} loading={preview.isPending}>Pré-visualizar</Button>
        {cols.length > 0 && form.viz !== "table" && <>
          {form.viz !== "counter" && <Field label="Eixo X"><Select value={form.x} onChange={(e) => setForm({ ...form, x: e.target.value })}><option value="">auto</option>{cols.map((c) => <option key={c.name}>{c.name}</option>)}</Select></Field>}
          <Field label="Valor"><Select value={form.y} onChange={(e) => setForm({ ...form, y: e.target.value })}><option value="">auto</option>{cols.map((c) => <option key={c.name}>{c.name}</option>)}</Select></Field>
          <Field label="Formato"><Select value={form.format} onChange={(e) => setForm({ ...form, format: e.target.value })}><option value="">Número</option><option value="currency">Moeda (BRL)</option></Select></Field>
        </>}
      </div>
      <ErrorBox error={preview.error ?? save.error} />
      {preview.data && <div className="border border-line rounded-md p-3"><Viz type={form.viz} data={preview.data} config={{ x: form.x, y: form.y, format: form.format as "currency" }} height={200} /></div>}
    </Modal>
  );
}

export function DashboardView() {
  const { id } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [tick, setTick] = useState(0);
  const [editing, setEditing] = useState<Partial<Widget> | null | undefined>(undefined);
  const { data: d, isLoading, error } = useQuery({ queryKey: ["dashboard", id], queryFn: () => get<any>(`/api/dashboards/${id}`) });
  const removeWidget = useMutation({ mutationFn: (wid: number) => del(`/api/dashboards/${id}/widgets/${wid}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["dashboard", id] }) });
  const remove = useMutation({ mutationFn: () => del(`/api/dashboards/${id}`), onSuccess: () => { qc.invalidateQueries({ queryKey: ["dashboards"] }); navigate("/dashboards"); } });
  if (isLoading) return <Spinner />;
  if (error) return <ErrorBox error={error} />;
  const editable = d.owner === user?.email || user?.role === "admin";
  return (
    <>
      <PageHeader eyebrow={<Link to="/dashboards" className="hover:text-accent">Dashboards</Link>} title={d.name} description={d.description}
        actions={<>
          <Button icon={<RefreshCw size={14} />} onClick={() => setTick((t) => t + 1)}>Atualizar</Button>
          {editable && <>
            <Button variant="ghost" icon={<Trash2 size={14} />} aria-label="Excluir dashboard" onClick={() => confirm(`Excluir "${d.name}"?`) && remove.mutate()} />
            <Button variant="primary" icon={<Plus size={14} />} onClick={() => setEditing(null)}>Adicionar visualização</Button>
          </>}
        </>} />
      {d.widgets.length === 0 ? <Card><Empty title="Dashboard vazio" action={editable && <Button onClick={() => setEditing(null)}>Adicionar visualização</Button>}>Cada visualização é uma consulta SQL com um tipo de gráfico.</Empty></Card> : (
        <div className="grid gap-4 lg:grid-cols-3">
          {d.widgets.map((w: Widget) => <WidgetCard key={w.id} dashId={d.id} w={w} tick={tick} editable={editable} onEdit={() => setEditing(w)} onDelete={() => removeWidget.mutate(w.id)} />)}
        </div>
      )}
      {editing !== undefined && <WidgetEditor dashId={d.id} widget={editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}
