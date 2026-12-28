"""Motor do lakehouse: uma instância DuckDB onde cada catálogo é um arquivo anexado.

Namespace de três níveis (catalog.schema.table), igual ao Unity Catalog. Todo acesso
a arquivo é confinado aos diretórios de catálogos e volumes da plataforma.
"""

import datetime as dt
import decimal
import re
import shutil
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

from .config import settings

SYSTEM_CATALOGS = {"memory", "system", "temp"}
RESERVED_CATALOGS = SYSTEM_CATALOGS | {"main", "information_schema", "pg_catalog"}
DEFAULT_CATALOG = "workspace"
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
VOLUME_PREFIX = "/Volumes/"


class EngineError(Exception):
    pass


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def validate_ident(name: str, what: str = "nome") -> str:
    if not IDENT_RE.match(name or ""):
        raise EngineError(f"{what.capitalize()} inválido: '{name}'. Use letras, números e _ (começando por letra).")
    return name.lower()


def jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else None  # noqa: PLR0124
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return str(value)


@dataclass
class ResultSet:
    columns: list[dict[str, str]] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    statement_type: str = "SELECT"

    def to_dict(self) -> dict[str, Any]:
        return {
            "columns": self.columns,
            "rows": self.rows,
            "row_count": self.row_count,
            "truncated": self.truncated,
            "statement_type": self.statement_type,
        }


def rewrite_volume_paths(sql: str) -> str:
    """'/Volumes/cat/schema/vol/arquivo.csv' -> caminho real dentro do diretório de volumes."""
    return sql.replace(f"'{VOLUME_PREFIX}", f"'{settings.volumes_dir!s}/")


def volume_path(path: str):
    if not path.startswith(VOLUME_PREFIX):
        raise EngineError("Caminhos de arquivo devem começar com /Volumes/<catálogo>/<schema>/<volume>/")
    real = (settings.volumes_dir / path[len(VOLUME_PREFIX):]).resolve()
    if not str(real).startswith(str(settings.volumes_dir.resolve())):
        raise EngineError("Caminho fora da área de volumes.")
    return real


