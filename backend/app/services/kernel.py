"""Kernels Python dos notebooks.

Cada (cluster, notebook) mantém um namespace próprio, com o helper `lf` (alias `spark`)
para ler/escrever tabelas governadas, exibir DataFrames e registrar experimentos de ML.
"""

import ast
import io
import re
import sys
import threading
import time
import traceback
from typing import Any

import pandas as pd

from ..crypto import decrypt
from ..db import SessionLocal
from ..engine import DEFAULT_CATALOG, EngineError, jsonable, volume_path
from ..models import Experiment, MLRun, Secret, User, utcnow

_TABLE_NAME_RE = re.compile(r"^[A-Za-z_][\w]*(\.[A-Za-z_][\w]*){0,2}$")
DISPLAY_LIMIT = 1000


class _StdoutRouter(io.TextIOBase):
    """Direciona print() de cada thread para o buffer da célula em execução."""

    def __init__(self, fallback):
        self._fallback = fallback
        self._local = threading.local()

    def capture(self, buf: io.StringIO | None):
        self._local.buf = buf

    def write(self, s):
        buf = getattr(self._local, "buf", None)
        return (buf or self._fallback).write(s)

    def flush(self):
        buf = getattr(self._local, "buf", None)
        try:
            (buf or self._fallback).flush()
        except ValueError:  # stream original já fechado no encerramento do processo
            pass


_stdout = _StdoutRouter(sys.stdout)
_stderr = _StdoutRouter(sys.stderr)


def _install_routers() -> None:
    """(Re)instala os roteadores caso algo (servidor, pytest) tenha trocado sys.stdout depois do import."""
    if sys.stdout is not _stdout:
        _stdout._fallback = sys.stdout
        sys.stdout = _stdout
    if sys.stderr is not _stderr:
        _stderr._fallback = sys.stderr
        sys.stderr = _stderr


def frame_output(df: pd.DataFrame, limit: int = DISPLAY_LIMIT) -> dict[str, Any]:
    head = df.head(limit)
    return {
        "type": "table",
        "columns": [{"name": str(c), "type": str(t)} for c, t in zip(df.columns, df.dtypes)],
        "rows": [[jsonable(v) for v in row] for row in head.itertuples(index=False, name=None)],
        "row_count": len(df),
        "truncated": len(df) > limit,
    }


class LakeforgeContext:
    """O objeto `lf` disponível nos notebooks."""

    def __init__(self, kernel: "Kernel"):
        self._k = kernel

    # --- dados
    def sql(self, query: str) -> pd.DataFrame | None:
        from .sql import run_sql

        with SessionLocal() as db:
            user = db.get(User, self._k.user_id)
            return run_sql(db, user, query, source=self._k.source, cluster_id=self._k.cluster_id,
                           default_catalog=self._k.default_catalog, as_dataframe=True)

    def table(self, name: str) -> pd.DataFrame:
        if not _TABLE_NAME_RE.match(name):
            raise ValueError(f"Nome de tabela inválido: {name}")
        return self.sql(f"SELECT * FROM {name}")

    def write_table(self, df: pd.DataFrame, name: str, mode: str = "overwrite") -> str:
        from .sql import run_sql

        if not _TABLE_NAME_RE.match(name):
            raise ValueError(f"Nome de tabela inválido: {name}")
        if mode not in ("overwrite", "append"):
            raise ValueError("mode deve ser 'overwrite' ou 'append'")
        stmt = (f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM _lf_df" if mode == "overwrite"
                else f"INSERT INTO {name} SELECT * FROM _lf_df")
        with SessionLocal() as db:
            user = db.get(User, self._k.user_id)
            run_sql(db, user, stmt, source=self._k.source, cluster_id=self._k.cluster_id,
                    default_catalog=self._k.default_catalog, register={"_lf_df": df})
        print(f"{len(df)} linhas gravadas em {name} ({mode})")
        return name

    def display(self, obj: Any, limit: int = DISPLAY_LIMIT) -> None:
        self._k.emit(obj, limit)

    def volume(self, path: str) -> str:
        """Converte /Volumes/... no caminho local, para usar com pandas."""
        return str(volume_path(path))

    def ls(self, path: str) -> list[str]:
        root = volume_path(path)
        return sorted(p.name + ("/" if p.is_dir() else "") for p in root.iterdir()) if root.exists() else []

    def secret(self, scope: str, key: str) -> str:
        with SessionLocal() as db:
            row = db.query(Secret).filter_by(scope=scope, key=key).first()
            if not row:
                raise KeyError(f"Segredo {scope}/{key} não encontrado")
            return decrypt(row.value)

    # --- ML tracking
    def start_run(self, experiment: str, name: str | None = None, **params) -> int:
        with SessionLocal() as db:
            user = db.get(User, self._k.user_id)
            exp_row = db.query(Experiment).filter_by(name=experiment).first()
            if not exp_row:
                exp_row = Experiment(name=experiment, owner=user.email)
                db.add(exp_row)
                db.flush()
            run = MLRun(experiment_id=exp_row.id, name=name or f"run-{int(time.time())}", user=user.email,
                        params={k: jsonable(v) for k, v in params.items()}, metrics={},
                        tags={"notebook_id": self._k.notebook_id})
            db.add(run)
            db.commit()
            self._k.active_run = run.id
            print(f"Run {run.id} iniciado no experimento '{experiment}'")
            return run.id

    def _update_run(self, field: str, values: dict[str, Any]) -> None:
        if not self._k.active_run:
            raise RuntimeError("Nenhum run ativo. Chame lf.start_run('experimento') primeiro.")
        with SessionLocal() as db:
            run = db.get(MLRun, self._k.active_run)
            setattr(run, field, {**getattr(run, field), **values})
            db.commit()

    def log_param(self, key: str, value: Any) -> None:
        self._update_run("params", {key: jsonable(value)})

    def log_metric(self, key: str, value: float) -> None:
        self._update_run("metrics", {key: float(value)})

    def log_metrics(self, metrics: dict[str, float]) -> None:
        self._update_run("metrics", {k: float(v) for k, v in metrics.items()})

    def end_run(self, status: str = "FINISHED") -> None:
        if not self._k.active_run:
            return
        with SessionLocal() as db:
            run = db.get(MLRun, self._k.active_run)
            run.status, run.ended_at = status, utcnow()
            db.commit()
        self._k.active_run = None

    def __repr__(self) -> str:
        return "<Lakeforge: lf.sql(), lf.table(), lf.write_table(), lf.display(), lf.start_run()...>"


