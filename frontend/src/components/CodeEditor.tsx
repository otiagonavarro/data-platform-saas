import { markdown } from "@codemirror/lang-markdown";
import { python } from "@codemirror/lang-python";
import { sql, PostgreSQL } from "@codemirror/lang-sql";
import { Prec } from "@codemirror/state";
import { EditorView, keymap } from "@codemirror/view";
import CodeMirror from "@uiw/react-codemirror";
import { useMemo } from "react";

export function CodeEditor({ value, onChange, language, onRun, minHeight = "60px", schema, autoFocus, placeholder }: {
  value: string; onChange: (v: string) => void; language: "sql" | "python" | "markdown"; onRun?: () => void;
  minHeight?: string; schema?: Record<string, string[]>; autoFocus?: boolean; placeholder?: string;
}) {
  const dark = typeof window !== "undefined" && (document.documentElement.dataset.theme === "dark" ||
    (!document.documentElement.dataset.theme && window.matchMedia("(prefers-color-scheme: dark)").matches));
  const extensions = useMemo(() => {
    const lang = language === "sql" ? sql({ dialect: PostgreSQL, schema, upperCaseKeywords: true })
      : language === "python" ? python() : markdown();
    const run = Prec.highest(keymap.of([{ key: "Mod-Enter", run: () => { onRun?.(); return true; } },
      { key: "Shift-Enter", run: () => { onRun?.(); return true; } }]));
    return [lang, run, EditorView.lineWrapping];
  }, [language, onRun, schema]);
  return (
    <CodeMirror value={value} onChange={onChange} extensions={extensions} theme={dark ? "dark" : "light"}
      autoFocus={autoFocus} placeholder={placeholder} minHeight={minHeight}
      basicSetup={{ foldGutter: false, highlightActiveLine: false, lineNumbers: language !== "markdown" }} />
  );
}
