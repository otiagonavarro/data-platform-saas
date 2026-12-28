"""Conectores de ingestão (armazenamento em nuvem/rede e bancos de dados).

Cada operação usa uma conexão DuckDB efêmera e isolada: as extensões de rede e as credenciais
existem só ali, e o motor principal continua sem acesso externo. O resultado sai como Parquet
na área de staging e é carregado pelo caminho governado normal.
"""

import os
import re
from pathlib import Path
from typing import Any

import duckdb

from ..crypto import decrypt_dict
from ..engine import EngineError, ResultSet, jsonable

READERS = {"csv": "read_csv_auto", "parquet": "read_parquet", "json": "read_json_auto"}
_SAFE_OBJECT = re.compile(r"^[\w.\-/=*\[\]{} ,]+$")
_TABLE = re.compile(r"^[A-Za-z_][\w$]*(\.[A-Za-z_][\w$]*){0,2}$")
_IDENT = re.compile(r"^[A-Za-z_][\w$]*$")


def _q(value: Any) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def guess_format(path: str, fmt: str | None = None) -> str:
    if fmt and fmt != "auto":
        if fmt not in READERS:
            raise EngineError("Formato deve ser csv, parquet ou json.")
        return fmt
    lower = path.lower()
    if lower.endswith(".parquet") or lower.endswith(".parquet/*"):
        return "parquet"
    if lower.endswith((".json", ".jsonl", ".ndjson")):
        return "json"
    return "csv"


def _isolated(extensions: list[str], repository: str = "") -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    if repository:
        con.execute(f"SET custom_extension_repository = {_q(repository)}")
    for ext in extensions:
        try:
            con.execute(f"INSTALL {ext}")
            con.execute(f"LOAD {ext}")
        except duckdb.Error as exc:
            con.close()
            raise EngineError(
                f"Extensão '{ext}' indisponível: {str(exc).splitlines()[0]}. Em ambientes sem internet, "
                "configure um repositório de extensões interno em Administração → Plataforma."
            ) from exc
    return con


# ------------------------------------------------------------------ armazenamento

def _location_setup(loc, repository: str) -> duckdb.DuckDBPyConnection:
    opts, creds = loc.options or {}, decrypt_dict(loc.credentials)
    if loc.type == "local":
        return _isolated([])
    instance = opts.get("auth") == "instance"
    if loc.type in ("s3", "gcs"):
        con = _isolated(["httpfs"] + (["aws"] if instance and loc.type == "s3" else []), repository)
        parts = [f"TYPE {loc.type}"]
        if instance:
            parts.append("PROVIDER credential_chain")
        else:
            parts += [f"KEY_ID {_q(creds.get('key_id', ''))}", f"SECRET {_q(creds.get('secret', ''))}"]
            if creds.get("session_token"):
                parts.append(f"SESSION_TOKEN {_q(creds['session_token'])}")
        if opts.get("region"):
            parts.append(f"REGION {_q(opts['region'])}")
        if opts.get("endpoint"):  # MinIO/Ceph on-premise
            parts.append(f"ENDPOINT {_q(opts['endpoint'])}")
            parts.append(f"URL_STYLE {_q(opts.get('url_style') or 'path')}")
            parts.append(f"USE_SSL {'true' if opts.get('use_ssl', True) else 'false'}")
    else:  # azure
        con = _isolated(["azure"], repository)
        if instance:
            parts = ["TYPE azure", "PROVIDER credential_chain", f"ACCOUNT_NAME {_q(opts.get('account_name', ''))}"]
        else:
            parts = ["TYPE azure", f"CONNECTION_STRING {_q(creds.get('connection_string', ''))}"]
    con.execute(f"CREATE SECRET lf_src ({', '.join(parts)})")
    return con


def object_url(loc, obj: str) -> str:
    obj = (obj or "").strip().lstrip("/")
    if not obj or ".." in obj or not _SAFE_OBJECT.match(obj):
        raise EngineError("Caminho do objeto inválido. Use um caminho relativo ao local, ex.: vendas/2026/*.parquet")
    return loc.url.rstrip("/") + "/" + obj


def list_objects(loc, prefix: str = "", repository: str = "", limit: int = 500) -> list[dict[str, Any]]:
    prefix = prefix.strip().lstrip("/")
    if ".." in prefix:
        raise EngineError("Prefixo inválido.")
    if loc.type == "local":
        root = Path(loc.url)
        base = root / prefix
        if not base.exists():
            return []
        out = []
        for dirpath, _dirs, files in os.walk(base):
            for f in sorted(files):
                p = Path(dirpath) / f
                out.append({"path": p.relative_to(root).as_posix(), "size": p.stat().st_size})
                if len(out) >= limit:
                    return out
        return out
    con = _location_setup(loc, repository)
    try:
        pattern = loc.url.rstrip("/") + "/" + (prefix.rstrip("/") + "/" if prefix else "") + "**"
        rows = con.execute("SELECT file FROM glob(?) LIMIT ?", [pattern, limit]).fetchall()
    except duckdb.Error as exc:
        raise EngineError(f"Falha ao listar {loc.url}: {str(exc).splitlines()[0]}") from exc
    finally:
        con.close()
    base = loc.url.rstrip("/") + "/"
    return [{"path": r[0][len(base):] if r[0].startswith(base) else r[0], "size": None} for r in rows]


def _reader(url: str, fmt: str) -> str:
    return f"{READERS[fmt]}({_q(url)})"


def _result(con: duckdb.DuckDBPyConnection, sql: str) -> ResultSet:
    cur = con.execute(sql)
    cols = [{"name": d[0], "type": str(d[1])} for d in cur.description]
    rows = [[jsonable(v) for v in r] for r in cur.fetchall()]
    return ResultSet(columns=cols, rows=rows, row_count=len(rows))


