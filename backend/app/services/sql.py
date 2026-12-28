"""Camada de execução SQL governada.

Toda consulta (editor SQL, notebooks, jobs, dashboards, qualidade) passa por aqui:
1. comandos de plataforma (CREATE CATALOG, GRANT, DESCRIBE HISTORY...) são interceptados;
2. cada instrução é analisada com sqlglot para descobrir leituras/escritas;
3. permissões são verificadas na hierarquia catálogo -> schema -> tabela;
4. após o sucesso, metadados, histórico de versões e linhagem são registrados.
"""

import re
import time
from dataclasses import dataclass, field
from typing import Any

import sqlglot
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from sqlglot import exp

from ..engine import DEFAULT_CATALOG, EngineError, ResultSet, lakehouse, validate_ident
from ..models import Grant, LineageEdge, QueryHistory, SecurableMeta, TableHistory, User, utcnow
from . import governance as gov

BLOCKED_TYPES = {"ATTACH", "DETACH", "LOAD", "EXTENSION", "PRAGMA", "SET", "VARIABLE_SET", "EXPORT", "COPY_DATABASE"}
ADMIN_ONLY_TYPES = {"CALL"}

_RE_SHOW_CATALOGS = re.compile(r"^SHOW\s+CATALOGS$", re.I)
_RE_CREATE_CATALOG = re.compile(
    r"^CREATE\s+CATALOG\s+(IF\s+NOT\s+EXISTS\s+)?(\w+)(?:\s+MANAGED\s+LOCATION\s+'([^']+)')?(?:\s+COMMENT\s+'([^']*)')?$", re.I
)
_RE_DROP_CATALOG = re.compile(r"^DROP\s+CATALOG\s+(IF\s+EXISTS\s+)?(\w+)(\s+CASCADE)?$", re.I)
_RE_HISTORY = re.compile(r"^DESCRIBE\s+HISTORY\s+([\w.]+)$", re.I)
_RE_GRANT = re.compile(
    r"^(GRANT|REVOKE)\s+(SELECT|MODIFY|ALL\s+PRIVILEGES)\s+ON\s+(CATALOG|SCHEMA|TABLE|VOLUME)\s+([\w.]+)\s+"
    r"(?:TO|FROM)\s+[`'\"]?([^`'\"]+?)[`'\"]?$",
    re.I,
)
_RE_SHOW_GRANTS = re.compile(r"^SHOW\s+GRANTS\s+ON\s+(CATALOG|SCHEMA|TABLE|VOLUME)\s+([\w.]+)$", re.I)


class PermissionDenied(EngineError):
    pass


@dataclass
class Analysis:
    reads: set[str] = field(default_factory=set)
    writes: set[str] = field(default_factory=set)
    target: str | None = None
    operation: str | None = None
    create_kind: str | None = None  # TABLE | VIEW | SCHEMA
    drop_kind: str | None = None
    schema_target: str | None = None
    volume_reads: set[str] = field(default_factory=set)
    volume_writes: set[str] = field(default_factory=set)


def _qualify(t: exp.Table, cat: str, sch: str) -> str:
    c, d, n = t.catalog.lower(), t.db.lower(), t.name.lower()
    if c:
        return f"{c}.{d}.{n}"
    if d:
        lh = lakehouse()
        if lh.has_catalog(cat) and d in lh.schemas(cat):
            return f"{cat}.{d}.{n}"
        if lh.has_catalog(d):
            return f"{d}.main.{n}"
        return f"{cat}.{d}.{n}"
    return f"{cat}.{sch}.{n}"


