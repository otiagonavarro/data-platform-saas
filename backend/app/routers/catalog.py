"""Catalog Explorer: catálogos, schemas, tabelas, volumes, permissões e linhagem."""

import shutil
from collections import deque

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..engine import EngineError, lakehouse, quote_ident, validate_ident  # pyright: ignore[reportMissingImports]
from ..models import Grant, LineageEdge, QualityRule, SecurableMeta, TableHistory, User
from ..security import audit, current_user, require_writer
from ..services import governance as gov  # pyright: ignore[reportMissingImports]
from ..services.quality import latest_results  # pyright: ignore[reportMissingImports]
from ..services.sql import run_sql  # pyright: ignore[reportMissingImports]
from ..utils import iso, to_dict  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


def _meta_map(db: Session) -> dict[str, SecurableMeta]:
    return {m.full_name: m for m in db.scalars(select(SecurableMeta)).all()}


def _split3(full_name: str) -> tuple[str, str, str]:
    parts = full_name.lower().split(".")
    if len(parts) != 3:
        raise HTTPException(400, "Use o nome completo catálogo.schema.tabela.")
    return parts[0], parts[1], parts[2]


def _require_table(db: Session, user: User, full_name: str) -> str:
    full_name = full_name.lower()
    _split3(full_name)
    if not lakehouse().table_exists(full_name):
        raise HTTPException(404, f"A tabela '{full_name}' não existe.")
    if not gov.has_privilege(db, user, "SELECT", full_name):
        raise HTTPException(403, f"Você não tem SELECT em '{full_name}'.")
    return full_name


def _volumes(catalog: str, schema: str) -> list[str]:
    root = settings.volumes_dir / catalog / schema
    return sorted(p.name for p in root.iterdir() if p.is_dir()) if root.exists() else []


