import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, CircleDashed, Database, HardDrive, Info, Plus, RefreshCw, Star, XCircle } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Badge, Button, Card, cx, Empty, ErrorBox, Field, Input, Modal, Select, Spinner, useToast } from "../components/ui";
import { del, get, post, put } from "../lib/api";
import { ago, bytes, dateTime } from "../lib/format";
import { AiFields, type Presets } from "./Setup";

type Settings = Record<string, Record<string, any>>;
interface ConfigResponse extends Presets { settings: Settings }

export function useConfig() {
  return useQuery({ queryKey: ["admin-config"], queryFn: () => get<ConfigResponse>("/api/admin/config") });
}

function useSave(section: string) {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: (body: Record<string, any>) => put(`/api/admin/config/${section}`, body),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["admin-config"] }); qc.invalidateQueries({ queryKey: ["readiness"] }); toast("Configuração salva"); },
  });
}

function SectionForm({ title, description, section, initial, children }: {
  title: string; description?: string; section: string; initial: Record<string, any>;
  children: (v: Record<string, any>, set: (patch: Record<string, any>) => void) => ReactNode;
}) {
  const [v, setV] = useState(initial);
  useEffect(() => setV(initial), [initial]);
  const save = useSave(section);
  return (
    <Card title={title} actions={<Button size="sm" variant="primary" loading={save.isPending} onClick={() => save.mutate(v)}>Salvar</Button>}>
      {description && <p className="text-[13px] text-ink-2 mb-4 -mt-1">{description}</p>}
      <div className="space-y-4">{children(v, (patch) => setV((cur) => ({ ...cur, ...patch })))}</div>
      <div className="mt-3"><ErrorBox error={save.error} /></div>
    </Card>
  );
}

// ------------------------------------------------------------------ prontidão

const STATUS_ICON = {
  ok: <CheckCircle2 size={16} className="text-ok" />, warn: <AlertTriangle size={16} className="text-warn" />,
  fail: <XCircle size={16} className="text-err" />, info: <Info size={16} className="text-ink-3" />,
};

