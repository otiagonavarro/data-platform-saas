"""Ingestão de origens externas (locais de armazenamento e bancos) para tabelas governadas."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..engine import EngineError, lakehouse
from ..models import Connection, LineageEdge, StorageLocation, User, utcnow
from . import connectors, platform
from . import governance as gov
from .sql import run_sql
from .storage import can_use

STAGING = "_staging"


def _repository(db: Session) -> str:
    return platform.get(db, "engine").get("extension_repository") or ""


def resolve_source(db: Session, user: User, cfg: dict[str, Any]):
    kind = cfg.get("source")
    if kind == "storage":
        src = db.get(StorageLocation, cfg.get("location_id"))
        if not src or src.purpose != "external":
            raise EngineError("Local externo não encontrado.")
    elif kind == "connection":
        src = db.get(Connection, cfg.get("connection_id"))
        if not src:
            raise EngineError("Conexão não encontrada.")
    else:
        raise EngineError("Origem deve ser storage ou connection.")
    if not can_use(user, src):
        raise EngineError(f"Seu papel não tem acesso à origem '{src.name}'. Peça a um administrador.")
    if not cfg.get("object"):
        raise EngineError("Informe o arquivo/prefixo (armazenamento) ou a tabela (banco) de origem.")
    return kind, src


def source_label(kind: str, src, obj: str) -> str:
    return f"external:{'storage' if kind == 'storage' else src.type}:{src.name}/{obj}"


def preview(db: Session, user: User, cfg: dict[str, Any]) -> dict[str, Any]:
    kind, src = resolve_source(db, user, cfg)
    repo = _repository(db)
    if kind == "storage":
        return connectors.preview_location(src, cfg["object"], cfg.get("format"), repo)
    return connectors.preview_table(src, cfg["object"], repo)


def run(db: Session, user: User, cfg: dict[str, Any], source: str = "ingest") -> dict[str, Any]:
    kind, src = resolve_source(db, user, cfg)
    target = (cfg.get("target") or "").lower()
    if target.count(".") != 2:
        raise EngineError("Informe o destino como catálogo.schema.tabela.")
    mode = cfg.get("mode", "overwrite")
    if mode not in ("overwrite", "append"):
        raise EngineError("Modo deve ser overwrite ou append.")
    lh = lakehouse()
    exists = lh.table_exists(target)
    if not gov.has_privilege(db, user, "MODIFY", target if exists else target.rsplit(".", 1)[0]):
        raise EngineError(f"Você precisa de MODIFY em '{target}' para ingerir dados nela.")
    watermark = None
    inc = cfg.get("incremental_column")
    if inc and mode == "append" and exists:
        if inc not in {c["name"] for c in lh.columns(target)}:
            raise EngineError(f"A coluna incremental '{inc}' não existe em {target}.")
        watermark = lh.run([(f'SELECT max("{inc}") FROM {target}', "SELECT")]).rows[0][0]

    staging = settings.volumes_dir / STAGING
    staging.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.parquet"
    out = staging / name
    repo = _repository(db)
    try:
        if kind == "storage":
            extracted = connectors.extract_location(src, cfg["object"], cfg.get("format"), out, repo)
        else:
            extracted = connectors.extract_table(src, cfg["object"], out, repo, inc if mode == "append" else None, watermark)
        label = source_label(kind, src, cfg["object"])
        cols = f"*, '{label.replace(chr(39), '')}' AS _source, now() AS _ingested_at" if cfg.get("add_metadata", True) else "*"
        reader = f"read_parquet('/Volumes/{STAGING}/{name}')"
        if mode == "append" and exists:
            stmt = f"INSERT INTO {target} BY NAME SELECT {cols} FROM {reader}"
        else:
            stmt = f"CREATE OR REPLACE TABLE {target} AS SELECT {cols} FROM {reader}"
        if extracted or not (mode == "append" and exists):
            run_sql(db, user, stmt, source=source, internal_staging=True)
    finally:
        out.unlink(missing_ok=True)

    edge = db.scalar(select(LineageEdge).where(LineageEdge.source == label, LineageEdge.target == target))
    if edge:
        edge.via, edge.updated_at = source, utcnow()
    else:
        db.add(LineageEdge(source=label, target=target, via=source))
    db.commit()
    total = lh.run([(f"SELECT count(*) FROM {target}", "SELECT")]).rows[0][0]
    return {"table": target, "rows_loaded": extracted, "row_count": total, "watermark": watermark, "source": label}