def analyze(stmt: str, cat: str, sch: str = "default", ignore: set[str] | None = None) -> Analysis:
    tree = sqlglot.parse_one(stmt, read="duckdb")
    ignore = {i.lower() for i in (ignore or set())}
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    a = Analysis()

    def real_tables(node: exp.Expression) -> list[exp.Table]:
        out = []
        for t in node.find_all(exp.Table):
            if not isinstance(t.this, exp.Identifier) or not t.name:
                continue
            if not t.db and t.name.lower() in ctes | ignore:
                continue
            out.append(t)
        return out

    if isinstance(tree, (exp.Create, exp.Drop)) and str(tree.args.get("kind", "")).upper() == "SCHEMA":
        node = tree.this if isinstance(tree.this, exp.Table) else tree.find(exp.Table)
        if node is not None:
            a.schema_target = f"{(node.catalog or cat).lower()}.{(node.db or node.name).lower()}"
        if isinstance(tree, exp.Create):
            a.create_kind = "SCHEMA"
        else:
            a.drop_kind = "SCHEMA"
        return a

    target_node: exp.Table | None = None
    if isinstance(tree, (exp.Create, exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Alter, exp.Drop, exp.TruncateTable)):
        node = tree.this
        if isinstance(node, exp.Schema):
            node = node.this
        if not isinstance(node, exp.Table):
            found = real_tables(tree)
            node = found[0] if found else None
        target_node = node
    elif isinstance(tree, exp.Copy) and tree.args.get("kind"):
        target_node = tree.this if isinstance(tree.this, exp.Table) else None

    if target_node is not None:
        a.target = _qualify(target_node, cat, sch)
        a.writes.add(a.target)
        if isinstance(tree, exp.Create):
            a.create_kind = str(tree.args.get("kind", "TABLE")).upper()
            replace = bool(tree.args.get("replace"))
            if a.create_kind == "VIEW":
                a.operation = "CREATE OR REPLACE VIEW" if replace else "CREATE VIEW"
            elif tree.expression is not None:
                a.operation = "CREATE OR REPLACE TABLE AS SELECT" if replace else "CREATE TABLE AS SELECT"
            else:
                a.operation = "CREATE TABLE"
        elif isinstance(tree, exp.Drop):
            a.drop_kind = str(tree.args.get("kind", "TABLE")).upper()
            a.operation = "DROP"
        elif isinstance(tree, exp.Copy):
            a.operation = "COPY INTO"
        else:
            a.operation = {
                exp.Insert: "INSERT", exp.Update: "UPDATE", exp.Delete: "DELETE",
                exp.Merge: "MERGE", exp.Alter: "ALTER", exp.TruncateTable: "TRUNCATE",
            }[type(tree)]

    copy_to = isinstance(tree, exp.Copy) and not tree.args.get("kind")
    for lit in tree.find_all(exp.Literal):
        if lit.is_string and str(lit.this).startswith("/Volumes/"):
            parts = str(lit.this)[len("/Volumes/"):].split("/")
            vol = ".".join(parts[:3]).lower() if parts[0] != "_staging" else "_staging"
            (a.volume_writes if copy_to else a.volume_reads).add(vol)

    for t in real_tables(tree):
        if t is target_node:
            continue
        name = _qualify(t, cat, sch)
        if name != a.target:
            a.reads.add(name)
    return a


def _check(db: Session, user: User, a: Analysis, internal_staging: bool = False) -> None:
    def deny(priv: str, name: str):
        raise PermissionDenied(f"Permissão negada: {user.email} precisa de {priv} em '{name}'.")

    for vol, priv in [(v, "SELECT") for v in a.volume_reads] + [(v, "MODIFY") for v in a.volume_writes]:
        if vol == "_staging":
            if not internal_staging:
                raise PermissionDenied("A área de staging é de uso interno da plataforma.")
            continue
        if vol.count(".") != 2:
            raise PermissionDenied("Use caminhos completos: /Volumes/<catálogo>/<schema>/<volume>/arquivo.")
        if not gov.has_privilege(db, user, priv, vol):
            deny(priv, f"volume {vol}")

    for name in a.reads:
        if not gov.has_privilege(db, user, "SELECT", name):
            deny("SELECT", name)
    if a.schema_target:
        catalog = a.schema_target.split(".")[0]
        if not gov.has_privilege(db, user, "MODIFY", catalog):
            deny("MODIFY", catalog)
    if a.target:
        lh = lakehouse()
        exists = lh.table_exists(a.target)
        scope = a.target if exists else a.target.rsplit(".", 1)[0]
        if not gov.has_privilege(db, user, "MODIFY", scope):
            deny("MODIFY", scope)


