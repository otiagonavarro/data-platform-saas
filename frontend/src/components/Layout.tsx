import { useQuery } from "@tanstack/react-query";
import {
  Activity, BookOpen, Boxes, Cpu, Database, FileUp, FlaskConical, Gauge, History, Home, LayoutDashboard, LogOut,
  Menu, Moon, Search, ShieldCheck, Sun, Terminal, Users, Workflow, X,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { get } from "../lib/api";
import { useAuth } from "../lib/auth";
import { cx, Kbd } from "./ui";

interface NavItem { to: string; label: string; icon: ReactNode; admin?: boolean }
const NAV: { section: string; items: NavItem[] }[] = [
  { section: "", items: [{ to: "/", label: "Início", icon: <Home size={16} /> }] },
  { section: "Dados", items: [
    { to: "/catalog", label: "Catálogo", icon: <Database size={16} /> },
    { to: "/ingest", label: "Ingestão", icon: <FileUp size={16} /> },
  ] },
  { section: "Desenvolver", items: [
    { to: "/workspace", label: "Notebooks", icon: <BookOpen size={16} /> },
    { to: "/sql", label: "Editor SQL", icon: <Terminal size={16} /> },
    { to: "/history", label: "Histórico de consultas", icon: <History size={16} /> },
  ] },
  { section: "Orquestrar", items: [
    { to: "/workflows", label: "Workflows", icon: <Workflow size={16} /> },
    { to: "/compute", label: "Compute", icon: <Cpu size={16} /> },
  ] },
  { section: "Confiar", items: [
    { to: "/quality", label: "Qualidade de dados", icon: <ShieldCheck size={16} /> },
  ] },
  { section: "Analisar", items: [
    { to: "/dashboards", label: "Dashboards", icon: <LayoutDashboard size={16} /> },
    { to: "/ml", label: "Experimentos e modelos", icon: <FlaskConical size={16} /> },
  ] },
  { section: "Plataforma", items: [
    { to: "/admin", label: "Administração", icon: <Users size={16} />, admin: true },
    { to: "/settings", label: "Tokens de acesso", icon: <Gauge size={16} /> },
  ] },
];

function useTheme() {
  const [theme, setTheme] = useState<"light" | "dark" | null>(() => {
    try { return (localStorage.getItem("lakeforge.theme") as "light" | "dark" | null); } catch { return null; }
  });
  useEffect(() => {
    if (theme) document.documentElement.dataset.theme = theme;
    else delete document.documentElement.dataset.theme;
    try { if (theme) localStorage.setItem("lakeforge.theme", theme); } catch { /* sem armazenamento */ }
  }, [theme]);
  const isDark = theme === "dark" || (!theme && window.matchMedia("(prefers-color-scheme: dark)").matches);
  return { isDark, toggle: () => setTheme(isDark ? "light" : "dark") };
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5 px-4 h-14">
      <span className="flex flex-col gap-[3px] w-5" aria-hidden>
        <span className="h-[4px] rounded-sm bg-gold" />
        <span className="h-[4px] rounded-sm bg-silver" />
        <span className="h-[4px] rounded-sm bg-bronze" />
      </span>
      <span className="font-display font-bold text-[17px] tracking-tight text-white">Lakeforge</span>
    </div>
  );
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { user, logout } = useAuth();
  const { isDark, toggle } = useTheme();
  return (
    <aside className="flex flex-col h-full w-60 bg-rail text-rail-ink">
      <Brand />
      <nav className="flex-1 overflow-y-auto px-2 pb-4">
        {NAV.map((group) => {
          const items = group.items.filter((i) => !i.admin || user?.role === "admin");
          if (!items.length) return null;
          return (
            <div key={group.section} className="mt-3">
              {group.section && <div className="px-2 mb-1 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-rail-ink/55">{group.section}</div>}
              {items.map((item) => (
                <NavLink key={item.to} to={item.to} end={item.to === "/"} onClick={onNavigate}
                  className={({ isActive }) => cx("flex items-center gap-2.5 h-8 px-2 rounded-md text-[13px] transition-colors",
                    isActive ? "bg-rail-hover text-white font-medium" : "hover:bg-rail-hover hover:text-white")}>
                  {item.icon}
                  {item.label}
                </NavLink>
              ))}
            </div>
          );
        })}
      </nav>
      <div className="border-t border-white/10 p-3 flex items-center gap-2">
        <div className="size-8 rounded-full bg-rail-hover grid place-items-center text-xs font-semibold text-white">
          {user?.name.split(" ").map((p) => p[0]).slice(0, 2).join("")}
        </div>
        <div className="flex-1 min-w-0">
          <div className="text-[12.5px] text-white truncate">{user?.name}</div>
          <div className="text-[11px] text-rail-ink/70 truncate">{{ admin: "Administrador", engineer: "Engenharia", analyst: "Análise" }[user?.role ?? "analyst"]}</div>
        </div>
        <button onClick={toggle} className="p-1.5 rounded hover:bg-rail-hover" aria-label={isDark ? "Usar tema claro" : "Usar tema escuro"}>
          {isDark ? <Sun size={15} /> : <Moon size={15} />}
        </button>
        <button onClick={logout} className="p-1.5 rounded hover:bg-rail-hover" aria-label="Sair"><LogOut size={15} /></button>
      </div>
    </aside>
  );
}

