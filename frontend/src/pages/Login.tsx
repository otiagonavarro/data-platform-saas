import { useState } from "react";
import { Button, ErrorBox, Field, Input } from "../components/ui";
import { useAuth } from "../lib/auth";

const DEMO = [
  { email: "admin@lakeforge.dev", role: "Administrador" },
  { email: "engenharia@lakeforge.dev", role: "Engenharia de dados" },
  { email: "analista@lakeforge.dev", role: "Análise / BI" },
];

export function LoginPage() {
  const { login } = useAuth();
  const [email, setEmail] = useState("admin@lakeforge.dev");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      await login(email, password);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-full grid lg:grid-cols-[1.1fr_1fr] bg-bg">
      <div className="hidden lg:flex flex-col justify-between bg-rail text-rail-ink p-12 relative overflow-hidden">
        <div className="font-display font-bold text-white text-xl tracking-tight">Lakeforge</div>
        <div className="space-y-3 relative z-10">
          {[
            { c: "bg-gold", label: "Ouro", text: "Métricas prontas para o negócio" },
            { c: "bg-silver", label: "Prata", text: "Dados limpos, validados e conformados" },
            { c: "bg-bronze", label: "Bronze", text: "Tudo o que chega, como chegou" },
          ].map((s, i) => (
            <div key={s.label} className="flex items-center gap-5" style={{ marginLeft: i * 28 }}>
              <div className={`${s.c} h-10 rounded-sm`} style={{ width: 280 - i * 40 }} />
              <div>
                <div className="text-white text-sm font-medium">{s.label}</div>
                <div className="text-xs text-rail-ink/70">{s.text}</div>
              </div>
            </div>
          ))}
        </div>
        <p className="max-w-md text-[15px] leading-relaxed text-rail-ink/85">
          Ingestão, notebooks, SQL, workflows, qualidade e governança no mesmo lugar — cada camada do seu lakehouse com dono, linhagem e histórico.
        </p>
      </div>
      <div className="flex items-center justify-center p-6">
        <form onSubmit={submit} className="w-full max-w-sm space-y-5">
          <div>
            <h1 className="font-display text-3xl font-bold tracking-tight">Entrar no workspace</h1>
            <p className="text-ink-2 mt-1">Use sua conta do Lakeforge.</p>
          </div>
          <Field label="E-mail">
            <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required />
          </Field>
          <Field label="Senha">
            <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
          </Field>
          <ErrorBox error={error} />
          <Button variant="primary" className="w-full h-9" loading={loading} type="submit">Entrar</Button>
          <div className="rounded-md border border-line bg-panel p-3 text-xs text-ink-2 space-y-1.5">
            <div className="font-medium text-ink">Contas de demonstração · senha <code className="font-mono">lakeforge123</code></div>
            {DEMO.map((d) => (
              <button type="button" key={d.email} onClick={() => { setEmail(d.email); setPassword("lakeforge123"); }}
                className="flex w-full justify-between hover:text-accent">
                <span className="font-mono">{d.email}</span><span className="text-ink-3">{d.role}</span>
              </button>
            ))}
          </div>
        </form>
      </div>
    </div>
  );
}
