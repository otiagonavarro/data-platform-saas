import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Card, cx, Empty, PageHeader, Select, Spinner, StatusPill } from "../components/ui";
import { get } from "../lib/api";
import { useAuth } from "../lib/auth";
import { dateTime, duration, num } from "../lib/format";

export function HistoryPage() {
  const { user } = useAuth();
  const [status, setStatus] = useState("");
  const [source, setSource] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const { data, isLoading } = useQuery({
    queryKey: ["history", status, source],
    queryFn: () => get<any[]>(`/api/sql/history?limit=300${status ? `&status=${status}` : ""}${source ? `&source=${source}` : ""}`),
    refetchInterval: 10_000,
  });
  return (
    <>
      <PageHeader title="Histórico de consultas" description={user?.role === "admin" ? "Todas as consultas do workspace, de qualquer origem." : "Suas consultas, de qualquer origem."}
        actions={<>
          <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-auto" aria-label="Status"><option value="">Todos os status</option><option value="FINISHED">Concluídas</option><option value="FAILED">Com erro</option><option value="CANCELED">Canceladas</option></Select>
          <Select value={source} onChange={(e) => setSource(e.target.value)} className="w-auto" aria-label="Origem"><option value="">Todas as origens</option><option value="sql_editor">Editor SQL</option><option value="notebook">Notebooks</option><option value="job">Workflows</option><option value="dashboard">Dashboards</option><option value="ingest">Ingestão</option></Select>
        </>} />
      <Card padded={false}>
        {isLoading ? <Spinner /> : !data?.length ? <Empty title="Nenhuma consulta com esses filtros" /> : (
          <table className="w-full text-[13px]">
            <thead className="text-xs text-ink-3"><tr className="border-b border-line-2"><th className="text-left font-medium px-4 py-2">Consulta</th><th className="text-left font-medium">Status</th><th className="text-left font-medium hidden md:table-cell">Origem</th><th className="text-left font-medium hidden lg:table-cell">Usuário</th><th className="text-right font-medium">Duração</th><th className="text-right font-medium hidden sm:table-cell">Linhas</th><th className="text-right font-medium px-4">Quando</th></tr></thead>
            <tbody>
              {data.map((q) => (
                <tr key={q.id} className="border-b border-line-2 last:border-0 align-top hover:bg-panel-2 cursor-pointer" onClick={() => setOpen(open === q.id ? null : q.id)}>
                  <td className="px-4 py-2 max-w-[520px]">
                    <div className={cx("font-mono text-[12px]", open === q.id ? "whitespace-pre-wrap" : "truncate")}>{q.sql}</div>
                    {open === q.id && q.error && <div className="text-err text-xs mt-2 font-mono whitespace-pre-wrap">{q.error}</div>}
                    {open === q.id && <Link to={`/sql?history=${q.id}`} className="text-xs text-accent mt-2 inline-block" onClick={(e) => e.stopPropagation()}>Abrir no editor</Link>}
                  </td>
                  <td className="py-2"><StatusPill status={q.status === "FINISHED" ? "SUCCESS" : q.status} /></td>
                  <td className="py-2 hidden md:table-cell"><Badge>{q.source}</Badge></td>
                  <td className="py-2 text-ink-2 hidden lg:table-cell">{q.user}</td>
                  <td className="py-2 text-right tabular text-ink-2">{duration(q.duration_ms)}</td>
                  <td className="py-2 text-right tabular text-ink-2 hidden sm:table-cell">{num(q.row_count)}</td>
                  <td className="px-4 py-2 text-right text-ink-3 whitespace-nowrap">{dateTime(q.started_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