export function Readiness() {
  const { data, isLoading, refetch, isFetching } = useQuery({ queryKey: ["readiness"], queryFn: () => get<any>("/api/admin/readiness") });
  if (isLoading) return <Spinner />;
  const areas = [...new Set<string>(data.items.map((i: any) => i.area))];
  const { ok, warn, fail } = data.summary;
  return (
    <div className="space-y-4">
      <div className="bg-panel border border-line rounded-lg p-5 flex flex-wrap items-center gap-6">
        <div>
          <div className="font-display text-2xl font-bold">{fail ? "Ajustes obrigatórios pendentes" : warn ? "Quase pronto para produção" : "Pronto para produção"}</div>
          <div className="text-[13px] text-ink-2 mt-1">Checklist que o time de implantação confere antes de entregar a plataforma ao cliente.</div>
        </div>
        <div className="flex gap-4 ml-auto text-sm tabular">
          <span className="text-ok">{ok} ok</span><span className="text-warn">{warn} atenção</span><span className="text-err">{fail} pendentes</span>
        </div>
        <Button icon={<RefreshCw size={13} />} loading={isFetching} onClick={() => refetch()}>Verificar de novo</Button>
      </div>
      {areas.map((area) => (
        <Card key={area} title={area} padded={false}>
          <ul>{data.items.filter((i: any) => i.area === area).map((i: any) => (
            <li key={i.id} className="flex gap-3 px-4 py-3 border-b border-line-2 last:border-0">
              <span className="mt-0.5">{STATUS_ICON[i.status as keyof typeof STATUS_ICON]}</span>
              <div className="min-w-0">
                <div className="text-[13px] font-medium">{i.title}</div>
                <div className="text-xs text-ink-2 mt-0.5 break-words">{i.detail}</div>
                {i.status !== "ok" && i.fix && <div className="text-xs text-ink-3 mt-1">→ {i.fix}</div>}
              </div>
            </li>
          ))}</ul>
        </Card>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ organização, implantação, segurança, compute

export function Organization() {
  const { data } = useConfig();
  if (!data) return <Spinner />;
  const s = data.settings;
  return (
    <div className="space-y-4">
      <SectionForm title="Organização" section="organization" initial={s.organization}>
        {(v, set) => <div className="grid sm:grid-cols-2 gap-3">
          <Field label="Nome"><Input value={v.name} onChange={(e) => set({ name: e.target.value })} /></Field>
          <Field label="Domínio principal"><Input value={v.domain} onChange={(e) => set({ domain: e.target.value })} /></Field>
        </div>}
      </SectionForm>
      <SectionForm title="Implantação" section="deployment" initial={s.deployment}
        description="Onde esta instalação roda. Define as recomendações de armazenamento, provedor do Claude e o checklist de prontidão.">
        {(v, set) => {
          const t = data.targets[v.target];
          return <>
            <div className="grid gap-2 sm:grid-cols-4">
              {Object.entries(data.targets).map(([id, tg]) => (
                <button key={id} onClick={() => set({ target: id, region: tg.regions[0] ?? "" })}
                  className={cx("rounded-md border px-3 py-2 text-left text-[13px]", v.target === id ? "border-accent bg-accent-soft font-medium" : "border-line")}>{tg.label}</button>
              ))}
            </div>
            <div className="grid sm:grid-cols-2 gap-3">
              <Field label="Região">{t.regions.length ? <Select value={v.region} onChange={(e) => set({ region: e.target.value })}>{t.regions.map((r) => <option key={r}>{r}</option>)}</Select>
                : <Input value={v.region} onChange={(e) => set({ region: e.target.value })} placeholder="datacenter-sp" />}</Field>
              <Field label="Ambiente"><Select value={v.environment} onChange={(e) => set({ environment: e.target.value })}>
                <option value="production">Produção</option><option value="staging">Homologação</option><option value="development">Desenvolvimento</option></Select></Field>
            </div>
            <p className="text-xs text-ink-3">{t.description} Armazenamento gerenciado recomendado: {t.managed_storage_hint}.</p>
          </>;
        }}
      </SectionForm>
      <SectionForm title="Segurança" section="security" initial={s.security}>
        {(v, set) => <div className="grid sm:grid-cols-3 gap-3">
          <Field label="Senha mínima (caracteres)"><Input type="number" value={v.password_min_length} onChange={(e) => set({ password_min_length: Number(e.target.value) })} /></Field>
          <Field label="Duração da sessão (horas)"><Input type="number" value={v.session_hours} onChange={(e) => set({ session_hours: Number(e.target.value) })} /></Field>
          <Field label="Domínios de e-mail permitidos" hint="Separados por vírgula; vazio = qualquer">
            <Input value={(v.allowed_email_domains ?? []).join(", ")} onChange={(e) => set({ allowed_email_domains: e.target.value.split(",") })} /></Field>
        </div>}
      </SectionForm>
      <SectionForm title="Motor e ingestão" section="engine" initial={s.engine}
        description="Ambientes sem internet (on-premise isolado) precisam de um espelho interno do repositório de extensões do DuckDB para ler S3/Azure/GCS e bancos.">
        {(v, set) => <div className="grid sm:grid-cols-3 gap-3">
          <Field label="Repositório de extensões"><Input value={v.extension_repository} onChange={(e) => set({ extension_repository: e.target.value })} placeholder="https://artefatos.interno/duckdb" /></Field>
          <Field label="Limite de memória"><Input value={v.memory_limit} onChange={(e) => set({ memory_limit: e.target.value })} placeholder="ex.: 24GB" /></Field>
          <Field label="Threads"><Input type="number" value={v.threads ?? ""} onChange={(e) => set({ threads: e.target.value ? Number(e.target.value) : null })} placeholder="automático" /></Field>
        </div>}
      </SectionForm>
      <SectionForm title="Limites de ingestão" section="ingestion" initial={s.ingestion}>
        {(v, set) => <div className="grid sm:grid-cols-2 gap-3 items-end">
          <Field label="Tamanho máximo por download (MB)"><Input type="number" value={v.max_upload_mb} onChange={(e) => set({ max_upload_mb: Number(e.target.value) })} /></Field>
          <label className="flex items-center gap-2 text-[13px] h-8"><input type="checkbox" checked={v.allow_url_download} onChange={(e) => set({ allow_url_download: e.target.checked })} /> Permitir download por URL pública</label>
        </div>}
      </SectionForm>
    </div>
  );
}

export function ComputePolicy() {
  const { data } = useConfig();
  if (!data) return <Spinner />;
  return (
    <SectionForm title="Política de compute" section="compute_policy" initial={data.settings.compute_policy}
      description="Limites aplicados a quem não é administrador: controla custo e capacidade do cliente.">
      {(v, set) => <>
        <Field label="Tamanhos permitidos">
          <div className="flex gap-3 text-[13px]">{data.sizes.map((s) => (
            <label key={s} className="inline-flex items-center gap-1.5"><input type="checkbox" checked={v.allowed_sizes.includes(s)}
              onChange={(e) => set({ allowed_sizes: e.target.checked ? [...v.allowed_sizes, s] : v.allowed_sizes.filter((x: string) => x !== s) })} />{s}</label>
          ))}</div>
        </Field>
        <div className="grid sm:grid-cols-3 gap-3">
          <Field label="Auto-desligar padrão (min)"><Input type="number" value={v.default_autoterminate_minutes} onChange={(e) => set({ default_autoterminate_minutes: Number(e.target.value) })} /></Field>
          <Field label="Auto-desligar máximo (min)"><Input type="number" value={v.max_autoterminate_minutes} onChange={(e) => set({ max_autoterminate_minutes: Number(e.target.value) })} /></Field>
          <Field label="Computes por pessoa"><Input type="number" value={v.max_clusters_per_user} onChange={(e) => set({ max_clusters_per_user: Number(e.target.value) })} /></Field>
        </div>
        <Field label="Quem pode criar compute">
          <div className="flex gap-3 text-[13px]">{[["admin", "Administradores"], ["engineer", "Engenharia"], ["analyst", "Análise"]].map(([r, l]) => (
            <label key={r} className="inline-flex items-center gap-1.5"><input type="checkbox" checked={v.creator_roles.includes(r)} disabled={r === "admin"}
              onChange={(e) => set({ creator_roles: e.target.checked ? [...v.creator_roles, r] : v.creator_roles.filter((x: string) => x !== r) })} />{l}</label>
          ))}</div>
        </Field>
      </>}
    </SectionForm>
  );
}

export function Assistant() {
  const { data } = useConfig();
  const [v, setV] = useState<Record<string, string> | null>(null);
  const save = useSave("ai");
  const test = useMutation({ mutationFn: () => post<any>("/api/admin/ai/test") });
  useEffect(() => { if (data) setV({ ...data.settings.ai, api_key: "" }); }, [data]);
  if (!data || !v) return <Spinner />;
  return (
    <Card title="Assistente de IA (Claude)" actions={<>
      <Button size="sm" disabled={data.settings.ai.provider === "disabled"} loading={test.isPending} onClick={() => test.mutate()}>Testar conexão</Button>
      <Button size="sm" variant="primary" loading={save.isPending} onClick={() => save.mutate(v)}>Salvar</Button>
    </>}>
      <p className="text-[13px] text-ink-2 mb-4 -mt-1">Escolha por onde o Claude é acessado. Em nuvem, usar o provedor da própria conta do cliente (Bedrock, Vertex AI ou Foundry) mantém o tráfego e o faturamento dentro dela. O assistente recebe apenas nomes e tipos de colunas, nunca dados.</p>
      <AiFields presets={data} target={data.settings.deployment.target} value={v} onChange={setV} hasKey={data.settings.ai.has_api_key} />
      <div className="mt-4 space-y-2">
        <ErrorBox error={save.error ?? test.error} />
        {test.data && <div className="rounded-md bg-ok-soft text-ok text-[13px] px-3 py-2">Conectado · {test.data.model} respondeu "{test.data.reply}" em {test.data.latency_ms} ms</div>}
      </div>
    </Card>
  );
}

// ------------------------------------------------------------------ armazenamento

const TYPE_LABEL: Record<string, string> = { local: "Diretório", s3: "Amazon S3 / compatível", azure: "Azure Blob / ADLS", gcs: "Google Cloud Storage" };

function TestBadge({ ok, message, at }: { ok: boolean | null; message: string | null; at: string | null }) {
  if (ok === null || ok === undefined) return <span className="inline-flex items-center gap-1 text-xs text-ink-3"><CircleDashed size={12} /> não testado</span>;
  return <span className={cx("inline-flex items-center gap-1 text-xs", ok ? "text-ok" : "text-err")} title={`${message ?? ""} · ${dateTime(at)}`}>
    {ok ? <CheckCircle2 size={12} /> : <XCircle size={12} />}{ok ? `ok ${ago(at)}` : "falhou"}</span>;
}

function LocationModal({ initial, onClose, targets, target }: { initial: any | null; onClose: () => void; targets: ConfigResponse["targets"]; target: string }) {
  const qc = useQueryClient();
  const recommended = targets[target]?.object_storage ?? ["local"];
  const [f, setF] = useState<any>(initial ?? { name: "", purpose: "external", type: recommended[0], url: "", options: { auth: "keys" }, credentials: {}, allowed_roles: ["admin", "engineer"], comment: "" });
  const opt = (patch: any) => setF({ ...f, options: { ...f.options, ...patch } });
  const cred = (patch: any) => setF({ ...f, credentials: { ...f.credentials, ...patch } });
  const save = useMutation({
    mutationFn: () => (initial ? put(`/api/admin/locations/${initial.id}`, f) : post("/api/admin/locations", f)),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["locations"] }); onClose(); },
  });
  const placeholder = { local: "/mnt/compartilhamento/erp", s3: "s3://bucket-do-cliente/raw", azure: "az://container/raw", gcs: "gs://bucket-do-cliente/raw" }[f.type as string];
  const instance = f.options.auth === "instance";
  return (
    <Modal open wide onClose={onClose} title={initial ? `Editar ${initial.name}` : "Novo local de armazenamento"}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Salvar</Button></>}>
      <div className="grid sm:grid-cols-3 gap-3">
        <Field label="Nome"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="bucket-raw-erp" /></Field>
        <Field label="Finalidade"><Select value={f.purpose} disabled={!!initial} onChange={(e) => setF({ ...f, purpose: e.target.value, type: e.target.value === "managed" ? "local" : f.type })}>
          <option value="external">Origem externa (ingestão/backup)</option><option value="managed">Gerenciado (catálogos)</option></Select></Field>
        <Field label="Tipo"><Select value={f.type} disabled={f.purpose === "managed" || !!initial} onChange={(e) => setF({ ...f, type: e.target.value, credentials: {} })}>
          {["local", "s3", "azure", "gcs"].map((t) => <option key={t} value={t}>{TYPE_LABEL[t]}{recommended.includes(t) && t !== "local" ? " · recomendado" : ""}</option>)}</Select></Field>
      </div>
      <Field label={f.type === "local" ? "Caminho absoluto no servidor" : "URL"}><Input value={f.url} onChange={(e) => setF({ ...f, url: e.target.value })} placeholder={placeholder} className="font-mono" /></Field>
      {f.type !== "local" && <>
        <div className="grid sm:grid-cols-3 gap-3">
          <Field label="Autenticação"><Select value={f.options.auth} onChange={(e) => opt({ auth: e.target.value })}>
            <option value="keys">{f.type === "azure" ? "Connection string" : "Chave de acesso"}</option>
            {f.type !== "gcs" && <option value="instance">Identidade do servidor ({f.type === "s3" ? "role IAM / IRSA" : "identidade gerenciada"})</option>}
          </Select></Field>
          {f.type === "s3" && <Field label="Região"><Input value={f.options.region ?? ""} onChange={(e) => opt({ region: e.target.value })} placeholder="sa-east-1" /></Field>}
          {f.type === "s3" && <Field label="Endpoint (MinIO/Ceph)" hint="Só para S3 compatível on-premise"><Input value={f.options.endpoint ?? ""} onChange={(e) => opt({ endpoint: e.target.value })} placeholder="minio.interno:9000" /></Field>}
          {f.type === "azure" && instance && <Field label="Conta de armazenamento"><Input value={f.options.account_name ?? ""} onChange={(e) => opt({ account_name: e.target.value })} /></Field>}
        </div>
        {!instance && (
          <div className="grid sm:grid-cols-2 gap-3">
            {f.type === "azure" ? (
              <Field label="Connection string" hint={initial ? "Vazio mantém a credencial atual" : undefined}><Input type="password" value={f.credentials.connection_string ?? ""} onChange={(e) => cred({ connection_string: e.target.value })} autoComplete="off" /></Field>
            ) : <>
              <Field label={f.type === "gcs" ? "HMAC access key" : "Access key ID"} hint={initial ? "Vazio mantém a credencial atual" : undefined}><Input value={f.credentials.key_id ?? ""} onChange={(e) => cred({ key_id: e.target.value })} autoComplete="off" /></Field>
              <Field label="Secret"><Input type="password" value={f.credentials.secret ?? ""} onChange={(e) => cred({ secret: e.target.value })} autoComplete="off" /></Field>
            </>}
          </div>
        )}
      </>}
      <div className="grid sm:grid-cols-2 gap-3">
        <Field label="Quem pode usar">
          <div className="flex gap-3 text-[13px] h-8 items-center">{[["engineer", "Engenharia"], ["analyst", "Análise"]].map(([r, l]) => (
            <label key={r} className="inline-flex items-center gap-1.5"><input type="checkbox" checked={f.allowed_roles.includes(r)}
              onChange={(e) => setF({ ...f, allowed_roles: e.target.checked ? [...f.allowed_roles, r] : f.allowed_roles.filter((x: string) => x !== r) })} />{l}</label>
          ))}</div>
        </Field>
        <Field label="Descrição"><Input value={f.comment} onChange={(e) => setF({ ...f, comment: e.target.value })} /></Field>
      </div>
      <p className="text-xs text-ink-3">Credenciais são gravadas cifradas e usadas só numa conexão isolada de ingestão — o SQL dos usuários nunca as enxerga.</p>
      <ErrorBox error={save.error} />
    </Modal>
  );
}

export function Storage() {
  const qc = useQueryClient();
  const { data: cfg } = useConfig();
  const { data, isLoading } = useQuery({ queryKey: ["locations"], queryFn: () => get<any[]>("/api/admin/locations") });
  const [editing, setEditing] = useState<any | null | undefined>(undefined);
  const test = useMutation({ mutationFn: (id: number) => post(`/api/admin/locations/${id}/test`), onSuccess: () => qc.invalidateQueries({ queryKey: ["locations"] }) });
  const makeDefault = useMutation({ mutationFn: (id: number) => post(`/api/admin/locations/${id}/default`), onSuccess: () => qc.invalidateQueries({ queryKey: ["locations"] }) });
  const remove = useMutation({ mutationFn: (id: number) => del(`/api/admin/locations/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["locations"] }) });
  if (isLoading || !cfg) return <Spinner />;
  const groups = [["managed", "Armazenamento gerenciado", "Discos montados onde ficam catálogos e volumes. Novos catálogos vão para o padrão, ou para o local indicado em CREATE CATALOG … MANAGED LOCATION."],
    ["external", "Locais externos", "Buckets, contas de armazenamento e compartilhamentos de rede de onde os dados são ingeridos (e para onde vão os backups)."]];
  return (
    <div className="space-y-4">
      {groups.map(([purpose, title, desc]) => (
        <Card key={purpose} title={title} padded={false} actions={purpose === "external" ? <Button size="sm" variant="primary" icon={<Plus size={12} />} onClick={() => setEditing(null)}>Novo local</Button>
          : <Button size="sm" icon={<Plus size={12} />} onClick={() => setEditing({ name: "", purpose: "managed", type: "local", url: "", options: {}, credentials: {}, allowed_roles: ["admin", "engineer"], comment: "", __new: true })}>Novo disco gerenciado</Button>}>
          <p className="text-xs text-ink-3 px-4 pt-3">{desc}</p>
          {data!.filter((l) => l.purpose === purpose).length === 0 ? <Empty icon={<HardDrive size={24} />} title="Nenhum local cadastrado" /> : (
            <table className="w-full text-[13px] mt-2">
              <tbody>{data!.filter((l) => l.purpose === purpose).map((l) => (
                <tr key={l.id} className="border-t border-line-2 align-top">
                  <td className="px-4 py-2.5">
                    <div className="font-medium flex items-center gap-1.5">{l.name}{l.is_default && <Badge tone="accent"><Star size={10} className="mr-1" />padrão</Badge>}</div>
                    <div className="font-mono text-[12px] text-ink-2 break-all">{l.url}</div>
                    {l.comment && <div className="text-xs text-ink-3">{l.comment}</div>}
                  </td>
                  <td className="py-2.5 text-ink-2 whitespace-nowrap">{TYPE_LABEL[l.type]}{l.options?.auth === "instance" && <div className="text-[11px] text-ink-3">identidade do servidor</div>}</td>
                  <td className="py-2.5 text-xs text-ink-2">
                    {purpose === "managed" ? <>{l.catalogs?.length ?? 0} catálogo(s){l.total_bytes ? <div className="text-ink-3">{bytes(l.free_bytes)} livres de {bytes(l.total_bytes)}</div> : null}</>
                      : <>usam: {l.allowed_roles.join(", ")}</>}
                  </td>
                  <td className="py-2.5"><TestBadge ok={l.last_test_ok} message={l.last_test_message} at={l.last_tested_at} />
                    {l.last_test_ok === false && <div className="text-[11px] text-err max-w-60 mt-1">{l.last_test_message}</div>}</td>
                  <td className="px-4 py-2.5 text-right whitespace-nowrap space-x-2">
                    <button className="text-xs text-accent" onClick={() => test.mutate(l.id)}>Testar</button>
                    {purpose === "managed" && !l.is_default && <button className="text-xs text-ink-2 hover:text-ink" onClick={() => makeDefault.mutate(l.id)}>Tornar padrão</button>}
                    {purpose === "external" && <button className="text-xs text-ink-2 hover:text-ink" onClick={() => setEditing(l)}>Editar</button>}
                    <button className="text-xs text-ink-3 hover:text-err" onClick={() => remove.mutate(l.id)}>Remover</button>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </Card>
      ))}
      <ErrorBox error={remove.error ?? makeDefault.error} />
      {editing !== undefined && <LocationModal initial={editing && !editing.__new ? editing : null} onClose={() => setEditing(undefined)} targets={cfg.targets} target={cfg.settings.deployment.target}
        key={editing?.id ?? (editing?.__new ? "new-managed" : "new")} />}
    </div>
  );
}

// ------------------------------------------------------------------ conexões

function ConnectionModal({ initial, onClose }: { initial: any | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [f, setF] = useState<any>(initial ? { ...initial, password: "" } : { name: "", type: "postgres", options: { host: "", port: 5432, database: "", user: "" }, password: "", allowed_roles: ["admin", "engineer"], comment: "" });
  const opt = (patch: any) => setF({ ...f, options: { ...f.options, ...patch } });
  const save = useMutation({
    mutationFn: () => (initial ? put(`/api/admin/connections/${initial.id}`, f) : post("/api/admin/connections", f)),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["connections"] }); onClose(); },
  });
  return (
    <Modal open wide onClose={onClose} title={initial ? `Editar ${initial.name}` : "Nova conexão de banco"}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Salvar</Button></>}>
      <div className="grid sm:grid-cols-2 gap-3">
        <Field label="Nome"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="erp-producao" /></Field>
        <Field label="Banco"><Select value={f.type} onChange={(e) => { setF({ ...f, type: e.target.value }); opt({ port: e.target.value === "postgres" ? 5432 : 3306 }); }}>
          <option value="postgres">PostgreSQL</option><option value="mysql">MySQL / MariaDB</option></Select></Field>
      </div>
      <div className="grid sm:grid-cols-[1fr_100px] gap-3">
        <Field label="Host"><Input value={f.options.host} onChange={(e) => opt({ host: e.target.value })} placeholder="erp.cluster-xyz.sa-east-1.rds.amazonaws.com" className="font-mono" /></Field>
        <Field label="Porta"><Input type="number" value={f.options.port} onChange={(e) => opt({ port: Number(e.target.value) })} /></Field>
      </div>
      <div className="grid sm:grid-cols-3 gap-3">
        <Field label="Database"><Input value={f.options.database} onChange={(e) => opt({ database: e.target.value })} /></Field>
        <Field label="Usuário (somente leitura)"><Input value={f.options.user} onChange={(e) => opt({ user: e.target.value })} /></Field>
        <Field label="Senha" hint={initial ? "Vazio mantém a senha atual" : undefined}><Input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} autoComplete="off" /></Field>
      </div>
      <Field label="Descrição"><Input value={f.comment} onChange={(e) => setF({ ...f, comment: e.target.value })} /></Field>
      <p className="text-xs text-ink-3">A conexão é aberta em modo somente leitura. Recomende ao cliente um usuário com SELECT apenas nas tabelas que serão ingeridas.</p>
      <ErrorBox error={save.error} />
    </Modal>
  );
}

export function Connections() {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["connections"], queryFn: () => get<any[]>("/api/admin/connections") });
  const [editing, setEditing] = useState<any | null | undefined>(undefined);
  const test = useMutation({ mutationFn: (id: number) => post(`/api/admin/connections/${id}/test`), onSuccess: () => qc.invalidateQueries({ queryKey: ["connections"] }) });
  const remove = useMutation({ mutationFn: (id: number) => del(`/api/admin/connections/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["connections"] }) });
  if (isLoading) return <Spinner />;
  return (
    <Card title="Conexões de banco de dados" padded={false} actions={<Button size="sm" variant="primary" icon={<Plus size={12} />} onClick={() => setEditing(null)}>Nova conexão</Button>}>
      {data!.length === 0 ? <Empty icon={<Database size={24} />} title="Nenhuma conexão">Cadastre os bancos transacionais do cliente (ERP, CRM…) para ingerir tabelas completas ou incrementais.</Empty> : (
        <table className="w-full text-[13px]"><tbody>{data!.map((c) => (
          <tr key={c.id} className="border-b border-line-2 last:border-0 align-top">
            <td className="px-4 py-2.5"><div className="font-medium">{c.name}</div><div className="font-mono text-[12px] text-ink-2">{c.type}://{c.options.user}@{c.options.host}:{c.options.port}/{c.options.database}</div></td>
            <td className="py-2.5 text-xs text-ink-2">usam: {c.allowed_roles.join(", ")}</td>
            <td className="py-2.5"><TestBadge ok={c.last_test_ok} message={c.last_test_message} at={c.last_tested_at} />
              {c.last_test_ok === false && <div className="text-[11px] text-err max-w-72 mt-1">{c.last_test_message}</div>}</td>
            <td className="px-4 py-2.5 text-right whitespace-nowrap space-x-2">
              <button className="text-xs text-accent" onClick={() => test.mutate(c.id)}>{test.isPending && test.variables === c.id ? "Testando…" : "Testar"}</button>
              <button className="text-xs text-ink-2 hover:text-ink" onClick={() => setEditing(c)}>Editar</button>
              <button className="text-xs text-ink-3 hover:text-err" onClick={() => remove.mutate(c.id)}>Remover</button>
            </td>
          </tr>
        ))}</tbody></table>
      )}
      {editing !== undefined && <ConnectionModal initial={editing} onClose={() => setEditing(undefined)} key={editing?.id ?? "new"} />}
    </Card>
  );
}

