import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Assistant, Backups, ComputePolicy, Connections, Organization, Readiness, Storage } from "./AdminPlatform";
import { Badge, Button, Card, cx, Empty, ErrorBox, Field, Input, Modal, PageHeader, Select, Spinner, useToast } from "../components/ui";
import { del, get, patch, post, put } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, bytes, dateTime } from "../lib/format";
import type { User } from "../lib/types";

const ROLE_LABEL = { admin: "Administrador", engineer: "Engenharia", analyst: "Análise" };

function Users() {
  const { user: me } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const { data = [], isLoading } = useQuery({ queryKey: ["users"], queryFn: () => get<User[]>("/api/admin/users") });
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ name: "", email: "", password: "", role: "analyst" });
  const create = useMutation({ mutationFn: () => post("/api/admin/users", form), onSuccess: () => { qc.invalidateQueries({ queryKey: ["users"] }); setOpen(false); toast(`Usuário ${form.email} criado`); } });
  const update = useMutation({
    mutationFn: ({ id, ...body }: { id: number; role?: string; active?: boolean }) => patch(`/api/admin/users/${id}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["users"] }), onError: (e: Error) => toast(e.message, "err"),
  });
  if (isLoading) return <Spinner />;
  return (
    <Card title={`${data.length} usuários`} actions={<Button size="sm" variant="primary" icon={<Plus size={12} />} onClick={() => setOpen(true)}>Convidar usuário</Button>} padded={false}>
      <table className="w-full text-[13px]">
        <thead className="text-xs text-ink-3"><tr className="border-b border-line-2"><th className="text-left font-medium px-4 py-2">Nome</th><th className="text-left font-medium">Papel</th><th className="text-left font-medium hidden md:table-cell">Último acesso</th><th className="text-right font-medium px-4">Status</th></tr></thead>
        <tbody>{data.map((u) => (
          <tr key={u.id} className="border-b border-line-2 last:border-0">
            <td className="px-4 py-2"><div className="font-medium">{u.name}</div><div className="text-xs text-ink-3">{u.email}</div></td>
            <td><Select value={u.role} disabled={u.id === me?.id} onChange={(e) => update.mutate({ id: u.id, role: e.target.value })} className="w-auto h-7 text-xs" aria-label="Papel">
              {Object.entries(ROLE_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></td>
            <td className="text-ink-3 hidden md:table-cell">{ago(u.last_login_at)}</td>
            <td className="px-4 text-right">
              <button disabled={u.id === me?.id} onClick={() => update.mutate({ id: u.id, active: !u.active })} className="disabled:opacity-40">
                <Badge tone={u.active ? "ok" : "neutral"}>{u.active ? "ativo" : "desativado"}</Badge>
              </button>
            </td>
          </tr>
        ))}</tbody>
      </table>
      <Modal open={open} onClose={() => setOpen(false)} title="Convidar usuário"
        footer={<><Button onClick={() => setOpen(false)}>Cancelar</Button><Button variant="primary" loading={create.isPending} onClick={() => create.mutate()}>Criar usuário</Button></>}>
        <Field label="Nome"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} autoFocus /></Field>
        <Field label="E-mail"><Input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Senha inicial" hint="Mínimo de 8 caracteres"><Input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
          <Field label="Papel"><Select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>{Object.entries(ROLE_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        </div>
        <p className="text-xs text-ink-3">Engenharia cria e altera objetos onde tiver permissão; Análise só lê o que for concedido e tem uma sandbox em <code className="font-mono">workspace.default</code>.</p>
        <ErrorBox error={create.error} />
      </Modal>
    </Card>
  );
}

function Audit() {
  const [filter, setFilter] = useState("");
  const { data = [], isLoading } = useQuery({ queryKey: ["audit", filter], queryFn: () => get<any[]>(`/api/admin/audit?limit=300${filter ? `&user_filter=${encodeURIComponent(filter)}` : ""}`) });
  return (
    <Card title="Log de auditoria" actions={<Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filtrar por usuário" className="w-56 h-7" />} padded={false}>
      {isLoading ? <Spinner /> : (
        <div className="max-h-[60vh] overflow-y-auto">
          <table className="w-full text-[13px]">
            <thead className="text-xs text-ink-3 sticky top-0 bg-panel"><tr className="border-b border-line-2"><th className="text-left font-medium px-4 py-2">Quando</th><th className="text-left font-medium">Usuário</th><th className="text-left font-medium">Ação</th><th className="text-left font-medium">Recurso</th><th className="text-left font-medium px-4 hidden lg:table-cell">Detalhes</th></tr></thead>
            <tbody>{data.map((a) => (
              <tr key={a.id} className="border-b border-line-2 last:border-0">
                <td className="px-4 py-1.5 text-ink-3 whitespace-nowrap">{dateTime(a.ts)}</td><td className="text-ink-2">{a.user}</td>
                <td><Badge>{a.action}</Badge></td><td className="font-mono text-[12px]">{a.resource_type}{a.resource_id && `:${a.resource_id}`}</td>
                <td className="px-4 font-mono text-[11px] text-ink-3 truncate max-w-xs hidden lg:table-cell">{Object.keys(a.details).length ? JSON.stringify(a.details) : ""}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function Secrets() {
  const qc = useQueryClient();
  const { data = [] } = useQuery({ queryKey: ["secrets"], queryFn: () => get<any[]>("/api/admin/secrets") });
  const [form, setForm] = useState({ scope: "", key: "", value: "" });
  const save = useMutation({ mutationFn: () => put("/api/admin/secrets", form), onSuccess: () => { qc.invalidateQueries({ queryKey: ["secrets"] }); setForm({ scope: form.scope, key: "", value: "" }); } });
  const remove = useMutation({ mutationFn: (id: number) => del(`/api/admin/secrets/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["secrets"] }) });
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_340px]">
      <Card title="Segredos" padded={false}>
        {data.length === 0 ? <Empty title="Nenhum segredo" /> : (
          <table className="w-full text-[13px]"><tbody>{data.map((s) => (
            <tr key={s.id} className="border-b border-line-2 last:border-0">
              <td className="px-4 py-2 font-mono">{s.scope}/{s.key}</td><td className="text-ink-3 text-xs">{s.created_by} · {ago(s.updated_at)}</td>
              <td className="px-4 text-right"><button onClick={() => remove.mutate(s.id)} className="text-ink-3 hover:text-err" aria-label="Excluir segredo"><Trash2 size={13} /></button></td>
            </tr>
          ))}</tbody></table>
        )}
      </Card>
      <Card title="Gravar segredo">
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2"><Field label="Escopo"><Input value={form.scope} onChange={(e) => setForm({ ...form, scope: e.target.value })} placeholder="erp" /></Field><Field label="Chave"><Input value={form.key} onChange={(e) => setForm({ ...form, key: e.target.value })} placeholder="api_token" /></Field></div>
          <Field label="Valor" hint="Nunca é exibido de volta. Use em notebooks com lf.secret(escopo, chave)."><Input type="password" value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} /></Field>
          <Button variant="primary" disabled={!form.scope || !form.key || !form.value} loading={save.isPending} onClick={() => save.mutate()}>Gravar</Button>
          <ErrorBox error={save.error} />
        </div>
      </Card>
    </div>
  );
}

