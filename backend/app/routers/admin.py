import platform
from datetime import timedelta

import duckdb
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import AuditLog, Grant, Secret, User, utcnow
from ..security import audit, current_user, hash_password, require_admin, require_writer
from ..crypto import encrypt
from ..services import platform as platform_cfg
from ..services.kernel import kernels  # pyright: ignore[reportMissingImports]
from ..utils import to_dict  # pyright: ignore[reportMissingImports]
from .auth import public_user

router = APIRouter(prefix="/api/admin", tags=["admin"])
ROLES = ("admin", "engineer", "analyst")


class UserIn(BaseModel):
    email: str
    name: str
    password: str
    role: str = "engineer"


class UserPatch(BaseModel):
    name: str | None = None
    role: str | None = None
    active: bool | None = None
    password: str | None = None


@router.get("/users")
def list_users(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    return [public_user(u) for u in db.scalars(select(User).order_by(User.name)).all()]


@router.post("/users")
def create_user(body: UserIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):  # noqa: B008
    email = body.email.strip().lower()
    sec = platform_cfg.get(db, "security")
    if body.role not in ROLES:
        raise HTTPException(400, f"Papel deve ser um de: {', '.join(ROLES)}.")
    if len(body.password) < sec["password_min_length"]:
        raise HTTPException(400, f"A senha precisa de pelo menos {sec['password_min_length']} caracteres.")
    if sec["allowed_email_domains"] and email.rsplit("@", 1)[-1] not in sec["allowed_email_domains"]:
        raise HTTPException(400, f"Só e-mails dos domínios {', '.join(sec['allowed_email_domains'])} são aceitos.")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Já existe um usuário com esse e-mail.")
    u = User(email=email, name=body.name, role=body.role, password_hash=hash_password(body.password))
    db.add(u)
    db.commit()
    audit(db, admin.email, "create_user", "user", u.id, email=email, role=body.role)
    return public_user(u)


@router.patch("/users/{uid}")
def update_user(uid: int, body: UserPatch, admin: User = Depends(require_admin), db: Session = Depends(get_db)):  # noqa: B008
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "Usuário não encontrado.")
    if body.role and body.role not in ROLES:
        raise HTTPException(400, f"Papel deve ser um de: {', '.join(ROLES)}.")
    if u.id == admin.id and (body.role not in (None, "admin") or body.active is False):  # pyright: ignore[reportAttributeAccessIssue]
        raise HTTPException(400, "Você não pode remover o próprio acesso de administrador.")
    if body.name:
        u.name = body.name  # pyright: ignore[reportAttributeAccessIssue]
    if body.role:
        u.role = body.role  # pyright: ignore[reportAttributeAccessIssue]
    if body.active is not None:
        u.active = body.active  # pyright: ignore[reportAttributeAccessIssue]
    if body.password:
        min_len = platform_cfg.get(db, "security")["password_min_length"]
        if len(body.password) < min_len:
            raise HTTPException(400, f"A senha precisa de pelo menos {min_len} caracteres.")
        u.password_hash = hash_password(body.password)  # pyright: ignore[reportAttributeAccessIssue]
    db.commit()
    audit(db, admin.email, "update_user", "user", uid, **body.model_dump(exclude_none=True, exclude={"password"}))
    return public_user(u)  # pyright: ignore[reportUnknownReturnType, reportArgumentType]


@router.get("/audit")
def audit_log(limit: int = 200, user_filter: str | None = None, action: str | None = None, hours: int | None = None,
              admin: User = Depends(require_admin), db: Session = Depends(get_db)):  # noqa: B008
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000))
    if user_filter:
        q = q.where(AuditLog.user.like(f"%{user_filter}%"))
    if action:
        q = q.where(AuditLog.action == action)
    if hours:
        q = q.where(AuditLog.ts >= utcnow() - timedelta(hours=hours))
    return [to_dict(a) for a in db.scalars(q).all()]


@router.get("/grants")
def all_grants(admin: User = Depends(require_admin), db: Session = Depends(get_db)):  # noqa: B008
    return [to_dict(g) for g in db.scalars(select(Grant).order_by(Grant.securable_name)).all()]


class SecretIn(BaseModel):
    scope: str
    key: str
    value: str


@router.get("/secrets")
def list_secrets(user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    return [to_dict(s, exclude={"value"}) for s in db.scalars(select(Secret).order_by(Secret.scope, Secret.key)).all()]


@router.put("/secrets")
def put_secret(body: SecretIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    s = db.scalar(select(Secret).where(Secret.scope == body.scope, Secret.key == body.key))
    if s:
        s.value = encrypt(body.value)
    else:
        s = Secret(scope=body.scope, key=body.key, value=encrypt(body.value), created_by=user.email)
        db.add(s)
    db.commit()
    audit(db, user.email, "put_secret", "secret", f"{body.scope}/{body.key}")
    return to_dict(s, exclude={"value"})


@router.delete("/secrets/{sid}")
def delete_secret(sid: int, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    s = db.get(Secret, sid)
    if not s:
        raise HTTPException(404, "Segredo não encontrado.")
    db.delete(s)
    db.commit()
    audit(db, user.email, "delete_secret", "secret", f"{s.scope}/{s.key}")  # pyright: ignore[reportAttributeAccessIssue]
    return {"ok": True}


@router.get("/system")
def system(admin: User = Depends(require_admin), db: Session = Depends(get_db)):  # noqa: B008
    def du(path):
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.exists() else 0

    return {
        "version": "0.1.0",
        "python": platform.python_version(),
        "duckdb": duckdb.__version__,
        "data_dir": str(settings.data_dir),
        "storage_bytes": {"catalogs": du(settings.catalogs_dir), "volumes": du(settings.volumes_dir)},
        "active_kernels": kernels.active(),
        "scheduler_enabled": settings.scheduler_enabled,
        "users": db.scalar(select(func.count()).select_from(User)),
        "assistant_model": platform_cfg.get(db, "ai").get("model") or "desativado",
    }