class _Gate:
    """Trava leitura/escrita: consultas entram em modo compartilhado; backup e recarga, em modo exclusivo."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._active = 0
        self._exclusive = False

    def acquire_shared(self) -> None:
        with self._cond:
            while self._exclusive:
                self._cond.wait()
            self._active += 1

    def release_shared(self) -> None:
        with self._cond:
            self._active -= 1
            self._cond.notify_all()

    def acquire_exclusive(self) -> None:
        with self._cond:
            while self._exclusive:
                self._cond.wait()
            self._exclusive = True
            while self._active:
                self._cond.wait()

    def release_exclusive(self) -> None:
        with self._cond:
            self._exclusive = False
            self._cond.notify_all()


@dataclass
class EngineConfig:
    """O que o motor precisa saber da configuração da plataforma (montado a partir do metastore)."""

    catalog_paths: dict[str, Path] = field(default_factory=dict)  # catálogos fora do diretório padrão
    allowed_dirs: list[Path] = field(default_factory=list)  # locais gerenciados + locais externos do tipo local
    memory_limit: str = ""
    threads: int | None = None


class Lakehouse:
    def __init__(self, config: EngineConfig | None = None) -> None:
        config = config or EngineConfig()
        settings.catalogs_dir.mkdir(parents=True, exist_ok=True)
        settings.volumes_dir.mkdir(parents=True, exist_ok=True)
        self._db = duckdb.connect(":memory:")
        self._lock = threading.RLock()
        self.gate = _Gate()
        self._running: dict[str, duckdb.DuckDBPyConnection] = {}
        self._paths: dict[str, Path] = {}
        for path in sorted(settings.catalogs_dir.glob("*.duckdb")):
            self._attach(path.stem, path)
        for name, path in config.catalog_paths.items():
            if name not in self._paths and path.exists():
                self._attach(name, path)
        allowed = {settings.volumes_dir.resolve(), settings.catalogs_dir.resolve()}
        allowed |= {p.parent.resolve() for p in self._paths.values()}
        allowed |= {Path(d).resolve() for d in config.allowed_dirs}
        self.allowed_dirs = sorted(allowed)
        self._db.execute("SET allowed_directories = [" + ", ".join(f"'{d}'" for d in self.allowed_dirs) + "]")
        if config.memory_limit:
            self._db.execute(f"SET memory_limit = '{config.memory_limit.replace(chr(39), '')}'")
        if config.threads:
            self._db.execute(f"SET threads = {int(config.threads)}")
        self._db.execute("SET enable_external_access = false")
        self._db.execute("SET lock_configuration = true")

    def _attach(self, name: str, path: Path) -> None:
        self._db.execute(f"ATTACH '{path}' AS {quote_ident(name)}")
        self._paths[name] = path

    def close(self) -> None:
        self._db.close()

    # ------------------------------------------------------------ catálogos

    def catalogs(self) -> list[str]:
        rows = self._db.cursor().execute(
            "SELECT database_name FROM duckdb_databases() WHERE NOT internal ORDER BY 1"
        ).fetchall()
        return [r[0] for r in rows if r[0] not in SYSTEM_CATALOGS]

    def has_catalog(self, name: str) -> bool:
        return name.lower() in self.catalogs()

    def catalog_path(self, name: str) -> Path | None:
        return self._paths.get(name)

    def create_catalog(self, name: str, directory: Path | None = None) -> Path:
        name = validate_ident(name, "catálogo")
        if name in RESERVED_CATALOGS:
            raise EngineError(f"'{name}' é um nome reservado. Escolha outro nome de catálogo.")
        if self.has_catalog(name):
            raise EngineError(f"O catálogo '{name}' já existe.")
        directory = (directory or settings.catalogs_dir).resolve()
        if not any(directory == d or d in directory.parents for d in self.allowed_dirs):
            raise EngineError("O local escolhido não é um armazenamento gerenciado ativo. Recarregue o motor após criá-lo.")
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{name}.duckdb"
        with self._lock:
            # enable_external_access=false bloqueia ATTACH fora de allowed_directories; ATTACH de
            # usuários é barrado no parser, então só a plataforma anexa catálogos.
            self._attach(name, path)
            self._db.execute(f"CREATE SCHEMA IF NOT EXISTS {quote_ident(name)}.\"default\"")
        return path

    def drop_catalog(self, name: str) -> None:
        name = validate_ident(name, "catálogo")
        if not self.has_catalog(name):
            raise EngineError(f"O catálogo '{name}' não existe.")
        path = self._paths.pop(name, settings.catalogs_dir / f"{name}.duckdb")
        with self._lock:
            self._db.execute(f"DETACH {quote_ident(name)}")
        for suffix in ("", ".wal"):
            p = Path(f"{path}{suffix}")
            if p.exists():
                p.unlink()
        shutil.rmtree(settings.volumes_dir / name, ignore_errors=True)

    def snapshot_catalogs(self, dest: Path) -> list[Path]:
        """Copia os arquivos dos catálogos de forma consistente (CHECKPOINT sob trava exclusiva)."""
        dest.mkdir(parents=True, exist_ok=True)
        copied = []
        self.gate.acquire_exclusive()
        try:
            for name, path in self._paths.items():
                self._db.execute(f"CHECKPOINT {quote_ident(name)}")
                target = dest / f"{name}.duckdb"
                shutil.copy2(path, target)
                copied.append(target)
        finally:
            self.gate.release_exclusive()
        return copied

    def schemas(self, catalog: str) -> list[str]:
        rows = self._db.cursor().execute(
            "SELECT schema_name FROM duckdb_schemas() WHERE database_name = ? AND NOT internal ORDER BY 1",
            [catalog],
        ).fetchall()
        names = [r[0] for r in rows]
        # O schema "main" é um artefato do DuckDB; só aparece se alguém o usou.
        if "main" in names and not self.tables(catalog, "main"):
            names.remove("main")
        return names

    def tables(self, catalog: str, schema: str) -> list[dict[str, Any]]:
        cur = self._db.cursor()
        tables = cur.execute(
            "SELECT table_name, 'TABLE', estimated_size, column_count FROM duckdb_tables() "
            "WHERE database_name = ? AND schema_name = ? AND NOT internal",
            [catalog, schema],
        ).fetchall()
        views = cur.execute(
            "SELECT view_name, 'VIEW', NULL, column_count FROM duckdb_views() "
            "WHERE database_name = ? AND schema_name = ? AND NOT internal",
            [catalog, schema],
        ).fetchall()
        return [
            {"name": n, "type": t, "estimated_rows": s, "column_count": c}
            for n, t, s, c in sorted(tables + views)
        ]

    def table_exists(self, full_name: str) -> bool:
        parts = full_name.split(".")
        if len(parts) != 3:
            return False
        return any(t["name"] == parts[2] for t in self.tables(parts[0], parts[1]))

    def columns(self, full_name: str) -> list[dict[str, Any]]:
        cat, sch, tbl = full_name.split(".")
        rows = self._db.cursor().execute(
            "SELECT column_name, data_type, is_nullable, column_default FROM duckdb_columns() "
            "WHERE database_name = ? AND schema_name = ? AND table_name = ? ORDER BY column_index",
            [cat, sch, tbl],
        ).fetchall()
        return [{"name": n, "type": t, "nullable": nl, "default": d} for n, t, nl, d in rows]

    def view_sql(self, full_name: str) -> str | None:
        cat, sch, tbl = full_name.split(".")
        row = self._db.cursor().execute(
            "SELECT sql FROM duckdb_views() WHERE database_name = ? AND schema_name = ? AND view_name = ?",
            [cat, sch, tbl],
        ).fetchone()
        return row[0] if row else None

    # ------------------------------------------------------------ execução

    def split(self, sql: str) -> list[tuple[str, str]]:
        try:
            stmts = self._db.cursor().extract_statements(sql)
        except duckdb.Error as exc:
            raise EngineError(str(exc).strip()) from exc
        return [(s.query.strip().rstrip(";").strip(), s.type.name) for s in stmts if s.query.strip(" ;\n\t")]

    def cursor(self, default_catalog: str | None = None, default_schema: str = "default"):
        cur = self._db.cursor()
        if default_catalog and self.has_catalog(default_catalog):
            target = f"{quote_ident(default_catalog)}.{quote_ident(default_schema)}"
            try:
                cur.execute(f"USE {target}")
            except duckdb.Error:
                cur.execute(f"USE {quote_ident(default_catalog)}")
        return cur

    def run(
        self,
        statements: list[tuple[str, str]],
        *,
        default_catalog: str | None = DEFAULT_CATALOG,
        limit: int | None = None,
        query_id: str | None = None,
        register: dict[str, Any] | None = None,
        as_dataframe: bool = False,
    ):
        """Executa as instruções em uma conexão e retorna o resultado da última."""
        limit = limit or settings.result_row_limit
        self.gate.acquire_shared()
        try:
            return self._run(statements, default_catalog, limit, query_id, register, as_dataframe)
        finally:
            self.gate.release_shared()

    def _run(self, statements, default_catalog, limit, query_id, register, as_dataframe):
        cur = self.cursor(default_catalog)
        for name, frame in (register or {}).items():
            cur.register(name, frame)
        if query_id:
            self._running[query_id] = cur
        try:
            result: Any = ResultSet()
            for i, (stmt, stype) in enumerate(statements):
                cur.execute(rewrite_volume_paths(stmt))
                if i < len(statements) - 1:
                    continue
                if as_dataframe:
                    result = cur.df() if cur.description else None
                    continue
                result = ResultSet(statement_type=stype)
                if cur.description:
                    result.columns = [{"name": d[0], "type": str(d[1])} for d in cur.description]
                    raw = cur.fetchmany(limit + 1)
                    result.truncated = len(raw) > limit
                    result.rows = [[jsonable(v) for v in r] for r in raw[:limit]]
                    result.row_count = len(result.rows)
            return result
        except duckdb.Error as exc:
            message = str(exc).strip()
            if "INTERRUPT" in message.upper():
                message = "Consulta cancelada pelo usuário."
            raise EngineError(message) from exc
        finally:
            if query_id:
                self._running.pop(query_id, None)
            cur.close()

    def cancel(self, query_id: str) -> bool:
        cur = self._running.get(query_id)
        if not cur:
            return False
        cur.interrupt()
        return True


_lakehouse: Lakehouse | None = None
_init_lock = threading.Lock()
_config_provider = None  # registrado pela aplicação: monta EngineConfig a partir do metastore


def set_config_provider(provider) -> None:
    global _config_provider
    _config_provider = provider


def lakehouse() -> Lakehouse:
    global _lakehouse
    with _init_lock:
        if _lakehouse is None:
            _lakehouse = Lakehouse(_config_provider() if _config_provider else None)
    return _lakehouse


def reload_lakehouse() -> Lakehouse:
    """Reabre o motor com a configuração atual (novos locais gerenciados, limites de memória...)."""
    global _lakehouse
    with _init_lock:
        old = _lakehouse
        if old is not None:
            old.gate.acquire_exclusive()
            try:
                old.close()
            finally:
                old.gate.release_exclusive()
        _lakehouse = Lakehouse(_config_provider() if _config_provider else None)
    return _lakehouse
