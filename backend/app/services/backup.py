"""Backups consistentes: catálogos (após CHECKPOINT, sob trava exclusiva), metastore e volumes."""

import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..engine import EngineError, lakehouse
from ..models import BackupRun, StorageLocation, utcnow
from . import platform

FOLDER = "lakeforge-backups"


def backup_root(db: Session) -> Path:
    cfg = platform.get(db, "backup")
    loc = db.get(StorageLocation, cfg.get("location_id")) if cfg.get("location_id") else None
    if not loc:
        raise EngineError("Configure o local dos backups em Administração → Backups.")
    if loc.type != "local":
        raise EngineError("Backups exigem um local do tipo diretório (disco, NFS ou bucket montado via s3fs/blobfuse/gcsfuse).")
    return Path(loc.url) / FOLDER


def _size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def run_backup(db: Session, by: str, trigger: str = "manual") -> BackupRun:
    run = BackupRun(trigger=trigger, triggered_by=by)
    db.add(run)
    db.commit()
    try:
        cfg = platform.get(db, "backup")
        root = backup_root(db)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dest = root / stamp
        dest.mkdir(parents=True, exist_ok=False)
        lh = lakehouse()
        catalogs = {name: str(lh.catalog_path(name)) for name in lh.catalogs()}
        lh.snapshot_catalogs(dest / "catalogs")
        src = sqlite3.connect(settings.data_dir / "metastore.db")
        dst = sqlite3.connect(dest / "metastore.db")
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        if cfg.get("include_volumes") and settings.volumes_dir.exists():
            shutil.copytree(settings.volumes_dir, dest / "volumes", ignore=shutil.ignore_patterns("_staging"))
        (dest / "manifest.json").write_text(json.dumps({
            "created_at": stamp, "catalogs": catalogs, "volumes_root": str(settings.volumes_dir),
            "data_dir": str(settings.data_dir), "deployment": platform.get(db, "deployment"),
        }, indent=2, ensure_ascii=False))
        run.path, run.size_bytes, run.status = str(dest), _size(dest), "SUCCESS"
        run.message = f"{len(catalogs)} catálogo(s), metastore{' e volumes' if cfg.get('include_volumes') else ''}"
        old = sorted([p for p in root.iterdir() if p.is_dir()], reverse=True)[int(cfg.get("retain", 7)):]
        for p in old:
            shutil.rmtree(p, ignore_errors=True)
        if old:
            run.message += f"; {len(old)} backup(s) antigo(s) removido(s)"
    except Exception as exc:  # o registro do backup guarda qualquer falha para o painel de prontidão
        run.status, run.message = "FAILED", str(exc)
    run.ended_at = utcnow()
    db.commit()
    return run


def last_success(db: Session) -> BackupRun | None:
    return db.scalar(select(BackupRun).where(BackupRun.status == "SUCCESS").order_by(BackupRun.id.desc()))
