"""Locais de armazenamento: o gerenciado guarda catálogos/volumes; os externos são origens de ingestão."""

import os
import re
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal
from ..engine import EngineConfig, EngineError
from ..models import SecurableMeta, StorageLocation, User
from . import platform

LOCATION_TYPES = {"local", "s3", "azure", "gcs"}
URL_PATTERNS = {
    "s3": re.compile(r"^s3://[a-z0-9][a-z0-9.\-]{1,62}(/[\w.\-/=]*)?$"),
    "gcs": re.compile(r"^(gs|gcs)://[a-z0-9][a-z0-9._\-]{1,62}(/[\w.\-/=]*)?$"),
    "azure": re.compile(r"^(az|azure|abfss)://[\w.\-@]+(/[\w.\-/=]*)?$"),
}
CREDENTIAL_FIELDS = {
    "s3": {"key_id", "secret", "session_token"},
    "gcs": {"key_id", "secret"},
    "azure": {"connection_string"},
    "local": set(),
}


def validate_location(purpose: str, type_: str, url: str, options: dict) -> str:
    if purpose not in ("managed", "external"):
        raise EngineError("Finalidade deve ser managed ou external.")
    if type_ not in LOCATION_TYPES:
        raise EngineError("Tipo deve ser local, s3, azure ou gcs.")
    if purpose == "managed" and type_ != "local":
        raise EngineError(
            "O armazenamento gerenciado precisa ser um disco montado no servidor (EBS, Managed Disk, Persistent Disk, "
            "SAN/NFS). Buckets entram como locais externos de ingestão."
        )
    url = url.strip()
    if type_ == "local":
        if not url.startswith("/"):
            raise EngineError("Informe um caminho absoluto, ex.: /mnt/lakeforge.")
        url = str(Path(url).resolve())
    else:
        url = url.rstrip("/")
        if not URL_PATTERNS[type_].match(url):
            raise EngineError(f"URL inválida para {type_}. Ex.: " + {"s3": "s3://bucket/prefixo", "gcs": "gs://bucket/prefixo",
                                                                     "azure": "az://container/prefixo"}[type_])
    auth = options.get("auth", "keys")
    if auth not in ("keys", "instance"):
        raise EngineError("Autenticação deve ser keys ou instance.")
    return url


def check_writable(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".lakeforge-probe-{uuid.uuid4().hex}"
        probe.write_text("ok")
        probe.unlink()
    except OSError as exc:
        raise EngineError(f"Sem permissão de escrita em {path}: {exc.strerror or exc}") from exc


def free_space(path: Path) -> tuple[int, int]:
    import shutil

    usage = shutil.disk_usage(path)
    return usage.free, usage.total


def can_use(user: User, loc) -> bool:
    return user.role == "admin" or user.role in (loc.allowed_roles or [])


def default_managed(db: Session) -> StorageLocation | None:
    loc_id = platform.get(db, "storage")["default_managed_location_id"]
    return db.get(StorageLocation, loc_id) if loc_id else None


def managed_catalog_dir(loc: StorageLocation) -> Path:
    return Path(loc.url) / "catalogs"


def resolve_catalog_dir(db: Session, location_name: str | None) -> tuple[Path | None, StorageLocation | None]:
    if not location_name:
        loc = default_managed(db)
        return (managed_catalog_dir(loc), loc) if loc else (None, None)
    loc = db.scalar(select(StorageLocation).where(StorageLocation.name == location_name, StorageLocation.purpose == "managed"))
    if not loc:
        raise EngineError(f"Local gerenciado '{location_name}' não existe.")
    return managed_catalog_dir(loc), loc


def apply_runtime_paths(db: Session) -> None:
    """Aponta catálogos e volumes padrão para o local gerenciado escolhido no setup."""
    loc = default_managed(db)
    st = platform.get(db, "storage")
    settings.catalogs_override = managed_catalog_dir(loc) if loc else None
    settings.volumes_override = Path(st["volumes_root"]) if st.get("volumes_root") else None


def engine_config() -> EngineConfig:
    with SessionLocal() as db:
        catalog_paths = {
            m.full_name: Path(m.location)
            for m in db.scalars(select(SecurableMeta).where(SecurableMeta.type == "catalog", SecurableMeta.location.is_not(None)))
        }
        managed = [managed_catalog_dir(l) for l in db.scalars(select(StorageLocation).where(StorageLocation.purpose == "managed"))]
        eng = platform.get(db, "engine")
    for d in managed:
        d.mkdir(parents=True, exist_ok=True)
    return EngineConfig(catalog_paths=catalog_paths, allowed_dirs=managed,
                        memory_limit=eng.get("memory_limit") or "", threads=eng.get("threads"))


def env_hint() -> dict:
    return {"running_in_container": os.path.exists("/.dockerenv"), "data_dir": str(settings.data_dir)}


def ensure_legacy_defaults(db: Session) -> None:
    """Upgrade de instalações anteriores ao blueprint: registra o diretório de dados como local gerenciado padrão."""
    from ..models import User

    if platform.get(db, "storage")["default_managed_location_id"] or not db.scalar(select(User.id).limit(1)):
        return
    loc = db.scalar(select(StorageLocation).where(StorageLocation.name == "gerenciado-padrao"))
    if loc is None:
        loc = StorageLocation(name="gerenciado-padrao", purpose="managed", type="local", url=str(settings.data_dir.resolve()),
                              comment="Diretório de dados existente (migrado)", created_by="sistema")
        db.add(loc)
        db.commit()
    platform.put(db, "storage", {"default_managed_location_id": loc.id}, "sistema", internal=True)
    platform.put(db, "organization", {"setup_completed": True}, "sistema", internal=True)
