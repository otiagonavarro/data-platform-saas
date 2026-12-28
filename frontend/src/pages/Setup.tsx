import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, Cloud, Server } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Strata } from "../components/Strata";
import { Button, cx, ErrorBox, Field, Input, Select, Spinner } from "../components/ui";
import { api, get, setToken } from "../lib/api";

export interface Presets {
  targets: Record<string, { label: string; description: string; managed_storage_hint: string; object_storage: string[]; object_storage_note: string; ai_providers: string[]; regions: string[] }>;
  ai_providers: Record<string, { label: string; default_model: string; fields?: string[]; note?: string }>;
  sizes: string[];
}

const STEPS = ["Organização", "Onde a plataforma roda", "Armazenamento", "Catálogo inicial", "Assistente de IA", "Administrador"];
const TARGET_ICON: Record<string, ReactNode> = { on_premise: <Server size={18} />, aws: <Cloud size={18} />, azure: <Cloud size={18} />, gcp: <Cloud size={18} /> };

export function AiFields({ presets, target, value, onChange, hasKey }: {
  presets: Presets; target: string; value: Record<string, string>; onChange: (v: Record<string, string>) => void; hasKey?: boolean;
}) {
  const recommended = presets.targets[target]?.ai_providers ?? Object.keys(presets.ai_providers);
  const all = [...recommended, ...Object.keys(presets.ai_providers).filter((p) => !recommended.includes(p))];
  const provider = presets.ai_providers[value.provider] ?? presets.ai_providers.disabled;
  const regions = presets.targets[target]?.regions ?? [];
  return (
    <div className="space-y-4">
      <div className="grid gap-2 sm:grid-cols-2">
        {all.map((p) => (
          <button key={p} type="button" onClick={() => onChange({ ...value, provider: p, model: presets.ai_providers[p].default_model })}
            className={cx("text-left rounded-md border px-3 py-2.5 transition-colors", value.provider === p ? "border-accent bg-accent-soft" : "border-line hover:border-ink-3 bg-panel")}>
            <div className="text-[13px] font-medium">{presets.ai_providers[p].label}</div>
            {recommended.includes(p) && p !== "disabled" && recommended.indexOf(p) === 0 && <div className="text-[11px] text-accent mt-0.5">Recomendado para {presets.targets[target]?.label}</div>}
          </button>
        ))}
      </div>
      {provider.note && <p className="text-xs text-ink-2">{provider.note}</p>}
      {value.provider !== "disabled" && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Modelo"><Input value={value.model ?? ""} onChange={(e) => onChange({ ...value, model: e.target.value })} className="font-mono" /></Field>
          {provider.fields?.includes("region") && (
            <Field label="Região">{regions.length ? (
              <Select value={value.region ?? ""} onChange={(e) => onChange({ ...value, region: e.target.value })}><option value="">Escolha</option>{regions.map((r) => <option key={r}>{r}</option>)}</Select>
            ) : <Input value={value.region ?? ""} onChange={(e) => onChange({ ...value, region: e.target.value })} />}</Field>
          )}
          {provider.fields?.includes("project_id") && <Field label="Projeto GCP"><Input value={value.project_id ?? ""} onChange={(e) => onChange({ ...value, project_id: e.target.value })} /></Field>}
          {provider.fields?.includes("resource") && <Field label="Recurso do Foundry"><Input value={value.resource ?? ""} onChange={(e) => onChange({ ...value, resource: e.target.value })} /></Field>}
          {provider.fields?.includes("api_key") && (
            <Field label="Chave de API" hint={hasKey ? "Já existe uma chave gravada. Deixe vazio para mantê-la." : "Gravada cifrada; nunca é exibida de volta."}>
              <Input type="password" value={value.api_key ?? ""} onChange={(e) => onChange({ ...value, api_key: e.target.value })} autoComplete="off" />
            </Field>
          )}
        </div>
      )}
    </div>
  );
}

