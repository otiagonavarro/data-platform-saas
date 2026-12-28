import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, KeyRound } from "lucide-react";
import { useState } from "react";
import { Button, Card, Empty, ErrorBox, Field, Input, PageHeader, Select, useToast } from "../components/ui";
import { del, get, post } from "../lib/api";
import { ago, dateTime } from "../lib/format";

export function SettingsPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [days, setDays] = useState("90");
  const [created, setCreated] = useState<string | null>(null);
  const { data = [] } = useQuery({ queryKey: ["tokens"], queryFn: () => get<any[]>("/api/auth/tokens") });
  const create = useMutation({
    mutationFn: () => post<{ token: string }>("/api/auth/tokens", { name, days: days ? Number(days) : null }),
    onSuccess: (t) => { setCreated(t.token); setName(""); qc.invalidateQueries({ queryKey: ["tokens"] }); },
  });
  const revoke = useMutation({ mutationFn: (id: number) => del(`/api/auth/tokens/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["tokens"] }) });
  const origin = window.location.origin;
  return (
    <>
      <PageHeader title="Tokens de acesso" description="Tokens pessoais autenticam scripts, CI e ferramentas externas na API REST com as suas permissões." />
      <div className="grid gap-4 lg:grid-cols-[1fr_380px]">
        <Card title="Seus tokens" padded={false}>
          {data.length === 0 ? <Empty icon={<KeyRound size={26} />} title="Nenhum token criado" /> : (
            <table className="w-full text-[13px]">
              <thead className="text-xs text-ink-3"><tr className="border-b border-line-2"><th className="text-left font-medium px-4 py-2">Nome</th><th className="text-left font-medium">Prefixo</th><th className="text-left font-medium">Expira</th><th className="text-left font-medium">Último uso</th><th /></tr></thead>
              <tbody>{data.map((t) => (
                <tr key={t.id} className="border-b border-line-2 last:border-0">
                  <td className="px-4 py-2 font-medium">{t.name}</td><td className="font-mono text-[12px] text-ink-2">{t.prefix}…</td>
                  <td className="text-ink-2">{t.expires_at ? dateTime(t.expires_at) : "nunca"}</td><td className="text-ink-3">{ago(t.last_used_at)}</td>
                  <td className="px-4 text-right"><button onClick={() => revoke.mutate(t.id)} className="text-xs text-ink-3 hover:text-err">Revogar</button></td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </Card>
        <Card title="Gerar token">
          <div className="space-y-3">
            <Field label="Descrição"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="pipeline de CI" /></Field>
            <Field label="Validade"><Select value={days} onChange={(e) => setDays(e.target.value)}><option value="30">30 dias</option><option value="90">90 dias</option><option value="365">1 ano</option><option value="">Sem expiração</option></Select></Field>
            <Button variant="primary" disabled={!name} loading={create.isPending} onClick={() => create.mutate()}>Gerar token</Button>
            <ErrorBox error={create.error} />
            {created && (
              <div className="rounded-md bg-ok-soft p-3 space-y-2">
                <div className="text-xs text-ok font-medium">Copie agora — o token não será exibido de novo.</div>
                <div className="flex gap-2"><code className="flex-1 font-mono text-[11px] break-all">{created}</code>
                  <button onClick={() => { navigator.clipboard.writeText(created); toast("Token copiado"); }} aria-label="Copiar token"><Copy size={14} /></button></div>
              </div>
            )}
          </div>
          <pre className="mt-4 bg-panel-2 border border-line rounded p-3 text-[11px] font-mono whitespace-pre-wrap text-ink-2">{`curl -X POST ${origin}/api/sql/execute \\
  -H "Authorization: Bearer $LAKEFORGE_TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{"sql": "SELECT * FROM demo.gold.daily_revenue LIMIT 5"}'`}</pre>
        </Card>
      </div>
    </>
  );
}