def _bookkeep(db: Session, user: User, a: Analysis, stmt: str, source: str) -> None:
    if a.create_kind == "SCHEMA" and a.schema_target:
        gov.ensure_meta(db, "schema", a.schema_target, user.email)
        return
    if a.drop_kind == "SCHEMA" and a.schema_target:
        gov.drop_meta(db, a.schema_target, cascade=True)
        return
    if not a.target or not a.operation:
        return
    if a.drop_kind:
        gov.drop_meta(db, a.target)
    elif a.create_kind in ("TABLE", "VIEW"):
        gov.ensure_meta(db, "table", a.target, user.email)
    db.add(TableHistory(
        full_name=a.target,
        version=gov.next_version(db, a.target),
        operation=a.operation,
        statement=stmt[:4000],
        user=user.email,
        source=source,
    ))
    if a.drop_kind:
        return
    for src in a.reads:
        edge = db.scalar(select(LineageEdge).where(LineageEdge.source == src, LineageEdge.target == a.target))
        if edge:
            edge.via = source
            edge.updated_at = utcnow()
        else:
            db.add(LineageEdge(source=src, target=a.target, via=source))


# ------------------------------------------------------------------ comandos de plataforma

def _rows(columns: list[str], rows: list[list[Any]]) -> ResultSet:
    return ResultSet(
        columns=[{"name": c, "type": "VARCHAR"} for c in columns], rows=rows, row_count=len(rows), statement_type="PLATFORM"
    )


def _qualify_name(kind: str, name: str, cat: str) -> str:
    parts = name.lower().split(".")
    if kind == "CATALOG":
        return parts[0]
    if kind == "SCHEMA":
        return name.lower() if len(parts) == 2 else f"{cat}.{parts[0]}"
    if len(parts) == 3:
        return name.lower()
    if len(parts) == 2:
        return f"{cat}.{name.lower()}"
    return f"{cat}.default.{parts[0]}"


def _platform_command(db: Session, user: User, sql: str, cat: str) -> ResultSet | None:
    text = sql.strip().rstrip(";").strip()
    lh = lakehouse()
    if _RE_SHOW_CATALOGS.match(text):
        return _rows(["catalog"], [[c] for c in lh.catalogs()])
    if m := _RE_CREATE_CATALOG.match(text):
        if user.role not in ("admin", "engineer"):
            raise PermissionDenied("Somente administradores e engenheiros podem criar catálogos.")
        from .storage import resolve_catalog_dir

        name = validate_ident(m.group(2), "catálogo")
        if lh.has_catalog(name):
            if m.group(1):
                return _rows(["status"], [[f"Catálogo {name} já existe"]])
            raise EngineError(f"O catálogo '{name}' já existe.")
        directory, _loc = resolve_catalog_dir(db, m.group(3))
        path = lh.create_catalog(name, directory)
        meta = gov.ensure_meta(db, "catalog", name, user.email, m.group(4) or "")
        meta.location = str(path)
        gov.ensure_meta(db, "schema", f"{name}.default", user.email)
        db.commit()
        return _rows(["status"], [[f"Catálogo {name} criado"]])
    if m := _RE_DROP_CATALOG.match(text):
        name = m.group(2).lower()
        if not lh.has_catalog(name):
            if m.group(1):
                return _rows(["status"], [[f"Catálogo {name} não existe"]])
            raise EngineError(f"O catálogo '{name}' não existe.")
        if not gov.can_manage(db, user, name):
            raise PermissionDenied(f"Somente o dono ou um administrador pode remover o catálogo '{name}'.")
        if not m.group(3) and any(lh.tables(name, s) for s in lh.schemas(name)):
            raise EngineError(f"O catálogo '{name}' não está vazio. Use DROP CATALOG {name} CASCADE.")
        lh.drop_catalog(name)
        gov.drop_meta(db, name, cascade=True)
        db.commit()
        return _rows(["status"], [[f"Catálogo {name} removido"]])
    if m := _RE_HISTORY.match(text):
        full = _qualify_name("TABLE", m.group(1), cat)
        if not gov.has_privilege(db, user, "SELECT", full):
            raise PermissionDenied(f"Permissão negada: SELECT em '{full}'.")
        hist = db.scalars(
            select(TableHistory).where(TableHistory.full_name == full).order_by(TableHistory.version.desc())
        ).all()
        return _rows(
            ["version", "timestamp", "user", "operation", "source", "statement"],
            [[h.version, h.ts.isoformat(), h.user, h.operation, h.source, h.statement] for h in hist],
        )
    if m := _RE_GRANT.match(text):
        action, priv, kind, name, principal = m.groups()
        priv = re.sub(r"\s+", " ", priv.upper())
        full = _qualify_name(kind.upper(), name, cat)
        if not gov.can_manage(db, user, full):
            raise PermissionDenied(f"Somente o dono, um administrador ou quem tem ALL PRIVILEGES gerencia '{full}'.")
        principal = principal.strip()
        if action.upper() == "GRANT":
            exists = db.scalar(select(Grant).where(
                Grant.principal == principal, Grant.securable_name == full, Grant.privilege == priv
            ))
            if not exists:
                db.add(Grant(principal=principal, securable_type=kind.lower(), securable_name=full,
                             privilege=priv, granted_by=user.email))
        else:
            db.execute(delete(Grant).where(
                Grant.principal == principal, Grant.securable_name == full, Grant.privilege == priv
            ))
        db.commit()
        verb = "concedido a" if action.upper() == "GRANT" else "revogado de"
        return _rows(["status"], [[f"{priv} em {full} {verb} {principal}"]])
    if m := _RE_SHOW_GRANTS.match(text):
        full = _qualify_name(m.group(1).upper(), m.group(2), cat)
        rows = db.scalars(select(Grant).where(Grant.securable_name.in_(gov.ancestry(full)))).all()
        owner = db.scalar(select(SecurableMeta.owner).where(SecurableMeta.full_name == full))
        out = [[owner, "OWNER", full, ""]] if owner else []
        out += [[g.principal, g.privilege, g.securable_name, g.granted_by] for g in rows]
        return _rows(["principal", "privilege", "object", "granted_by"], out)
    return None


