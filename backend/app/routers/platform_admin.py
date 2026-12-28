"""Administração do blueprint: tudo o que muda de cliente para cliente."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..crypto import encrypt_dict
from ..db import get_db
from ..engine import EngineError, reload_lakehouse
from ..models import BackupRun, Connection, SecurableMeta, StorageLocation, User, utcnow
from ..security import audit, require_admin
from ..services import ai, backup, connectors, platform, readiness, storage
from ..services.scheduler import next_fire
from ..utils import to_dict

router = APIRouter(prefix="/api/admin", tags=["platform"])


def _public(obj, **extra) -> dict:
    data = to_dict(obj, exclude={"credentials"}, **extra)
    data["credential_fields"] = sorted((obj.credentials or {}).keys())
    return data


def _repo(db: Session) -> str:
    return platform.get(db, "engine").get("extension_repository") or ""


# ------------------------------------------------------------------ configurações

@router.get("/config")
def get_config(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return {"settings": platform.get_all(db), "targets": platform.TARGETS, "ai_providers": platform.AI_PROVIDERS, "sizes": platform.SIZES}


@router.put("/config/{section}")
def put_config(section: str, body: dict, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        if section == "backup" and body.get("enabled") is not None:
            cron = body.get("cron") or platform.get(db, "backup")["cron"]
            body["next_run_at"] = next_fire(cron).isoformat() if body.get("enabled") else None
        data = platform.put(db, section, body, admin.email)
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc
    audit(db, admin.email, "update_config", "platform", section, fields=sorted(k for k in body if k != "api_key"))
    if section == "engine":
        reload_lakehouse()
    return data


@router.post("/engine/reload")
def reload_engine(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    lh = reload_lakehouse()
    audit(db, admin.email, "reload_engine", "platform", "engine")
    return {"catalogs": lh.catalogs(), "allowed_dirs": [str(d) for d in lh.allowed_dirs]}


@router.get("/readiness")
def get_readiness(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    items = readiness.checklist(db)
    return {"items": items, "summary": {s: sum(1 for i in items if i["status"] == s) for s in ("ok", "warn", "fail", "info")}}


@router.post("/ai/test")
def test_ai(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        return ai.test(db)
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc


# ------------------------------------------------------------------ locais de armazenamento

class LocationIn(BaseModel):
    name: str
    purpose: str = "external"
    type: str = "local"
    url: str
    options: dict = Field(default_factory=dict)
    credentials: dict = Field(default_factory=dict)
    allowed_roles: list[str] = Field(default_factory=lambda: ["admin", "engineer"])
    comment: str = ""


def _validate_location_body(body: LocationIn) -> str:
    url = storage.validate_location(body.purpose, body.type, body.url, body.options)
    unknown = set(body.credentials) - storage.CREDENTIAL_FIELDS[body.type]
    if unknown:
        raise EngineError(f"Campos de credencial não suportados para {body.type}: {', '.join(sorted(unknown))}.")
    if any(r not in platform.ROLES for r in body.allowed_roles):
        raise EngineError("Papéis inválidos.")
    return url


@router.get("/locations")
def list_locations(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    default_id = platform.get(db, "storage")["default_managed_location_id"]
    out = []
    for loc in db.scalars(select(StorageLocation).order_by(StorageLocation.purpose.desc(), StorageLocation.name)).all():
        extra = {"is_default": loc.id == default_id}
        if loc.purpose == "managed":
            extra["catalogs"] = db.scalars(select(SecurableMeta.full_name).where(
                SecurableMeta.type == "catalog", SecurableMeta.location.like(loc.url + "%"))).all()
            try:
                free, total = storage.free_space(Path(loc.url))
                extra.update(free_bytes=free, total_bytes=total)
            except OSError:
                pass
        out.append(_public(loc, **extra))
    return out


@router.post("/locations")
def create_location(body: LocationIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        url = _validate_location_body(body)
        if db.scalar(select(StorageLocation).where(StorageLocation.name == body.name)):
            raise EngineError("Já existe um local com esse nome.")
        if body.purpose == "managed":
            storage.check_writable(Path(url))
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc
    loc = StorageLocation(name=body.name, purpose=body.purpose, type=body.type, url=url, options=body.options,
                          credentials=encrypt_dict(body.credentials), allowed_roles=body.allowed_roles,
                          comment=body.comment, created_by=admin.email)
    db.add(loc)
    db.commit()
    if loc.purpose == "managed":
        reload_lakehouse()  # novo diretório precisa entrar na lista de diretórios permitidos do motor
    audit(db, admin.email, "create_location", "location", loc.name, type=loc.type, purpose=loc.purpose)
    return _public(loc)


@router.put("/locations/{lid}")
def update_location(lid: int, body: LocationIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    loc = db.get(StorageLocation, lid)
    if not loc:
        raise HTTPException(404, "Local não encontrado.")
    if loc.purpose == "managed" and (body.url.rstrip("/") != loc.url or body.type != loc.type):
        raise HTTPException(400, "O caminho de um local gerenciado não pode mudar: os catálogos já vivem nele. Crie outro local.")
    try:
        url = _validate_location_body(body)
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc
    loc.name, loc.url, loc.type, loc.options = body.name, url, body.type, body.options
    loc.allowed_roles, loc.comment = body.allowed_roles, body.comment
    if body.credentials:  # credencial vazia = manter a atual
        loc.credentials = encrypt_dict(body.credentials)
    loc.last_test_ok = None
    db.commit()
    audit(db, admin.email, "update_location", "location", loc.name)
    return _public(loc)


@router.delete("/locations/{lid}")
def delete_location(lid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    loc = db.get(StorageLocation, lid)
    if not loc:
        raise HTTPException(404, "Local não encontrado.")
    if loc.purpose == "managed":
        used = db.scalar(select(func.count()).select_from(SecurableMeta).where(
            SecurableMeta.type == "catalog", SecurableMeta.location.like(loc.url + "%")))
        if used or loc.id == platform.get(db, "storage")["default_managed_location_id"]:
            raise HTTPException(400, "Este local gerenciado guarda catálogos ou é o padrão e não pode ser removido.")
    if platform.get(db, "backup").get("location_id") == loc.id:
        raise HTTPException(400, "Este local recebe os backups. Troque o destino dos backups antes.")
    db.delete(loc)
    db.commit()
    audit(db, admin.email, "delete_location", "location", loc.name)
    return {"ok": True}


@router.post("/locations/{lid}/test")
def test_location(lid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    loc = db.get(StorageLocation, lid)
    if not loc:
        raise HTTPException(404, "Local não encontrado.")
    try:
        if loc.purpose == "managed":
            storage.check_writable(Path(loc.url))
            message = "Gravável."
        else:
            message = connectors.test_location(loc, _repo(db))
        loc.last_test_ok = True
    except EngineError as exc:
        message, loc.last_test_ok = str(exc), False
    loc.last_test_message, loc.last_tested_at = message, utcnow()
    db.commit()
    return _public(loc)


@router.post("/locations/{lid}/default")
def make_default(lid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    loc = db.get(StorageLocation, lid)
    if not loc or loc.purpose != "managed":
        raise HTTPException(400, "Só locais gerenciados podem ser o padrão de novos catálogos.")
    platform.put(db, "storage", {"default_managed_location_id": loc.id}, admin.email, internal=True)
    storage.apply_runtime_paths(db)
    reload_lakehouse()
    audit(db, admin.email, "default_location", "location", loc.name)
    return {"ok": True}


# ------------------------------------------------------------------ conexões

class ConnectionIn(BaseModel):
    name: str
    type: str = "postgres"
    options: dict = Field(default_factory=dict)  # host, port, database, user
    password: str = ""
    allowed_roles: list[str] = Field(default_factory=lambda: ["admin", "engineer"])
    comment: str = ""


def _validate_connection(body: ConnectionIn) -> None:
    if body.type not in ("postgres", "mysql"):
        raise HTTPException(400, "Tipo deve ser postgres ou mysql.")
    for f in ("host", "database", "user"):
        if not str(body.options.get(f, "")).strip():
            raise HTTPException(400, f"Informe o campo '{f}'.")


@router.get("/connections")
def list_connections(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [_public(c) for c in db.scalars(select(Connection).order_by(Connection.name)).all()]


@router.post("/connections")
def create_connection(body: ConnectionIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    _validate_connection(body)
    if db.scalar(select(Connection).where(Connection.name == body.name)):
        raise HTTPException(400, "Já existe uma conexão com esse nome.")
    conn = Connection(name=body.name, type=body.type, options=body.options, credentials=encrypt_dict({"password": body.password}),
                      allowed_roles=body.allowed_roles, comment=body.comment, created_by=admin.email)
    db.add(conn)
    db.commit()
    audit(db, admin.email, "create_connection", "connection", conn.name, type=conn.type, host=body.options.get("host"))
    return _public(conn)


@router.put("/connections/{cid}")
def update_connection(cid: int, body: ConnectionIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    conn = db.get(Connection, cid)
    if not conn:
        raise HTTPException(404, "Conexão não encontrada.")
    _validate_connection(body)
    conn.name, conn.type, conn.options, conn.allowed_roles, conn.comment = body.name, body.type, body.options, body.allowed_roles, body.comment
    if body.password:
        conn.credentials = encrypt_dict({"password": body.password})
    conn.last_test_ok = None
    db.commit()
    audit(db, admin.email, "update_connection", "connection", conn.name)
    return _public(conn)


@router.delete("/connections/{cid}")
def delete_connection(cid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    conn = db.get(Connection, cid)
    if not conn:
        raise HTTPException(404, "Conexão não encontrada.")
    db.delete(conn)
    db.commit()
    audit(db, admin.email, "delete_connection", "connection", conn.name)
    return {"ok": True}


@router.post("/connections/{cid}/test")
def test_connection(cid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    conn = db.get(Connection, cid)
    if not conn:
        raise HTTPException(404, "Conexão não encontrada.")
    try:
        message, conn.last_test_ok = connectors.test_connection(conn, _repo(db)), True
    except EngineError as exc:
        message, conn.last_test_ok = str(exc), False
    conn.last_test_message, conn.last_tested_at = message, utcnow()
    db.commit()
    return _public(conn)


# ------------------------------------------------------------------ backups

@router.get("/backups")
def list_backups(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [to_dict(b) for b in db.scalars(select(BackupRun).order_by(BackupRun.id.desc()).limit(50)).all()]


@router.post("/backups")
def run_backup_now(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    run = backup.run_backup(db, admin.email, "manual")
    audit(db, admin.email, "run_backup", "backup", run.id, status=run.status)
    if run.status != "SUCCESS":
        raise HTTPException(400, run.message)
    return to_dict(run)
