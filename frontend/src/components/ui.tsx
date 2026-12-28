import { Loader2, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

type Variant = "primary" | "secondary" | "ghost" | "danger";

export function Button({ variant = "secondary", size = "md", loading, icon, children, className, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md"; loading?: boolean; icon?: ReactNode }) {
  const styles: Record<Variant, string> = {
    primary: "bg-accent text-accent-ink hover:brightness-110 border border-transparent",
    secondary: "bg-panel text-ink border border-line hover:bg-panel-2",
    ghost: "text-ink-2 hover:text-ink hover:bg-panel-2 border border-transparent",
    danger: "bg-panel text-err border border-line hover:bg-err-soft",
  };
  return (
    <button
      {...rest}
      disabled={rest.disabled || loading}
      className={cx(
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap",
        size === "sm" ? "h-7 px-2.5 text-xs" : "h-8 px-3 text-[13px]",
        styles[variant],
        className,
      )}
    >
      {loading ? <Loader2 size={14} className="animate-spin" /> : icon}
      {children}
    </button>
  );
}

export function Card({ title, actions, children, className, padded = true }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; padded?: boolean }) {
  return (
    <section className={cx("bg-panel border border-line rounded-lg", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 px-4 h-11 border-b border-line-2">
          <h3 className="text-[13px] font-semibold text-ink truncate">{title}</h3>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className={padded ? "p-4" : ""}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, eyebrow, description, actions }: { title: ReactNode; eyebrow?: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4 mb-6">
      <div className="min-w-0">
        {eyebrow && <div className="text-xs font-medium text-ink-3 mb-1">{eyebrow}</div>}
        <h1 className="font-display text-[28px] leading-tight font-bold tracking-tight text-ink">{title}</h1>
        {description && <p className="text-ink-2 mt-1 max-w-2xl">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

const statusStyle: Record<string, string> = {
  SUCCESS: "bg-ok-soft text-ok",
  FINISHED: "bg-ok-soft text-ok",
  RUNNING: "bg-run-soft text-run",
  STARTING: "bg-warn-soft text-warn",
  PENDING: "bg-panel-2 text-ink-2",
  FAILED: "bg-err-soft text-err",
  CANCELED: "bg-panel-2 text-ink-3",
  SKIPPED: "bg-panel-2 text-ink-3",
  TERMINATED: "bg-panel-2 text-ink-3",
};
const statusLabel: Record<string, string> = {
  SUCCESS: "Sucesso", FINISHED: "Concluído", RUNNING: "Executando", STARTING: "Iniciando", PENDING: "Na fila",
  FAILED: "Falhou", CANCELED: "Cancelado", SKIPPED: "Ignorado", TERMINATED: "Desligado",
};

export function StatusPill({ status }: { status: string }) {
  const live = status === "RUNNING" || status === "STARTING";
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded-full px-2 h-5 text-[11px] font-medium", statusStyle[status] ?? "bg-panel-2 text-ink-2")}>
      <span className={cx("size-1.5 rounded-full bg-current", live && "animate-pulse")} />
      {statusLabel[status] ?? status}
    </span>
  );
}

export function Badge({ children, tone = "neutral", className }: { children: ReactNode; tone?: "neutral" | "accent" | "ok" | "warn" | "err"; className?: string }) {
  const tones = {
    neutral: "bg-panel-2 text-ink-2 border-line",
    accent: "bg-accent-soft text-accent border-transparent",
    ok: "bg-ok-soft text-ok border-transparent",
    warn: "bg-warn-soft text-warn border-transparent",
    err: "bg-err-soft text-err border-transparent",
  };
  return <span className={cx("inline-flex items-center rounded px-1.5 h-5 text-[11px] font-medium border", tones[tone], className)}>{children}</span>;
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 text-ink-3 text-sm py-8 justify-center">
      <Loader2 size={16} className="animate-spin" /> {label ?? "Carregando…"}
    </div>
  );
}

export function Empty({ icon, title, children, action }: { icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center text-center py-12 px-6">
      {icon && <div className="text-ink-3 mb-3">{icon}</div>}
      <div className="font-medium text-ink">{title}</div>
      {children && <p className="text-ink-2 text-sm mt-1 max-w-md">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof Error ? error.message : String(error);
  return <div className="rounded-md border border-err/30 bg-err-soft text-err px-3 py-2 text-sm whitespace-pre-wrap font-mono">{msg}</div>;
}

export function Modal({ open, onClose, title, children, footer, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 p-4 pt-[10vh] overflow-y-auto" onMouseDown={onClose}>
      <div role="dialog" aria-modal="true" aria-label={title}
        className={cx("bg-panel border border-line rounded-lg shadow-2xl w-full", wide ? "max-w-3xl" : "max-w-lg")}
        onMouseDown={(e) => e.stopPropagation()}>
        <header className="flex items-center justify-between px-5 h-12 border-b border-line-2">
          <h2 className="font-semibold">{title}</h2>
          <button onClick={onClose} className="text-ink-3 hover:text-ink" aria-label="Fechar"><X size={16} /></button>
        </header>
        <div className="p-5 space-y-4">{children}</div>
        {footer && <footer className="flex justify-end gap-2 px-5 py-3 border-t border-line-2 bg-panel-2 rounded-b-lg">{footer}</footer>}
      </div>
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div role="tablist" className="flex gap-1 border-b border-line overflow-x-auto">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={cx("h-9 px-3 text-[13px] font-medium border-b-2 -mb-px whitespace-nowrap transition-colors",
            value === t.id ? "border-accent text-ink" : "border-transparent text-ink-3 hover:text-ink")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="block text-xs font-medium text-ink-2 mb-1">{label}</span>
      {children}
      {hint && <span className="block text-xs text-ink-3 mt-1">{hint}</span>}
    </label>
  );
}

const inputCls = "w-full h-8 rounded-md border border-line bg-panel px-2.5 text-[13px] text-ink placeholder:text-ink-3 focus:border-accent focus:outline-none";

export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={cx(inputCls, props.className)} />;
}
export function Select(props: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={cx(inputCls, "pr-7", props.className)} />;
}
export function Textarea(props: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} className={cx(inputCls, "h-auto py-2 font-mono text-xs", props.className)} />;
}

// ------------------------------------------------------------------ toasts

type Toast = { id: number; text: string; tone: "ok" | "err" };
const ToastCtx = createContext<(text: string, tone?: "ok" | "err") => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((text: string, tone: "ok" | "err" = "ok") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, text, tone }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), tone === "err" ? 6000 : 3000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-[60] space-y-2 max-w-sm" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={cx("rounded-md px-3 py-2 text-sm shadow-lg border",
            t.tone === "ok" ? "bg-ink text-bg border-transparent" : "bg-err-soft text-err border-err/30")}>
            {t.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="font-mono text-[10px] px-1 rounded border border-line text-ink-3 bg-panel-2">{children}</kbd>;
}
