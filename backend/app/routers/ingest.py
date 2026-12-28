"""Ingestão: arquivos em volumes -> tabelas Delta-like (CSV, Parquet, JSON) com pré-visualização."""

import urllib.request
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine import EngineError, lakehouse, volume_path  # pyright: ignore[reportMissingImports]
from ..models import Connection, StorageLocation, User
from ..security import audit, current_user, require_writer
from ..services import governance as gov  # pyright: ignore[reportMissingImports]
from ..services import connectors, ingestion, platform
from ..services.storage import can_use
from ..services.sql import run_sql  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api/ingest", tags=["ingest"])

READERS = {"csv": "read_csv_auto", "parquet": "read_parquet", "json": "read_json_auto"}


def _format_for(path: str, fmt: str | None) -> str:
    if fmt and fmt != "auto":
        if fmt not in READERS:
            raise HTTPException(400, "Formato deve ser csv, parquet ou json.")
        return fmt
    lower = path.lower()
    return next(
        (
            f
            for ext, f in (
                (".parquet", "parquet"),
                (".json", "json"),
                (".jsonl", "json"),
                (".ndjson", "json"),
            )
            if lower.endswith(ext)
        ),
        "csv",
    )


def _source_expr(path: str, fmt: str | None) -> str:
    volume_path(path)  # valida que está dentro de /Volumes
    safe = path.replace("'", "''")
    return f"{READERS[_format_for(path, fmt)]}('{safe}')"


def _volume_scope(path: str) -> str:
    parts = path[len("/Volumes/"):].split("/")
    return ".".join(parts[:3])