def preview_location(loc, obj: str, fmt: str | None, repository: str = "", limit: int = 50) -> dict[str, Any]:
    url = object_url(loc, obj)
    fmt = guess_format(obj, fmt)
    con = _location_setup(loc, repository)
    try:
        sample = _result(con, f"SELECT * FROM {_reader(url, fmt)} LIMIT {int(limit)}")
        schema = con.execute(f"DESCRIBE SELECT * FROM {_reader(url, fmt)}").fetchall()
    except duckdb.Error as exc:
        raise EngineError(f"Não foi possível ler {url}: {str(exc).splitlines()[0]}") from exc
    finally:
        con.close()
    return {"format": fmt, "sample": sample.to_dict(), "schema": [{"name": r[0], "type": r[1]} for r in schema]}


def extract_location(loc, obj: str, fmt: str | None, out: Path, repository: str = "") -> int:
    url = object_url(loc, obj)
    fmt = guess_format(obj, fmt)
    con = _location_setup(loc, repository)
    try:
        con.execute(f"COPY (SELECT * FROM {_reader(url, fmt)}) TO {_q(str(out))} (FORMAT parquet)")
        return con.execute(f"SELECT count(*) FROM read_parquet({_q(str(out))})").fetchone()[0]
    except duckdb.Error as exc:
        raise EngineError(f"Falha ao extrair {url}: {str(exc).splitlines()[0]}") from exc
    finally:
        con.close()


def test_location(loc, repository: str = "") -> str:
    if loc.type == "local":
        root = Path(loc.url)
        if not root.is_dir():
            raise EngineError(f"O diretório {root} não existe ou não está montado neste servidor.")
        if not os.access(root, os.R_OK):
            raise EngineError(f"Sem permissão de leitura em {root}.")
        return f"Diretório acessível ({sum(1 for _ in root.iterdir())} itens no topo)."
    objs = list_objects(loc, "", repository, limit=20)
    return f"Conectado. {len(objs)} objeto(s) listado(s) na amostra."


# ------------------------------------------------------------------ bancos de dados

def _db_setup(conn, repository: str) -> duckdb.DuckDBPyConnection:
    opts, creds = conn.options or {}, decrypt_dict(conn.credentials)
    con = _isolated([conn.type], repository)
    parts = [f"TYPE {conn.type}", f"HOST {_q(opts.get('host', ''))}", f"PORT {int(opts.get('port') or (5432 if conn.type == 'postgres' else 3306))}",
             f"DATABASE {_q(opts.get('database', ''))}", f"USER {_q(opts.get('user', ''))}", f"PASSWORD {_q(creds.get('password', ''))}"]
    try:
        con.execute(f"CREATE SECRET lf_db ({', '.join(parts)})")
        con.execute(f"ATTACH '' AS src (TYPE {conn.type}, SECRET lf_db, READ_ONLY)")
    except duckdb.Error as exc:
        con.close()
        raise EngineError(f"Falha ao conectar em {opts.get('host')}: {str(exc).splitlines()[0]}") from exc
    return con


def _source_table(conn, table: str) -> str:
    if not _TABLE.match(table or ""):
        raise EngineError("Informe a tabela de origem como schema.tabela.")
    parts = table.split(".")
    if len(parts) == 1:
        parts = ["public" if conn.type == "postgres" else (conn.options or {}).get("database", ""), parts[0]]
    return "src." + ".".join(f'"{p}"' for p in parts[-2:])


def list_tables(conn, repository: str = "") -> list[str]:
    con = _db_setup(conn, repository)
    try:
        rows = con.execute(
            "SELECT schema_name, table_name FROM duckdb_tables() WHERE database_name = 'src' "
            "UNION ALL SELECT schema_name, view_name FROM duckdb_views() WHERE database_name = 'src' AND NOT internal ORDER BY 1, 2"
        ).fetchall()
    finally:
        con.close()
    return [f"{s}.{t}" for s, t in rows if s not in ("information_schema", "pg_catalog")]


def _where(incremental_column: str | None, watermark: Any) -> str:
    if not incremental_column or watermark is None:
        return ""
    if not _IDENT.match(incremental_column):
        raise EngineError("Coluna incremental inválida.")
    return f' WHERE "{incremental_column}" > {_q(watermark)}'


def preview_table(conn, table: str, repository: str = "", limit: int = 50) -> dict[str, Any]:
    src = _source_table(conn, table)
    con = _db_setup(conn, repository)
    try:
        sample = _result(con, f"SELECT * FROM {src} LIMIT {int(limit)}")
        schema = con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()
    except duckdb.Error as exc:
        raise EngineError(f"Não foi possível ler {table}: {str(exc).splitlines()[0]}") from exc
    finally:
        con.close()
    return {"format": conn.type, "sample": sample.to_dict(), "schema": [{"name": r[0], "type": r[1]} for r in schema]}


def extract_table(conn, table: str, out: Path, repository: str = "", incremental_column: str | None = None, watermark: Any = None) -> int:
    src = _source_table(conn, table)
    con = _db_setup(conn, repository)
    try:
        con.execute(f"COPY (SELECT * FROM {src}{_where(incremental_column, watermark)}) TO {_q(str(out))} (FORMAT parquet)")
        return con.execute(f"SELECT count(*) FROM read_parquet({_q(str(out))})").fetchone()[0]
    except duckdb.Error as exc:
        raise EngineError(f"Falha ao extrair {table}: {str(exc).splitlines()[0]}") from exc
    finally:
        con.close()


def test_connection(conn, repository: str = "") -> str:
    return f"Conectado. {len(list_tables(conn, repository))} tabela(s) visível(is)."