export function SetupPage({ requiresToken, defaultPath, onDone }: { requiresToken: boolean; defaultPath: string; onDone: () => void }) {
  const { data: presets } = useQuery({ queryKey: ["presets"], queryFn: () => get<Presets>("/api/setup/presets") });
  const [step, setStep] = useState(0);
  const [org, setOrg] = useState({ name: "", domain: "" });
  const [deployment, setDeployment] = useState({ target: "on_premise", region: "", environment: "production" });
  const [storagePath, setStoragePath] = useState(defaultPath);
  const [catalog, setCatalog] = useState({ name: "", medallion: true });
  const [catalogTouched, setCatalogTouched] = useState(false);
  const [ai, setAi] = useState<Record<string, string>>({ provider: "disabled" });
  const [admin, setAdmin] = useState({ name: "", email: "", password: "" });
  const [demo, setDemo] = useState(false);
  const [setupToken, setSetupToken] = useState("");

  useEffect(() => {
    // segue o nome da organização até o administrador editar o campo
    if (!catalogTouched) setCatalog((c) => ({ ...c, name: org.name.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 30) }));
  }, [org.name, catalogTouched]);

  const submit = useMutation({
    mutationFn: () => api<{ token: string }>("/api/setup", {
      method: "POST", headers: requiresToken ? { "X-Setup-Token": setupToken } : undefined,
      body: { organization: org, admin, deployment, storage_path: storagePath, catalog, ai, demo },
    }),
    onSuccess: (r) => { setToken(r.token); onDone(); },
  });

  if (!presets) return <Spinner label="Preparando o assistente de configuração…" />;
  const target = presets.targets[deployment.target];
  const canNext = [
    !!org.name,
    !!deployment.target && (!target.regions.length || !!deployment.region),
    storagePath.startsWith("/"),
    !catalog.name || /^[a-z_][a-z0-9_]*$/.test(catalog.name),
    true,
    !!admin.email && admin.password.length >= 10 && (!requiresToken || !!setupToken),
  ][step];

  return (
    <div className="min-h-full grid lg:grid-cols-[320px_1fr] bg-bg">
      <aside className="bg-rail text-rail-ink p-8 flex flex-col">
        <div className="flex items-center gap-2.5 mb-10">
          <span className="flex flex-col gap-[3px] w-5"><span className="h-[4px] rounded-sm bg-gold" /><span className="h-[4px] rounded-sm bg-silver" /><span className="h-[4px] rounded-sm bg-bronze" /></span>
          <span className="font-display font-bold text-[17px] text-white">Lakeforge</span>
        </div>
        <div className="text-xs uppercase tracking-[0.08em] text-rail-ink/60 mb-3">Configuração da instalação</div>
        <ol className="space-y-1">
          {STEPS.map((s, i) => (
            <li key={s}>
              <button onClick={() => i < step && setStep(i)} disabled={i > step}
                className={cx("flex items-center gap-3 w-full text-left h-9 rounded-md px-2 text-[13px]", i === step ? "bg-rail-hover text-white" : i < step ? "hover:bg-rail-hover" : "opacity-50")}>
                <span className={cx("size-5 rounded-full grid place-items-center text-[11px] font-medium border", i < step ? "bg-ok border-transparent text-white" : i === step ? "border-white text-white" : "border-rail-ink/40")}>
                  {i < step ? <Check size={11} /> : i + 1}
                </span>
                {s}
              </button>
            </li>
          ))}
        </ol>
        <p className="mt-auto text-xs leading-relaxed text-rail-ink/70 pt-8">Tudo aqui pode ser ajustado depois em Administração, exceto o armazenamento gerenciado inicial, onde os catálogos passam a viver.</p>
      </aside>
      <main className="p-6 sm:p-12 max-w-3xl w-full">
        <div className="text-xs text-ink-3 mb-1 tabular">Etapa {step + 1} de {STEPS.length}</div>
        <h1 className="font-display text-[30px] font-bold tracking-tight mb-6">{STEPS[step]}</h1>

        {step === 0 && (
          <div className="space-y-4 max-w-md">
            <Field label="Nome da organização"><Input value={org.name} onChange={(e) => setOrg({ ...org, name: e.target.value })} autoFocus placeholder="ACME Varejo" /></Field>
            <Field label="Domínio de e-mail" hint="Só e-mails deste domínio poderão ter conta. Deixe vazio para não restringir."><Input value={org.domain} onChange={(e) => setOrg({ ...org, domain: e.target.value })} placeholder="acme.com.br" /></Field>
            <Field label="Ambiente">
              <Select value={deployment.environment} onChange={(e) => setDeployment({ ...deployment, environment: e.target.value })}>
                <option value="production">Produção</option><option value="staging">Homologação</option><option value="development">Desenvolvimento</option>
              </Select>
            </Field>
          </div>
        )}

        {step === 1 && (
          <div className="space-y-5">
            <div className="grid gap-3 sm:grid-cols-2">
              {Object.entries(presets.targets).map(([id, t]) => (
                <button key={id} onClick={() => { setDeployment({ ...deployment, target: id, region: t.regions[0] ?? "" }); setAi({ provider: t.ai_providers[0], model: presets.ai_providers[t.ai_providers[0]].default_model, region: t.regions[0] ?? "" }); }}
                  className={cx("text-left rounded-lg border p-4 transition-colors", deployment.target === id ? "border-accent bg-accent-soft" : "border-line bg-panel hover:border-ink-3")}>
                  <div className="flex items-center gap-2 font-medium">{TARGET_ICON[id]}{t.label}</div>
                  <p className="text-xs text-ink-2 mt-1.5 leading-relaxed">{t.description}</p>
                </button>
              ))}
            </div>
            {target.regions.length > 0 && (
              <Field label="Região principal"><Select value={deployment.region} onChange={(e) => setDeployment({ ...deployment, region: e.target.value })} className="max-w-xs">{target.regions.map((r) => <option key={r}>{r}</option>)}</Select></Field>
            )}
            <div className="rounded-md border border-line bg-panel p-4 text-[13px] space-y-1.5">
              <div><span className="text-ink-3">Armazenamento gerenciado:</span> {target.managed_storage_hint}</div>
              <div><span className="text-ink-3">Origens de dados:</span> {target.object_storage_note}</div>
              <div><span className="text-ink-3">Claude:</span> {target.ai_providers.filter((p) => p !== "disabled").map((p) => presets.ai_providers[p].label).join(" ou ")}</div>
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="space-y-4 max-w-xl">
            <p className="text-ink-2 text-[13px] leading-relaxed">Catálogos e volumes ficam num disco montado neste servidor. Em produção use um volume dedicado e persistente — {target.managed_storage_hint}. Buckets e bancos de origem são cadastrados depois, em Administração.</p>
            <Field label="Caminho do armazenamento gerenciado" hint="O servidor precisa ter permissão de escrita. A plataforma cria as pastas catalogs/ e volumes/ dentro dele.">
              <Input value={storagePath} onChange={(e) => setStoragePath(e.target.value)} className="font-mono" />
            </Field>
          </div>
        )}

        {step === 3 && (
          <div className="space-y-4 max-w-md">
            <Field label="Nome do catálogo principal" hint="Letras minúsculas, números e _. Deixe vazio para criar depois."><Input value={catalog.name} onChange={(e) => { setCatalogTouched(true); setCatalog({ ...catalog, name: e.target.value.toLowerCase() }); }} className="font-mono" /></Field>
            <label className="flex items-start gap-2.5 text-[13px]">
              <input type="checkbox" className="mt-1" checked={catalog.medallion} onChange={(e) => setCatalog({ ...catalog, medallion: e.target.checked })} />
              <span>Criar a arquitetura medallion: schemas <code className="font-mono">bronze</code>, <code className="font-mono">silver</code> e <code className="font-mono">gold</code>, e um volume <code className="font-mono">bronze.landing</code> para arquivos recebidos.</span>
            </label>
            {catalog.medallion && catalog.name && (
              <div className="rounded-md border border-line bg-panel p-3 space-y-1.5 font-mono text-[12.5px]">
                {(["gold", "silver", "bronze"] as const).map((l) => <div key={l} className="flex items-center gap-2"><Strata layer={l} />{catalog.name}.{l}</div>)}
              </div>
            )}
            <label className="flex items-start gap-2.5 text-[13px]">
              <input type="checkbox" className="mt-1" checked={demo} onChange={(e) => setDemo(e.target.checked)} />
              <span>Carregar também o catálogo <code className="font-mono">demo</code> (e-commerce de exemplo com notebooks, workflows e dashboard) para treinamento. Pode ser removido depois.</span>
            </label>
          </div>
        )}

        {step === 4 && <AiFields presets={presets} target={deployment.target} value={ai} onChange={setAi} />}

        {step === 5 && (
          <div className="space-y-4 max-w-md">
            <Field label="Seu nome"><Input value={admin.name} onChange={(e) => setAdmin({ ...admin, name: e.target.value })} /></Field>
            <Field label="E-mail" hint={org.domain ? `Precisa ser @${org.domain}` : undefined}><Input type="email" value={admin.email} onChange={(e) => setAdmin({ ...admin, email: e.target.value })} autoComplete="username" /></Field>
            <Field label="Senha" hint="Pelo menos 10 caracteres."><Input type="password" value={admin.password} onChange={(e) => setAdmin({ ...admin, password: e.target.value })} autoComplete="new-password" /></Field>
            {requiresToken && <Field label="Token de setup" hint="Valor de LF_SETUP_TOKEN definido na implantação (o Helm chart exibe como obtê-lo)."><Input value={setupToken} onChange={(e) => setSetupToken(e.target.value)} className="font-mono" /></Field>}
            <div className="rounded-md border border-line bg-panel p-4 text-[13px] space-y-1">
              <div className="font-medium mb-1">Resumo</div>
              <div><span className="text-ink-3">Organização:</span> {org.name}{org.domain && ` · @${org.domain}`}</div>
              <div><span className="text-ink-3">Destino:</span> {target.label}{deployment.region && ` · ${deployment.region}`} · {deployment.environment}</div>
              <div><span className="text-ink-3">Armazenamento:</span> <span className="font-mono">{storagePath}</span></div>
              <div><span className="text-ink-3">Catálogo:</span> {catalog.name || "nenhum"}{catalog.medallion && catalog.name ? " (medallion)" : ""}{demo ? " + demo" : ""}</div>
              <div><span className="text-ink-3">IA:</span> {presets.ai_providers[ai.provider].label}{ai.model ? ` · ${ai.model}` : ""}</div>
            </div>
            <ErrorBox error={submit.error} />
          </div>
        )}

        <div className="flex gap-2 mt-8">
          {step > 0 && <Button onClick={() => setStep(step - 1)}>Voltar</Button>}
          {step < STEPS.length - 1
            ? <Button variant="primary" disabled={!canNext} onClick={() => setStep(step + 1)}>Continuar</Button>
            : <Button variant="primary" disabled={!canNext} loading={submit.isPending} onClick={() => submit.mutate()}>Configurar a plataforma</Button>}
        </div>
      </main>
    </div>
  );
}