@router.get("/preview")
def preview(path: str, format: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    if not gov.has_privilege(db, user, "SELECT", _volume_scope(path)):
        raise HTTPException(403, "Você não tem acesso a este volume.")
    src = _source_expr(path, format)
    lh = lakehouse()
    try:
        sample = lh.run([(f"SELECT * FROM {src} LIMIT 50", "SELECT")])
        schema = lh.run([(f"DESCRIBE SELECT * FROM {src}", "SELECT")])
    except EngineError as exc:
        raise HTTPException(400, f"Não foi possível ler o arquivo: {exc}") from exc
    return {"format": _format_for(path, format), "sample": sample.to_dict(),
            "schema": [{"name": r[0], "type": r[1]} for r in schema.rows]}


class LoadIn(BaseModel):
    path: str
    table: str
    mode: str = "overwrite"  # overwrite | append
    format: str | None = None
    add_metadata: bool = True


@router.post("/load")
def load(body: LoadIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    if not gov.has_privilege(db, user, "SELECT", _volume_scope(body.path)):
        raise HTTPException(403, "Você não tem acesso a este volume.")
    if body.table.count(".") != 2:
        raise HTTPException(400, "Informe o destino como catálogo.schema.tabela.")
    src = _source_expr(body.path, body.format)
    cols = "*"
    if body.add_metadata:
        safe = body.path.replace("'", "''")
        cols = f"*, '{safe}' AS _source_file, now() AS _ingested_at"
    if body.mode == "append":
        stmt = f"INSERT INTO {body.table} BY NAME SELECT {cols} FROM {src}"
    elif body.mode == "overwrite":
        stmt = f"CREATE OR REPLACE TABLE {body.table} AS SELECT {cols} FROM {src}"
    else:
        raise HTTPException(400, "Modo deve ser overwrite ou append.")
    run_sql(db, user, stmt, source="ingest")
    count = lakehouse().run([(f"SELECT count(*) FROM {body.table}", "SELECT")]).rows[0][0]
    audit(db, user.email, "ingest", "table", body.table, path=body.path, mode=body.mode)
    return {"table": body.table.lower(), "row_count": count, "statement": stmt}


class UrlIn(BaseModel):
    url: str
    volume_path: str  # /Volumes/cat/schema/vol


@router.post("/from-url")
def from_url(body: UrlIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    limits = platform.get(db, "ingestion")
    if not limits["allow_url_download"]:
        raise HTTPException(403, "Download por URL está desativado nesta instalação.")
    max_bytes = int(limits["max_upload_mb"]) * (1 << 20)
    parsed = urlparse(body.url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(400, "Informe uma URL http(s) válida.")
    scope = _volume_scope(body.volume_path.rstrip("/") + "/x")
    if not gov.has_privilege(db, user, "MODIFY", scope.rsplit(".", 1)[0]):
        raise HTTPException(403, "Você precisa de MODIFY no schema do volume.")
    name = (parsed.path.rsplit("/", 1)[-1] or "download").replace("..", "_")
    dest_virtual = body.volume_path.rstrip("/") + "/" + name
    dest = volume_path(dest_virtual)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(body.url, timeout=30) as resp, dest.open("wb") as fh:
            total = 0
            while chunk := resp.read(1 << 20):
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(413, f"Arquivo maior que {limits['max_upload_mb']} MB.")
                fh.write(chunk)
    except OSError as exc:
        raise HTTPException(400, f"Falha ao baixar: {exc}") from exc
    audit(db, user.email, "ingest_url", "volume", scope, url=body.url)
    return {"path": dest_virtual, "size": dest.stat().st_size}


# ------------------------------------------------------------------ origens externas configuradas pelo administrador

@router.get("/sources")
def sources(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Locais externos e conexões que o papel do usuário pode usar (sem credenciais)."""
    locs = db.scalars(select(StorageLocation).where(StorageLocation.purpose == "external").order_by(StorageLocation.name)).all()
    conns = db.scalars(select(Connection).order_by(Connection.name)).all()
    return {
        "locations": [{"id": l.id, "name": l.name, "type": l.type, "url": l.url, "comment": l.comment} for l in locs if can_use(user, l)],
        "connections": [{"id": c.id, "name": c.name, "type": c.type, "host": (c.options or {}).get("host"),
                         "database": (c.options or {}).get("database"), "comment": c.comment} for c in conns if can_use(user, c)],
        "limits": platform.get(db, "ingestion"),
    }


def _location_for(db: Session, user: User, lid: int) -> StorageLocation:
    loc = db.get(StorageLocation, lid)
    if not loc or loc.purpose != "external" or not can_use(user, loc):
        raise HTTPException(404, "Local externo não encontrado ou sem acesso.")
    return loc


@router.get("/browse")
def browse(location_id: int, prefix: str = "", user: User = Depends(require_writer), db: Session = Depends(get_db)):
    loc = _location_for(db, user, location_id)
    repo = platform.get(db, "engine").get("extension_repository") or ""
    try:
        return {"location": loc.url, "objects": connectors.list_objects(loc, prefix, repo)}
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/tables")
def source_tables(connection_id: int, user: User = Depends(require_writer), db: Session = Depends(get_db)):
    conn = db.get(Connection, connection_id)
    if not conn or not can_use(user, conn):
        raise HTTPException(404, "Conexão não encontrada ou sem acesso.")
    repo = platform.get(db, "engine").get("extension_repository") or ""
    try:
        return {"tables": connectors.list_tables(conn, repo)}
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc


class ExternalIn(BaseModel):
    source: str  # storage | connection
    location_id: int | None = None
    connection_id: int | None = None
    object: str
    format: str | None = None
    target: str | None = None
    mode: str = "overwrite"
    incremental_column: str | None = None
    add_metadata: bool = True


@router.post("/external/preview")
def external_preview(body: ExternalIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):
    try:
        return ingestion.preview(db, user, body.model_dump())
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/external/run")
def external_run(body: ExternalIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):
    try:
        result = ingestion.run(db, user, body.model_dump())
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc
    audit(db, user.email, "ingest_external", "table", result["table"], source=result["source"], rows=result["rows_loaded"])
    return result


class ScheduleIn(ExternalIn):
    job_name: str
    cron: str


@router.post("/external/schedule")
def external_schedule(body: ScheduleIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):
    """Transforma a ingestão configurada num workflow agendado (tarefa 'ingest')."""
    from croniter import croniter

    from ..models import Job, JobTask
    from ..services.scheduler import next_fire

    cfg = body.model_dump(exclude={"job_name", "cron"})
    try:
        ingestion.resolve_source(db, user, cfg)
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not body.target or body.target.count(".") != 2:
        raise HTTPException(400, "Informe o destino como catálogo.schema.tabela.")
    if not croniter.is_valid(body.cron):
        raise HTTPException(400, "Expressão cron inválida.")
    job = Job(name=body.job_name, owner=user.email, schedule_cron=body.cron, schedule_enabled=True, next_run_at=next_fire(body.cron),
              description=f"Ingestão de {body.object} para {body.target}", tags={"tipo": "ingestao"})
    job.tasks = [JobTask(key="ingestao", type="ingest", config=cfg, max_retries=2)]
    db.add(job)
    db.commit()
    audit(db, user.email, "schedule_ingest", "job", job.id, target=body.target)
    return {"job_id": job.id}