const TYPE_ROUTE: Record<string, (id: string | number) => string> = {
  table: (id) => `/catalog/${id}`, notebook: (id) => `/workspace/${id}`, job: (id) => `/workflows/${id}`,
  dashboard: (id) => `/dashboards/${id}`, query: (id) => `/sql?query=${id}`,
};
const TYPE_LABEL: Record<string, string> = { table: "Tabela", notebook: "Notebook", job: "Workflow", dashboard: "Dashboard", query: "Consulta" };

function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [active, setActive] = useState(0);
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  useEffect(() => { const t = setTimeout(() => setDebounced(q), 150); return () => clearTimeout(t); }, [q]);
  useEffect(() => { if (open) { setQ(""); setActive(0); setTimeout(() => inputRef.current?.focus(), 0); } }, [open]);
  const { data = [] } = useQuery({ queryKey: ["search", debounced], queryFn: () => get<any[]>(`/api/search?q=${encodeURIComponent(debounced)}`), enabled: open && debounced.length > 1 });
  const pages = NAV.flatMap((g) => g.items).filter((i) => q && i.label.toLowerCase().includes(q.toLowerCase()))
    .map((i) => ({ type: "page", id: i.to, title: i.label, subtitle: "Ir para", go: i.to }));
  const items = [...pages, ...data.map((r) => ({ ...r, go: TYPE_ROUTE[r.type](r.id) }))];
  if (!open) return null;
  const pick = (i: number) => { const it = items[i]; if (it) { navigate(it.go); onClose(); } };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-start justify-center pt-[12vh] px-4" onMouseDown={onClose}>
      <div className="w-full max-w-xl bg-panel border border-line rounded-lg shadow-2xl overflow-hidden" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-2 px-3 border-b border-line-2">
          <Search size={16} className="text-ink-3" />
          <input ref={inputRef} value={q} onChange={(e) => { setQ(e.target.value); setActive(0); }}
            onKeyDown={(e) => {
              if (e.key === "Escape") onClose();
              if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, items.length - 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
              if (e.key === "Enter") pick(active);
            }}
            placeholder="Buscar tabelas, notebooks, workflows, dashboards…" className="flex-1 h-12 bg-transparent outline-none text-[14px]" />
        </div>
        <ul className="max-h-[50vh] overflow-y-auto py-1">
          {items.length === 0 && <li className="px-4 py-6 text-center text-sm text-ink-3">{q.length > 1 ? "Nada encontrado com esse termo." : "Digite pelo menos 2 letras."}</li>}
          {items.map((it, i) => (
            <li key={`${it.type}-${it.id}`}>
              <button onMouseEnter={() => setActive(i)} onClick={() => pick(i)}
                className={cx("w-full flex items-center justify-between gap-3 px-4 h-10 text-left", i === active && "bg-panel-2")}>
                <span className="truncate font-mono text-[13px]">{it.title}</span>
                <span className="text-[11px] text-ink-3 shrink-0">{it.type === "page" ? it.subtitle : TYPE_LABEL[it.type]}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export function Layout() {
  const [palette, setPalette] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const location = useLocation();
  const fullBleed = /^\/(sql|workspace\/\d+)/.test(location.pathname);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((p) => !p); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <div className="flex h-full">
      <div className="hidden lg:block shrink-0"><Sidebar /></div>
      {drawer && (
        <div className="fixed inset-0 z-40 lg:hidden flex" onClick={() => setDrawer(false)}>
          <div onClick={(e) => e.stopPropagation()}><Sidebar onNavigate={() => setDrawer(false)} /></div>
          <div className="flex-1 bg-black/40" />
        </div>
      )}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-12 shrink-0 flex items-center gap-3 px-4 border-b border-line bg-panel">
          <button className="lg:hidden p-1.5 -ml-1.5" onClick={() => setDrawer(true)} aria-label="Abrir menu">
            {drawer ? <X size={18} /> : <Menu size={18} />}
          </button>
          <button onClick={() => setPalette(true)}
            className="flex items-center gap-2 h-8 px-3 w-full max-w-md rounded-md border border-line bg-panel-2 text-ink-3 text-[13px] hover:border-ink-3">
            <Search size={14} /> <span className="flex-1 text-left truncate">Buscar no workspace</span> <Kbd>⌘K</Kbd>
          </button>
          <div className="flex-1" />
          <a href="/docs" target="_blank" rel="noreferrer" className="hidden sm:inline-flex items-center gap-1.5 text-[12.5px] text-ink-2 hover:text-ink">
            <Boxes size={14} /> API REST
          </a>
          <NavLink to="/compute" className="hidden sm:inline-flex items-center gap-1.5 text-[12.5px] text-ink-2 hover:text-ink">
            <Activity size={14} /> Compute
          </NavLink>
        </header>
        <main className={cx("flex-1 min-h-0", fullBleed ? "overflow-hidden" : "overflow-y-auto")}>
          {fullBleed ? <Outlet /> : <div className="max-w-[1320px] mx-auto px-4 sm:px-6 py-6"><Outlet /></div>}
        </main>
      </div>
      <CommandPalette open={palette} onClose={() => setPalette(false)} />
    </div>
  );
}