// ------------------------------------------------------------------ backups

export function Backups() {
  const qc = useQueryClient();
  const toast = useToast();
  const { data: cfg } = useConfig();
  const locations = useQuery({ queryKey: ["locations"], queryFn: () => get<any[]>("/api/admin/locations") });
  const runs = useQuery({ queryKey: ["backups"], queryFn: () => get<any[]>("/api/admin/backups") });
  const run = useMutation({ mutationFn: () => post<any>("/api/admin/backups"), onSuccess: (r) => { qc.invalidateQueries({ queryKey: ["backups"] }); toast(`Backup concluído: ${r.message}`); } });
  if (!cfg) return <Spinner />;
  const dirs = (locations.data ?? []).filter((l) => l.type === "local" && l.purpose === "external");
  return (
    <div className="space-y-4">
      <SectionForm title="Backups automáticos" section="backup" initial={cfg.settings.backup}
        description="Copia catálogos (de forma consistente), metastore e, opcionalmente, volumes para um diretório fora do disco principal: NFS, outro disco, ou bucket montado (s3fs/mountpoint-s3, blobfuse2, gcsfuse).">
        {(v, set) => <>
          <div className="grid sm:grid-cols-4 gap-3 items-end">
            <Field label="Destino"><Select value={v.location_id ?? ""} onChange={(e) => set({ location_id: e.target.value ? Number(e.target.value) : null })}>
              <option value="">Escolha um local</option>{dirs.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</Select></Field>
            <Field label="Agendamento (cron UTC)"><Input value={v.cron} onChange={(e) => set({ cron: e.target.value })} className="font-mono" /></Field>
            <Field label="Manter os últimos"><Input type="number" value={v.retain} onChange={(e) => set({ retain: Number(e.target.value) })} /></Field>
            <label className="flex items-center gap-2 text-[13px] h-8"><input type="checkbox" checked={v.include_volumes} onChange={(e) => set({ include_volumes: e.target.checked })} /> Incluir volumes</label>
          </div>
          <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={v.enabled} onChange={(e) => set({ enabled: e.target.checked })} /> Backups automáticos ativos</label>
          {dirs.length === 0 && <p className="text-xs text-warn">Cadastre primeiro um local externo do tipo diretório em Armazenamento.</p>}
          {v.enabled && v.next_run_at && <p className="text-xs text-ink-3">Próximo backup: {dateTime(v.next_run_at)}</p>}
        </>}
      </SectionForm>
      <Card title="Histórico" padded={false} actions={<Button size="sm" loading={run.isPending} onClick={() => run.mutate()}>Fazer backup agora</Button>}>
        <ErrorBox error={run.error} />
        {(runs.data ?? []).length === 0 ? <Empty title="Nenhum backup ainda" /> : (
          <table className="w-full text-[13px]"><tbody>{runs.data!.map((b) => (
            <tr key={b.id} className="border-b border-line-2 last:border-0 align-top">
              <td className="px-4 py-2"><Badge tone={b.status === "SUCCESS" ? "ok" : b.status === "FAILED" ? "err" : "neutral"}>{b.status}</Badge></td>
              <td className="py-2"><div className="font-mono text-[12px] break-all">{b.path || "—"}</div><div className="text-xs text-ink-3">{b.message}</div></td>
              <td className="py-2 text-ink-2 tabular whitespace-nowrap">{b.size_bytes ? bytes(b.size_bytes) : ""}</td>
              <td className="px-4 py-2 text-right text-ink-3 whitespace-nowrap">{b.trigger === "schedule" ? "agendado" : b.triggered_by} · {dateTime(b.started_at)}</td>
            </tr>
          ))}</tbody></table>
        )}
      </Card>
    </div>
  );
}