function System() {
  const { data, isLoading } = useQuery({ queryKey: ["system"], queryFn: () => get<any>("/api/admin/system"), refetchInterval: 10_000 });
  if (isLoading) return <Spinner />;
  const rows: [string, React.ReactNode][] = [
    ["Versão", data.version], ["Python", data.python], ["DuckDB", data.duckdb], ["Diretório de dados", <span className="font-mono text-[12px]">{data.data_dir}</span>],
    ["Armazenamento · catálogos", bytes(data.storage_bytes.catalogs)], ["Armazenamento · volumes", bytes(data.storage_bytes.volumes)],
    ["Kernels ativos", data.active_kernels.length], ["Agendador", data.scheduler_enabled ? "ativo" : "desligado"], ["Usuários", data.users], ["Modelo do assistente", data.assistant_model],
  ];
  return (
    <Card title="Sistema" padded={false}>
      <dl>{rows.map(([k, v]) => <div key={k} className="flex justify-between px-4 py-2.5 border-b border-line-2 last:border-0 text-[13px]"><dt className="text-ink-3">{k}</dt><dd>{v}</dd></div>)}</dl>
    </Card>
  );
}

const SECTIONS = [
  { id: "readiness", label: "Prontidão", group: "Implantação" },
  { id: "organization", label: "Organização e plataforma", group: "Implantação" },
  { id: "storage", label: "Armazenamento", group: "Dados" },
  { id: "connections", label: "Conexões de banco", group: "Dados" },
  { id: "ai", label: "Assistente de IA", group: "Serviços" },
  { id: "compute", label: "Política de compute", group: "Serviços" },
  { id: "backups", label: "Backups", group: "Continuidade" },
  { id: "users", label: "Usuários", group: "Acesso" },
  { id: "secrets", label: "Segredos", group: "Acesso" },
  { id: "audit", label: "Auditoria", group: "Acesso" },
  { id: "system", label: "Sistema", group: "Acesso" },
] as const;
type SectionId = (typeof SECTIONS)[number]["id"];

export function AdminPage() {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("s") as SectionId) || "readiness";
  const groups = [...new Set(SECTIONS.map((s) => s.group))];
  const view = { readiness: <Readiness />, organization: <Organization />, storage: <Storage />, connections: <Connections />, ai: <Assistant />,
    compute: <ComputePolicy />, backups: <Backups />, users: <Users />, secrets: <Secrets />, audit: <Audit />, system: <System /> }[tab];
  return (
    <>
      <PageHeader title="Administração" description="Tudo o que muda de um cliente para outro: onde a plataforma roda, de onde vêm os dados, qual Claude usar, limites e continuidade." />
      <div className="grid gap-6 lg:grid-cols-[200px_1fr]">
        <nav className="flex lg:flex-col gap-1 overflow-x-auto lg:overflow-visible pb-2 lg:pb-0" aria-label="Seções de administração">
          {groups.map((g) => (
            <div key={g} className="flex lg:flex-col gap-1 lg:mb-3 shrink-0">
              <div className="hidden lg:block text-[10.5px] font-semibold uppercase tracking-[0.08em] text-ink-3 px-2 mb-0.5">{g}</div>
              {SECTIONS.filter((s) => s.group === g).map((s) => (
                <button key={s.id} onClick={() => setParams({ s: s.id })}
                  className={cx("text-left px-2 h-8 rounded-md text-[13px] whitespace-nowrap", tab === s.id ? "bg-panel border border-line font-medium" : "text-ink-2 hover:text-ink")}>{s.label}</button>
              ))}
            </div>
          ))}
        </nav>
        <div className="min-w-0">{view}</div>
      </div>
    </>
  );
}
