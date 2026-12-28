import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play, Plus, ShieldCheck, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Badge, Button, Card, cx, Empty, ErrorBox, Field, Input, Modal, PageHeader, Select, Spinner, Textarea, useToast } from "../components/ui";
import { del, get, patch, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, dateTime } from "../lib/format";

function Score({ score }: { score: number | null }) {
  if (score === null) return <span className="text-ink-3">—</span>;
  const pct = Math.round(score * 100);
  return (
    <span className="inline-flex items-center gap-2">
      <span className="w-16 h-1.5 bg-panel-2 rounded-full overflow-hidden"><span className={cx("block h-full rounded-full", pct === 100 ? "bg-ok" : pct >= 70 ? "bg-warn" : "bg-err")} style={{ width: `${pct}%` }} /></span>
      <span className="tabular text-xs">{pct}%</span>
    </span>
  );
}

export function QualityPage() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const qc = useQueryClient();
  const toast = useToast();
  const table = params.get("table");
  const [adding, setAdding] = useState(false);
  const [history, setHistory] = useState<any | null>(null);
  const summary = useQuery({ queryKey: ["quality-summary"], queryFn: () => get<any[]>("/api/quality/summary") });
  const rules = useQuery({ queryKey: ["rules", table ?? "all"], queryFn: () => get<any[]>(`/api/quality/rules${table ? `?table=${table}` : ""}`) });
  const results = useQuery({ queryKey: ["rule-results", history?.id], queryFn: () => get<any[]>(`/api/quality/rules/${history.id}/results`), enabled: !!history });
  const refresh = () => { qc.invalidateQueries({ queryKey: ["rules"] }); qc.invalidateQueries({ queryKey: ["quality-summary"] }); };
  const run = useMutation({ mutationFn: () => post<any[]>("/api/quality/run", table ? { table } : {}), onSuccess: (r) => { refresh(); toast(`${r.length} expectativas avaliadas`); } });
  const toggle = useMutation({ mutationFn: (r: any) => patch(`/api/quality/rules/${r.id}?enabled=${!r.enabled}`), onSuccess: refresh });
  const remove = useMutation({ mutationFn: (id: number) => del(`/api/quality/rules/${id}`), onSuccess: refresh });
  const canEdit = user?.role !== "analyst";
  return (
    <>
      <PageHeader title="Qualidade de dados" description="Expectativas sobre as tabelas — nulos, unicidade, intervalos, valores aceitos, volume e atualização. Rodam sob demanda ou dentro de workflows."
        actions={<>
          <Button icon={<Play size={14} />} loading={run.isPending} onClick={() => run.mutate()}>{table ? "Avaliar esta tabela" : "Avaliar todas"}</Button>
          {canEdit && <Button variant="primary" icon={<Plus size={14} />} onClick={() => setAdding(true)}>Nova expectativa</Button>}
        </>} />
      <div className="grid gap-4 lg:grid-cols-[340px_1fr]">
        <Card title="Saúde por tabela" padded={false}>
          {summary.isLoading ? <Spinner /> : (
            <ul>
              <li><button onClick={() => setParams({})} className={cx("w-full text-left px-4 py-2 text-[13px] border-b border-line-2", !table && "bg-accent-soft font-medium")}>Todas as tabelas</button></li>
              {(summary.data ?? []).map((t) => (
                <li key={t.table}>
                  <button onClick={() => setParams({ table: t.table })} className={cx("w-full text-left px-4 py-2.5 border-b border-line-2 last:border-0 hover:bg-panel-2", table === t.table && "bg-accent-soft")}>
                    <div className="font-mono text-[12px] truncate">{t.table}</div>
                    <div className="flex items-center justify-between mt-1">
                      <Score score={t.score} />
                      <span className="text-[11px] text-ink-3">{t.failing ? <span className="text-err">{t.failing} falha(s)</span> : t.warnings ? <span className="text-warn">{t.warnings} aviso(s)</span> : `${t.rules} regras`}</span>
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title={table ? <span className="font-mono">{table}</span> : "Todas as expectativas"} padded={false}
          actions={table && <Link to={`/catalog/${table}`} className="text-xs text-accent">Abrir no catálogo</Link>}>
          {rules.isLoading ? <Spinner /> : (rules.data ?? []).length === 0 ? (
            <Empty icon={<ShieldCheck size={28} />} title="Nenhuma expectativa" action={canEdit && <Button onClick={() => setAdding(true)}>Criar a primeira</Button>}>Expectativas descrevem o que precisa ser verdade nos dados para alguém confiar neles.</Empty>
          ) : (
            <table className="w-full text-[13px]">
              <thead className="text-xs text-ink-3"><tr className="border-b border-line-2"><th className="w-6" /><th className="text-left font-medium px-2 py-2">Expectativa</th><th className="text-left font-medium hidden md:table-cell">Resultado</th><th className="text-left font-medium">Severidade</th><th className="text-right font-medium px-4">Avaliada</th><th /></tr></thead>
              <tbody>
                {rules.data!.map((r) => (
                  <tr key={r.id} className={cx("border-b border-line-2 last:border-0 align-top", !r.enabled && "opacity-50")}>
                    <td className="pl-4 pt-3"><span className={cx("block size-2.5 rounded-full", !r.latest ? "bg-line" : r.latest.passed ? "bg-ok" : r.severity === "warn" ? "bg-warn" : "bg-err")} /></td>
                    <td className="px-2 py-2"><button onClick={() => setHistory(r)} className="font-medium hover:text-accent text-left">{r.name}</button>
                      <div className="text-[11px] text-ink-3 font-mono">{!table && `${r.table_name} · `}{r.rule_type}{r.column ? `(${r.column})` : ""}</div></td>
                    <td className="py-2 text-ink-2 hidden md:table-cell">{r.latest?.message ?? "não avaliada"}</td>
                    <td className="py-2"><Badge tone={r.severity === "fail" ? "err" : "warn"}>{r.severity === "fail" ? "falha" : "aviso"}</Badge></td>
                    <td className="px-4 py-2 text-right text-ink-3 whitespace-nowrap">{ago(r.latest?.run_at)}</td>
                    <td className="pr-3 py-2 whitespace-nowrap text-right">
                      {canEdit && <>
                        <button onClick={() => toggle.mutate(r)} className="text-xs text-ink-3 hover:text-ink mr-2">{r.enabled ? "Pausar" : "Ativar"}</button>
                        <button onClick={() => remove.mutate(r.id)} className="text-ink-3 hover:text-err" aria-label="Excluir regra"><Trash2 size={13} /></button>
                      </>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
      {adding && <RuleEditor defaultTable={table} onClose={() => { setAdding(false); refresh(); }} />}
      <Modal open={!!history} onClose={() => setHistory(null)} title={history?.name ?? ""} wide>
        {history && <>
          <pre className="bg-panel-2 border border-line rounded p-3 text-xs font-mono whitespace-pre-wrap">{history.sql}</pre>
          <div className="flex items-end gap-1 h-16">
            {[...(results.data ?? [])].reverse().map((r) => (
              <span key={r.id} title={`${dateTime(r.run_at)} · ${r.message}`} className={cx("flex-1 max-w-3 rounded-sm", r.passed ? "bg-ok h-6" : "bg-err h-14")} />
            ))}
          </div>
          <ul className="text-[13px] max-h-60 overflow-y-auto">{(results.data ?? []).map((r) => (
            <li key={r.id} className="flex justify-between py-1.5 border-b border-line-2"><span className={r.passed ? "text-ok" : "text-err"}>{r.message}</span><span className="text-ink-3 text-xs">{dateTime(r.run_at)}</span></li>
          ))}</ul>
        </>}
      </Modal>
    </>
  );
}

function RuleEditor({ defaultTable, onClose }: { defaultTable: string | null; onClose: () => void }) {
  const types = useQuery({ queryKey: ["rule-types"], queryFn: () => get<any[]>("/api/quality/rule-types") });
  const tables = useQuery({ queryKey: ["columns"], queryFn: () => get<{ table: string; columns: string[] }[]>("/api/catalog/columns") });
  const [form, setForm] = useState({ table_name: defaultTable ?? "", name: "", rule_type: "not_null", column: "", severity: "fail" });
  const [p, setP] = useState({ min: "", max: "", values: "", max_hours: "24", sql: "" });
  const cols = useMemo(() => tables.data?.find((t) => t.table === form.table_name)?.columns ?? [], [tables.data, form.table_name]);
  const needsColumn = types.data?.find((t) => t.id === form.rule_type)?.needs_column;
  const params = () => {
    switch (form.rule_type) {
      case "range": return { ...(p.min !== "" && { min: Number(p.min) }), ...(p.max !== "" && { max: Number(p.max) }) };
      case "accepted_values": return { values: p.values.split(",").map((v) => v.trim()).filter(Boolean) };
      case "row_count_min": return { min: Number(p.min || 1) };
      case "freshness": return { max_hours: Number(p.max_hours) };
      case "custom_sql": return { sql: p.sql };
      default: return {};
    }
  };
  const m = useMutation({ mutationFn: () => post("/api/quality/rules", { ...form, column: needsColumn ? form.column : null, params: params() }), onSuccess: onClose });
  return (
    <Modal open onClose={onClose} title="Nova expectativa"
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" loading={m.isPending} disabled={!form.table_name || !form.name} onClick={() => m.mutate()}>Criar e avaliar</Button></>}>
      <Field label="Tabela"><Select value={form.table_name} onChange={(e) => setForm({ ...form, table_name: e.target.value, column: "" })}><option value="">Escolha uma tabela</option>{(tables.data ?? []).map((t) => <option key={t.table}>{t.table}</option>)}</Select></Field>
      <Field label="Nome"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e-mail obrigatório" /></Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Tipo"><Select value={form.rule_type} onChange={(e) => setForm({ ...form, rule_type: e.target.value })}>{(types.data ?? []).map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}</Select></Field>
        <Field label="Severidade" hint="Falha interrompe o workflow; aviso só registra."><Select value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value })}><option value="fail">Falha</option><option value="warn">Aviso</option></Select></Field>
      </div>
      {needsColumn && <Field label="Coluna"><Select value={form.column} onChange={(e) => setForm({ ...form, column: e.target.value })}><option value="">Escolha a coluna</option>{cols.map((c) => <option key={c}>{c}</option>)}</Select></Field>}
      {form.rule_type === "range" && <div className="grid grid-cols-2 gap-3"><Field label="Mínimo"><Input type="number" value={p.min} onChange={(e) => setP({ ...p, min: e.target.value })} /></Field><Field label="Máximo"><Input type="number" value={p.max} onChange={(e) => setP({ ...p, max: e.target.value })} /></Field></div>}
      {form.rule_type === "accepted_values" && <Field label="Valores aceitos" hint="Separados por vírgula"><Input value={p.values} onChange={(e) => setP({ ...p, values: e.target.value })} placeholder="ativo, inativo" /></Field>}
      {form.rule_type === "row_count_min" && <Field label="Mínimo de linhas"><Input type="number" value={p.min} onChange={(e) => setP({ ...p, min: e.target.value })} /></Field>}
      {form.rule_type === "freshness" && <Field label="Idade máxima (horas)"><Input type="number" value={p.max_hours} onChange={(e) => setP({ ...p, max_hours: e.target.value })} /></Field>}
      {form.rule_type === "custom_sql" && <Field label="SQL" hint="Deve retornar uma única contagem de linhas inválidas. Passa quando for 0."><Textarea rows={4} value={p.sql} onChange={(e) => setP({ ...p, sql: e.target.value })} placeholder={`SELECT count(*) FROM ${form.table_name || "tabela"} WHERE …`} /></Field>}
      <ErrorBox error={m.error} />
    </Modal>
  );
}