class Kernel:
    def __init__(self, user_id: int, cluster_id: int | None, notebook_id: int | None,
                 source: str | None = None, default_catalog: str = DEFAULT_CATALOG):
        self.user_id = user_id
        self.cluster_id = cluster_id
        self.notebook_id = notebook_id
        self.source = source or f"notebook:{notebook_id}"
        self.default_catalog = default_catalog
        self.exec_count = 0
        self.active_run: int | None = None
        self.lock = threading.Lock()
        self._outputs: list[dict[str, Any]] = []
        self._buf: io.StringIO | None = None
        ctx = LakeforgeContext(self)
        self.ns: dict[str, Any] = {
            "__name__": "__main__", "lf": ctx, "spark": ctx, "display": ctx.display, "pd": pd,
        }

    def emit(self, obj: Any, limit: int = DISPLAY_LIMIT) -> None:
        if obj is None:
            return
        if self._buf is not None:
            self._flush_stream(self._buf)  # mantém a ordem entre print() e display()
        if isinstance(obj, pd.Series):
            obj = obj.to_frame()
        if isinstance(obj, pd.DataFrame):
            self._outputs.append(frame_output(obj, limit))
        else:
            self._outputs.append({"type": "text", "text": repr(obj)})

    def _flush_stream(self, buf: io.StringIO) -> None:
        text = buf.getvalue()
        if text:
            self._outputs.append({"type": "stream", "text": text})
        buf.seek(0)
        buf.truncate()

    def run_python(self, code: str) -> tuple[str, list[dict[str, Any]], int]:
        with self.lock:
            self.exec_count += 1
            self._outputs = []
            _install_routers()
            buf = self._buf = io.StringIO()
            _stdout.capture(buf)
            _stderr.capture(buf)
            status = "success"
            try:
                tree = ast.parse(code, mode="exec")
                last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
                exec(compile(tree, "<cell>", "exec"), self.ns)
                if last is not None:
                    value = eval(compile(ast.Expression(last.value), "<cell>", "eval"), self.ns)
                    self._flush_stream(buf)
                    self.emit(value)
            except Exception as exc:  # o erro do usuário vira saída da célula
                status = "error"
                self._flush_stream(buf)
                tb = traceback.format_exception(type(exc), exc, exc.__traceback__)
                tb = [line for line in tb if 'File "<cell>"' in line or not line.startswith("  File")]
                self._outputs.append({
                    "type": "error", "ename": type(exc).__name__, "evalue": str(exc), "traceback": "".join(tb),
                })
            finally:
                self._flush_stream(buf)
                _stdout.capture(None)
                _stderr.capture(None)
                self._buf = None
            return status, self._outputs, self.exec_count

    def run_sql_cell(self, code: str) -> tuple[str, list[dict[str, Any]], int]:
        with self.lock:
            self.exec_count += 1
        try:
            df = LakeforgeContext(self).sql(code)
            self.ns["_sqldf"] = df
            outputs = [frame_output(df)] if df is not None else [{"type": "stream", "text": "OK"}]
            return "success", outputs, self.exec_count
        except EngineError as exc:
            return "error", [{"type": "error", "ename": "SQLError", "evalue": str(exc), "traceback": ""}], self.exec_count

    def run(self, language: str, source: str) -> tuple[str, list[dict[str, Any]], int]:
        """Executa uma célula. Suporta as mágicas %sql, %python e %md na primeira linha."""
        stripped = source.lstrip()
        first, _, rest = stripped.partition("\n")
        magic = first.strip().lower()
        if magic in ("%sql", "%python", "%md"):
            language, source = {"%sql": "sql", "%python": "python", "%md": "markdown"}[magic], rest
        if language == "markdown":
            return "success", [{"type": "markdown", "text": source}], self.exec_count
        if language == "sql":
            return self.run_sql_cell(source)
        return self.run_python(source)


class KernelManager:
    def __init__(self) -> None:
        self._kernels: dict[tuple[int | None, int], Kernel] = {}
        self._lock = threading.Lock()

    def get(self, user_id: int, cluster_id: int | None, notebook_id: int) -> Kernel:
        with self._lock:
            key = (cluster_id, notebook_id)
            k = self._kernels.get(key)
            if k is None:
                k = Kernel(user_id, cluster_id, notebook_id)
                self._kernels[key] = k
            k.user_id = user_id  # quem executa a célula é quem responde pelas permissões
            return k

    def restart(self, notebook_id: int) -> None:
        with self._lock:
            for key in [k for k in self._kernels if k[1] == notebook_id]:
                del self._kernels[key]

    def shutdown_cluster(self, cluster_id: int) -> None:
        with self._lock:
            for key in [k for k in self._kernels if k[0] == cluster_id]:
                del self._kernels[key]

    def active(self) -> list[dict[str, Any]]:
        return [{"cluster_id": c, "notebook_id": n, "exec_count": k.exec_count}
                for (c, n), k in self._kernels.items()]


kernels = KernelManager()