# ------------------------------------------------------------------ API pública

def run_sql(
    db: Session,
    user: User,
    sql: str,
    *,
    source: str = "sql_editor",
    cluster_id: int | None = None,
    query_id: str | None = None,
    default_catalog: str = DEFAULT_CATALOG,
    register: dict[str, Any] | None = None,
    as_dataframe: bool = False,
    record_history: bool = True,
    limit: int | None = None,
    internal_staging: bool = False,
):
    started = time.perf_counter()
    status, error, row_count = "FINISHED", None, 0
    try:
        result = _platform_command(db, user, sql, default_catalog)
        if result is None:
            lh = lakehouse()
            statements = lh.split(sql)
            if not statements:
                raise EngineError("Nenhuma instrução SQL para executar.")
            analyses: list[Analysis | None] = []
            for stmt, stype in statements:
                if stype in BLOCKED_TYPES:
                    raise PermissionDenied(f"Instruções {stype} não são permitidas na plataforma.")
                if stype in ADMIN_ONLY_TYPES and user.role != "admin":
                    raise PermissionDenied(f"Instruções {stype} são restritas a administradores.")
                try:
                    a = analyze(stmt, default_catalog, ignore=set(register or {}))
                except sqlglot.errors.SqlglotError:
                    if user.role != "admin":
                        raise PermissionDenied(
                            "Não foi possível analisar a instrução para verificar permissões. "
                            "Reescreva-a em SQL padrão ou peça a um administrador."
                        ) from None
                    a = None
                if a:
                    _check(db, user, a, internal_staging)
                analyses.append(a)
            result = lh.run(
                statements, default_catalog=default_catalog, query_id=query_id,
                register=register, as_dataframe=as_dataframe, limit=limit,
            )
            for (stmt, _), a in zip(statements, analyses):
                if a:
                    _bookkeep(db, user, a, stmt, source)
            db.commit()
        if isinstance(result, ResultSet):
            row_count = result.row_count
        elif result is not None:
            row_count = len(result)
        return result
    except EngineError as exc:
        db.rollback()
        status, error = ("CANCELED" if "cancelada" in str(exc) else "FAILED"), str(exc)
        raise
    finally:
        if record_history:
            db.add(QueryHistory(
                sql=sql[:20000], user=user.email, status=status, source=source, cluster_id=cluster_id,
                duration_ms=int((time.perf_counter() - started) * 1000), row_count=row_count, error=error,
            ))
            db.commit()
