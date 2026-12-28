import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Folder, Plus, Upload } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Button, Card, Empty, ErrorBox, Field, Input, Modal, PageHeader, Select, Spinner, useToast } from "../components/ui";
import { api, get, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago } from "../lib/format";
import type { Cluster, Notebook } from "../lib/types";

export function WorkspacePage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const fileRef = useRef<HTMLInputElement>(null);
  const { data, isLoading } = useQuery({ queryKey: ["notebooks"], queryFn: () => get<Notebook[]>("/api/notebooks") });
  const clusters = useQuery({ queryKey: ["clusters"], queryFn: () => get<Cluster[]>("/api/compute/clusters") });
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ name: "", folder: `/Users/${user?.email}`, default_language: "python", cluster_id: "" });
  const create = useMutation({
    mutationFn: () => post<Notebook>("/api/notebooks", { ...form, cluster_id: form.cluster_id ? Number(form.cluster_id) : null }),
    onSuccess: (nb) => { qc.invalidateQueries({ queryKey: ["notebooks"] }); navigate(`/workspace/${nb.id}`); },
  });
  const importNb = useMutation({
    mutationFn: (file: File) => { const f = new FormData(); f.append("file", file); return api<Notebook>(`/api/notebooks/import?folder=${encodeURIComponent(`/Users/${user?.email}`)}`, { method: "POST", form: f }); },
    onSuccess: (nb) => { qc.invalidateQueries({ queryKey: ["notebooks"] }); toast("Notebook importado"); navigate(`/workspace/${nb.id}`); },
    onError: (e: Error) => toast(e.message, "err"),
  });
  const folders = useMemo(() => {
    const map = new Map<string, Notebook[]>();
    (data ?? []).forEach((n) => map.set(n.folder, [...(map.get(n.folder) ?? []), n]));
    return [...map.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [data]);
  const clusterName = (id: number | null) => clusters.data?.find((c) => c.id === id)?.name ?? "sem compute";

  return (
    <>
      <PageHeader title="Notebooks" description="Python e SQL lado a lado, executando em um cluster do workspace."
        actions={<>
          <input ref={fileRef} type="file" accept=".py" hidden onChange={(e) => e.target.files?.[0] && importNb.mutate(e.target.files[0])} />
          <Button icon={<Upload size={14} />} onClick={() => fileRef.current?.click()}>Importar .py</Button>
          <Button variant="primary" icon={<Plus size={14} />} onClick={() => setOpen(true)}>Novo notebook</Button>
        </>} />
      {isLoading ? <Spinner /> : folders.length === 0 ? (
        <Card><Empty icon={<BookOpen size={28} />} title="Nenhum notebook ainda" action={<Button variant="primary" onClick={() => setOpen(true)}>Criar o primeiro</Button>}>Notebooks combinam código, consultas e texto para explorar dados e montar pipelines.</Empty></Card>
      ) : (
        <div className="space-y-4">
          {folders.map(([folder, nbs]) => (
            <Card key={folder} title={<span className="inline-flex items-center gap-2 font-mono text-[12.5px]"><Folder size={14} className="text-ink-3" />{folder}</span>} padded={false}>
              <table className="w-full text-[13px]">
                <tbody>
                  {nbs.map((n) => (
                    <tr key={n.id} className="border-b border-line-2 last:border-0 hover:bg-panel-2">
                      <td className="px-4 py-2.5"><Link to={`/workspace/${n.id}`} className="font-medium hover:text-accent inline-flex items-center gap-2"><BookOpen size={14} className="text-ink-3" />{n.name}</Link></td>
                      <td className="text-ink-2 hidden sm:table-cell">{n.cell_count} células</td>
                      <td className="text-ink-2 hidden md:table-cell">{clusterName(n.cluster_id)}</td>
                      <td className="text-ink-3 hidden md:table-cell">{n.owner}</td>
                      <td className="px-4 text-right text-ink-3 whitespace-nowrap">{ago(n.updated_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          ))}
        </div>
      )}
      <Modal open={open} onClose={() => setOpen(false)} title="Novo notebook"
        footer={<><Button onClick={() => setOpen(false)}>Cancelar</Button><Button variant="primary" disabled={!form.name} loading={create.isPending} onClick={() => create.mutate()}>Criar</Button></>}>
        <Field label="Nome"><Input autoFocus value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Análise de churn" /></Field>
        <Field label="Pasta"><Input value={form.folder} onChange={(e) => setForm({ ...form, folder: e.target.value })} className="font-mono" /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Linguagem padrão"><Select value={form.default_language} onChange={(e) => setForm({ ...form, default_language: e.target.value })}><option value="python">Python</option><option value="sql">SQL</option></Select></Field>
          <Field label="Compute"><Select value={form.cluster_id} onChange={(e) => setForm({ ...form, cluster_id: e.target.value })}>
            <option value="">Sem compute (local)</option>
            {(clusters.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select></Field>
        </div>
        <ErrorBox error={create.error} />
      </Modal>
    </>
  );
}
