"""Primeira execução no cliente: o administrador define organização, nuvem, armazenamento, catálogo e IA."""

import hmac
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..engine import EngineError, lakehouse, reload_lakehouse, validate_ident
from ..models import Cluster, StorageLocation, User
from ..security import audit, create_access_token, hash_password
from ..services import governance as gov
from ..services import platform, storage
from ..services.sql import run_sql
from .auth import public_user

router = APIRouter(prefix="/api/setup", tags=["setup"])


def _needs_setup(db: Session) -> bool:
    return not db.scalar(select(func.count()).select_from(User))


@router.get("/status")
def status(db: Session = Depends(get_db)):
    return {
        "needs_setup": _needs_setup(db),
        "requires_token": bool(settings.setup_token),
        "organization": platform.get(db, "organization")["name"],
        "default_storage_path": str(settings.data_dir),
    }


@router.get("/presets")
def presets():
    return {"targets": platform.TARGETS, "ai_providers": platform.AI_PROVIDERS, "sizes": platform.SIZES}


class AdminIn(BaseModel):
    name: str
    email: str
    password: str


class SetupIn(BaseModel):
    organization: dict = Field(default_factory=dict)  # name, domain
    admin: AdminIn
    deployment: dict = Field(default_factory=dict)  # target, region, environment
    storage_path: str
    catalog: dict = Field(default_factory=dict)  # name, medallion
    ai: dict = Field(default_factory=lambda: {"provider": "disabled"})
    security: dict = Field(default_factory=dict)
    demo: bool = False


@router.post("")
def setup(body: SetupIn, db: Session = Depends(get_db), x_setup_token: str | None = Header(default=None)):
    if not _needs_setup(db):
        raise HTTPException(409, "A plataforma já foi configurada.")
    if settings.setup_token and not hmac.compare_digest(x_setup_token or "", settings.setup_token):
        raise HTTPException(403, "Token de setup inválido. Use o valor de LF_SETUP_TOKEN definido na implantação.")
    org_name = (body.organization.get("name") or "").strip()
    if not org_name:
        raise HTTPException(400, "Informe o nome da organização.")
    email = body.admin.email.strip().lower()
    domain = (body.organization.get("domain") or "").strip().lower().lstrip("@")
    try:
        platform.put(db, "deployment", body.deployment, email, internal=True)
        sec = {"allowed_email_domains": [domain] if domain else [], **body.security}
        platform.put(db, "security", sec, email, internal=True)
        min_len = platform.get(db, "security")["password_min_length"]
        if len(body.admin.password) < min_len:
            raise EngineError(f"A senha do administrador precisa de pelo menos {min_len} caracteres.")
        if domain and not email.endswith("@" + domain):
            raise EngineError(f"O e-mail do administrador precisa ser do domínio {domain}.")
        root = Path(storage.validate_location("managed", "local", body.storage_path, {}))
        storage.check_writable(root)
        loc = db.scalar(select(StorageLocation).where(StorageLocation.name == "gerenciado-padrao"))
        if loc is None:  # uma tentativa de setup anterior pode ter parado no meio
            loc = StorageLocation(name="gerenciado-padrao", purpose="managed", type="local", created_by=email,
                                  comment="Armazenamento gerenciado definido no setup")
            db.add(loc)
        loc.url, loc.last_test_ok, loc.last_test_message = str(root), True, "Gravável no setup"
        db.commit()
        platform.put(db, "storage", {"default_managed_location_id": loc.id, "volumes_root": str(root / "volumes")}, email, internal=True)
        ai_cfg = {"provider": "disabled", **body.ai}
        platform.put(db, "ai", ai_cfg, email, internal=True)
        platform.put(db, "organization", {"name": org_name, "domain": domain, "setup_completed": True}, email, internal=True)
    except EngineError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc

    storage.apply_runtime_paths(db)
    reload_lakehouse()
    admin = User(email=email, name=body.admin.name.strip() or email, role="admin", password_hash=hash_password(body.admin.password))
    db.add(admin)
    db.commit()

    catalog = (body.catalog.get("name") or "").strip().lower()
    if catalog:
        name = validate_ident(catalog, "catálogo")
        if not lakehouse().has_catalog(name):
            run_sql(db, admin, f"CREATE CATALOG {name} COMMENT 'Catálogo principal de {org_name.replace(chr(39), '')}'", source="setup", record_history=False)
        if body.catalog.get("medallion", True):
            for layer, desc in (("bronze", "Dados brutos, como chegam das origens"), ("silver", "Dados limpos e conformados"),
                                ("gold", "Agregados prontos para o negócio")):
                run_sql(db, admin, f"CREATE SCHEMA IF NOT EXISTS {name}.{layer}", source="setup", record_history=False)
                meta = gov.ensure_meta(db, "schema", f"{name}.{layer}", admin.email, desc)
                meta.comment, meta.layer = desc, layer
            (settings.volumes_dir / name / "bronze" / "landing").mkdir(parents=True, exist_ok=True)
            gov.ensure_meta(db, "volume", f"{name}.bronze.landing", admin.email, "Arquivos recebidos para ingestão")
            db.commit()
    warehouse = Cluster(name="Warehouse padrão", kind="sql_warehouse", size="S", created_by=admin.email,
                        autoterminate_minutes=platform.get(db, "compute_policy")["default_autoterminate_minutes"])
    db.add(warehouse)
    db.commit()
    if body.demo:
        from ..seed import seed_demo

        seed_demo(db, admin)
    audit(db, admin.email, "platform_setup", "platform", org_name, target=body.deployment.get("target"),
          ai=ai_cfg.get("provider"), catalog=catalog, demo=body.demo)
    return {"token": create_access_token(admin), "user": public_user(admin)}