@router.get("/tree")
def tree(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    lh = lakehouse()
    meta = _meta_map(db)
    out = []
    for cat in lh.catalogs():
        schemas = []
        for sch in lh.schemas(cat):
            tables = []
            for t in lh.tables(cat, sch):
                full = f"{cat}.{sch}.{t['name']}"
                if not gov.has_privilege(db, user, "SELECT", full):
                    continue
                m = meta.get(full)
                tables.append({**t, "full_name": full, "layer": m.layer if m else gov.infer_layer(full),
                               "comment": m.comment if m else ""})
            m = meta.get(f"{cat}.{sch}")
            schemas.append({"name": sch, "full_name": f"{cat}.{sch}", "tables": tables,
                            "volumes": _volumes(cat, sch), "layer": m.layer if m else gov.infer_layer(f"{cat}.{sch}"),
                            "comment": m.comment if m else ""})
        m = meta.get(cat)
        out.append({"name": cat, "comment": m.comment if m else "", "owner": m.owner if m else None, "schemas": schemas,
                    "location": str(lh.catalog_path(cat).parent) if lh.catalog_path(cat) else None})
    return out


class CatalogIn(BaseModel):
    name: str
    comment: str = ""
    location: str | None = None  # nome de um local gerenciado; vazio = padrão


@router.post("/catalogs")
def create_catalog(body: CatalogIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    comment = body.comment.replace("'", "")
    location = f" MANAGED LOCATION '{body.location.replace(chr(39), '')}'" if body.location else ""
    run_sql(db, user, f"CREATE CATALOG {validate_ident(body.name, 'catálogo')}{location} COMMENT '{comment}'", source="catalog_ui")
    audit(db, user.email, "create_catalog", "catalog", body.name)
    return {"ok": True}


@router.delete("/catalogs/{name}")
def drop_catalog(name: str, cascade: bool = False, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    run_sql(db, user, f"DROP CATALOG {validate_ident(name, 'catálogo')}{' CASCADE' if cascade else ''}", source="catalog_ui")
    audit(db, user.email, "drop_catalog", "catalog", name, cascade=cascade)
    return {"ok": True}


class SchemaIn(BaseModel):
    catalog: str
    name: str
    comment: str = ""


@router.post("/schemas")
def create_schema(body: SchemaIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    cat, sch = validate_ident(body.catalog, "catálogo"), validate_ident(body.name, "schema")
    run_sql(db, user, f"CREATE SCHEMA {quote_ident(cat)}.{quote_ident(sch)}", source="catalog_ui")
    meta = gov.ensure_meta(db, "schema", f"{cat}.{sch}", user.email)
    meta.comment = body.comment
    db.commit()
    audit(db, user.email, "create_schema", "schema", f"{cat}.{sch}")
    return {"ok": True}


@router.delete("/schemas/{full_name}")
def drop_schema(full_name: str, cascade: bool = False, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    cat, sch = full_name.lower().split(".")
    run_sql(db, user, f"DROP SCHEMA {quote_ident(cat)}.{quote_ident(sch)}{' CASCADE' if cascade else ''}", source="catalog_ui")
    shutil.rmtree(settings.volumes_dir / cat / sch, ignore_errors=True)
    audit(db, user.email, "drop_schema", "schema", full_name, cascade=cascade)
    return {"ok": True}


@router.get("/tables/{full_name}")
def table_detail(full_name: str, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    full = _require_table(db, user, full_name)
    lh = lakehouse()
    cat, sch, tbl = _split3(full)
    info = next(t for t in lh.tables(cat, sch) if t["name"] == tbl)
    meta = gov.ensure_meta(db, "table", full, "system")
    db.commit()
    comments = meta.column_comments or {}
    columns = [{**c, "comment": comments.get(c["name"], "")} for c in lh.columns(full)]
    row_count = lh.run([(f"SELECT count(*) FROM {full}", "SELECT")]).rows[0][0]
    hist = db.scalars(select(TableHistory).where(TableHistory.full_name == full).order_by(TableHistory.version.desc())).all()
    rules = db.scalars(select(QualityRule).where(QualityRule.table_name == full)).all()
    latest = latest_results(db, [r.id for r in rules])
    upstream = db.scalar(select(func.count()).select_from(LineageEdge).where(LineageEdge.target == full))
    downstream = db.scalar(select(func.count()).select_from(LineageEdge).where(LineageEdge.source == full))
    return {
        "full_name": full,
        "catalog": cat,
        "schema": sch,
        "name": tbl,
        "type": info["type"],
        "columns": columns,
        "row_count": row_count,
        "meta": to_dict(meta),
        "view_sql": lh.view_sql(full) if info["type"] == "VIEW" else None,
        "version": hist[0].version if hist else 0,
        "last_modified": iso(hist[0].ts) if hist else iso(meta.updated_at),
        "last_operation": hist[0].operation if hist else None,
        "quality": {
            "rules": len(rules),
            "passing": sum(bool(r.passed) for r in latest.values()),
            "failing": sum(not r.passed for r in latest.values()),
        },
        "lineage": {"upstream": upstream, "downstream": downstream},
        "can_manage": gov.can_manage(db, user, full),
        "can_modify": gov.has_privilege(db, user, "MODIFY", full),
    }


@router.get("/tables/{full_name}/sample")
def sample(full_name: str, limit: int = 100, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    full = _require_table(db, user, full_name)
    res = run_sql(db, user, f"SELECT * FROM {full} LIMIT {min(max(limit, 1), 1000)}", source="catalog_ui", record_history=False)
    return res.to_dict()


@router.get("/tables/{full_name}/profile")
def profile(full_name: str, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    full = _require_table(db, user, full_name)
    res = lakehouse().run([(f"SUMMARIZE {full}", "SELECT")])
    return res.to_dict()


@router.get("/tables/{full_name}/history")
def history(full_name: str, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    full = full_name.lower()
    if not gov.has_privilege(db, user, "SELECT", full):
        raise HTTPException(403, f"Você não tem SELECT em '{full}'.")
    rows = db.scalars(select(TableHistory).where(TableHistory.full_name == full).order_by(TableHistory.version.desc())).all()
    return [to_dict(h) for h in rows]


class MetaPatch(BaseModel):
    comment: str | None = None
    layer: str | None = None
    tags: dict | None = None
    owner: str | None = None
    column_comments: dict[str, str] | None = None


@router.patch("/securables/{type_}/{full_name}")
def update_meta(type_: str, full_name: str, body: MetaPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    if type_ not in ("catalog", "schema", "table", "volume"):
        raise HTTPException(400, "Tipo inválido.")
    full = full_name.lower()
    if not gov.can_manage(db, user, full) and not gov.has_privilege(db, user, "MODIFY", full):
        raise HTTPException(403, "Você precisa ser dono ou ter MODIFY para editar os metadados.")
    meta = gov.ensure_meta(db, type_, full, user.email)
    changes = body.model_dump(exclude_none=True)
    if "layer" in changes and changes["layer"] not in (*gov.LAYERS, ""):
        raise HTTPException(400, "Camada deve ser bronze, silver ou gold.")
    if "owner" in changes and not gov.can_manage(db, user, full):
        raise HTTPException(403, "Somente o dono ou um administrador transfere a posse.")
    for k, v in changes.items():
        setattr(meta, k, (v or None) if k == "layer" else v)
    db.commit()
    audit(db, user.email, "update_metadata", type_, full, fields=list(changes))
    return to_dict(meta)


# ------------------------------------------------------------------ linhagem

@router.get("/lineage")
def lineage(table: str | None = None, depth: int = 3, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    edges = db.scalars(select(LineageEdge)).all()
    if table:
        table = table.lower()
        up = {}
        down = {}
        for e in edges:
            up.setdefault(e.target, []).append(e)
            down.setdefault(e.source, []).append(e)
        keep, seen = [], {table}
        for index, attr in ((up, "source"), (down, "target")):
            queue = deque([(table, 0)])
            while queue:
                node, d = queue.popleft()
                if d >= depth:
                    continue
                for e in index.get(node, []):
                    keep.append(e)
                    nxt = getattr(e, attr)
                    if nxt not in seen:
                        seen.add(nxt)
                        queue.append((nxt, d + 1))
        edges = list({e.id: e for e in keep}.values())
    names = {table} if table else set()
    for e in edges:
        names.update((e.source, e.target))
    meta = _meta_map(db)
    lh = lakehouse()
    nodes = [{
        "id": n, "layer": (meta[n].layer if n in meta else gov.infer_layer(n)),
        "exists": lh.table_exists(n), "owner": meta[n].owner if n in meta else None,
    } for n in sorted(names)]
    return {"nodes": nodes, "edges": [{"source": e.source, "target": e.target, "via": e.via, "updated_at": iso(e.updated_at)} for e in edges]}


# ------------------------------------------------------------------ permissões

class GrantIn(BaseModel):
    principal: str
    securable_type: str
    securable_name: str
    privilege: str


@router.get("/grants")
def list_grants(securable: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    q = select(Grant).order_by(Grant.securable_name, Grant.principal)
    if securable:
        q = q.where(Grant.securable_name.in_(gov.ancestry(securable.lower())))
    rows = db.scalars(q).all()
    return [to_dict(g, inherited=bool(securable) and g.securable_name != securable.lower()) for g in rows]


@router.post("/grants")
def add_grant(body: GrantIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    if body.privilege not in gov.PRIVILEGES:
        raise HTTPException(400, f"Privilégio deve ser um de: {', '.join(gov.PRIVILEGES)}.")
    run_sql(db, user, f"GRANT {body.privilege} ON {body.securable_type.upper()} {body.securable_name} TO `{body.principal}`",
            source="catalog_ui")
    audit(db, user.email, "grant", body.securable_type, body.securable_name, principal=body.principal, privilege=body.privilege)
    return {"ok": True}


@router.delete("/grants/{grant_id}")
def revoke_grant(grant_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    g = db.get(Grant, grant_id)
    if not g:
        raise HTTPException(404, "Permissão não encontrada.")
    if not gov.can_manage(db, user, g.securable_name):  # pyright: ignore[reportAttributeAccessIssue]
        raise HTTPException(403, "Você não gerencia este objeto.")
    db.delete(g)
    db.commit()
    audit(db, user.email, "revoke", g.securable_type, g.securable_name, principal=g.principal, privilege=g.privilege)  # pyright: ignore[reportAttributeAccessIssue]
    return {"ok": True}


# ------------------------------------------------------------------ volumes

def _volume_root(catalog: str, schema: str, volume: str):
    cat, sch, vol = (validate_ident(x, "nome") for x in (catalog, schema, volume))
    if not lakehouse().has_catalog(cat) or sch not in lakehouse().schemas(cat):
        raise HTTPException(404, f"Schema {cat}.{sch} não existe.")
    return settings.volumes_dir / cat / sch / vol, f"{cat}.{sch}.{vol}"


class VolumeIn(BaseModel):
    catalog: str
    schema_name: str
    name: str
    comment: str = ""


@router.post("/volumes")
def create_volume(body: VolumeIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    root, full = _volume_root(body.catalog, body.schema_name, body.name)
    if not gov.has_privilege(db, user, "MODIFY", full.rsplit(".", 1)[0]):
        raise HTTPException(403, "Você precisa de MODIFY no schema.")
    root.mkdir(parents=True, exist_ok=True)
    meta = gov.ensure_meta(db, "volume", full, user.email)
    meta.comment = body.comment
    db.commit()
    audit(db, user.email, "create_volume", "volume", full)
    return {"ok": True, "path": f"/Volumes/{full.replace('.', '/')}"}


@router.get("/volumes/{catalog}/{schema}/{volume}")
def list_volume(catalog: str, schema: str, volume: str, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    root, full = _volume_root(catalog, schema, volume)
    if not gov.has_privilege(db, user, "SELECT", full):
        raise HTTPException(403, "Você não tem acesso a este volume.")
    if not root.exists():
        raise HTTPException(404, "Volume não encontrado.")
    files = []
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            files.append({"name": rel, "size": p.stat().st_size, "path": f"/Volumes/{catalog}/{schema}/{volume}/{rel}",
                          "modified": p.stat().st_mtime})
    meta = db.scalar(select(SecurableMeta).where(SecurableMeta.type == "volume", SecurableMeta.full_name == full))
    return {"full_name": full, "path": f"/Volumes/{catalog}/{schema}/{volume}", "files": files,
            "meta": to_dict(meta) if meta else None}


@router.post("/volumes/{catalog}/{schema}/{volume}/files")
async def upload_to_volume(catalog: str, schema: str, volume: str, file: UploadFile = File(...),  # noqa: B008
                           user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    root, full = _volume_root(catalog, schema, volume)
    if not gov.has_privilege(db, user, "MODIFY", full.rsplit(".", 1)[0]):
        raise HTTPException(403, "Você precisa de MODIFY no schema para enviar arquivos.")
    name = (file.filename or "upload").replace("/", "_").replace("..", "_")
    root.mkdir(parents=True, exist_ok=True)
    gov.ensure_meta(db, "volume", full, user.email)
    db.commit()
    dest = root / name
    with dest.open("wb") as fh:
        while chunk := await file.read(1 << 20):
            fh.write(chunk)
    audit(db, user.email, "upload_file", "volume", full, file=name, size=dest.stat().st_size)
    return {"path": f"/Volumes/{catalog}/{schema}/{volume}/{name}", "size": dest.stat().st_size}


@router.delete("/volumes/{catalog}/{schema}/{volume}/files/{name:path}")
def delete_file(catalog: str, schema: str, volume: str, name: str, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    root, full = _volume_root(catalog, schema, volume)
    if not gov.has_privilege(db, user, "MODIFY", full.rsplit(".", 1)[0]):
        raise HTTPException(403, "Você precisa de MODIFY no schema.")
    target = (root / name).resolve()
    if not str(target).startswith(str(root.resolve())) or not target.is_file():
        raise HTTPException(404, "Arquivo não encontrado.")
    target.unlink()
    audit(db, user.email, "delete_file", "volume", full, file=name)
    return {"ok": True}


@router.delete("/volumes/{catalog}/{schema}/{volume}")
def drop_volume(catalog: str, schema: str, volume: str, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    root, full = _volume_root(catalog, schema, volume)
    if not gov.can_manage(db, user, full):
        raise HTTPException(403, "Somente o dono ou um administrador remove o volume.")
    shutil.rmtree(root, ignore_errors=True)
    db.execute(delete(SecurableMeta).where(SecurableMeta.type == "volume", SecurableMeta.full_name == full))
    db.execute(delete(Grant).where(or_(Grant.securable_name == full)))
    db.commit()
    audit(db, user.email, "drop_volume", "volume", full)
    return {"ok": True}


@router.get("/columns")
def all_columns(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    """Lista plana para autocompletar no editor SQL."""
    lh = lakehouse()
    out = []
    for cat in lh.catalogs():
        for sch in lh.schemas(cat):
            for t in lh.tables(cat, sch):
                full = f"{cat}.{sch}.{t['name']}"
                if gov.has_privilege(db, user, "SELECT", full):
                    try:
                        out.append({"table": full, "columns": [c["name"] for c in lh.columns(full)]})
                    except EngineError:
                        continue
    return out


@router.get("/managed-locations")
def managed_locations(user: User = Depends(require_writer), db: Session = Depends(get_db)):
    """Locais gerenciados disponíveis para novos catálogos (sem credenciais)."""
    from ..models import StorageLocation
    from ..services import platform

    default_id = platform.get(db, "storage")["default_managed_location_id"]
    rows = db.scalars(select(StorageLocation).where(StorageLocation.purpose == "managed").order_by(StorageLocation.name)).all()
    return [{"name": r.name, "url": r.url, "comment": r.comment, "is_default": r.id == default_id} for r in rows]
