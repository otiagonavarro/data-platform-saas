"""Controle de acesso estilo Unity Catalog: posse + GRANTs herdados de catálogo -> schema -> tabela."""

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from ..models import Grant, SecurableMeta, TableHistory, User

PRIVILEGES = ("SELECT", "MODIFY", "ALL PRIVILEGES")
LAYERS = ("bronze", "silver", "gold")


def principals_for(user: User) -> list[str]:
    return [user.email, f"role:{user.role}"]


def ancestry(full_name: str) -> list[str]:
    parts = full_name.split(".")
    return [".".join(parts[: i + 1]) for i in range(len(parts))]


def has_privilege(db: Session, user: User, privilege: str, full_name: str) -> bool:
    if user.role == "admin":
        return True
    names = ancestry(full_name.lower())
    owned = db.scalar(
        select(func.count()).select_from(SecurableMeta).where(
            SecurableMeta.full_name.in_(names), SecurableMeta.owner == user.email
        )
    )
    if owned:
        return True
    granted = db.scalar(
        select(func.count()).select_from(Grant).where(
            Grant.principal.in_(principals_for(user)),
            Grant.securable_name.in_(names),
            Grant.privilege.in_([privilege, "ALL PRIVILEGES"]),
        )
    )
    return bool(granted)


def can_manage(db: Session, user: User, full_name: str) -> bool:
    """Gerenciar grants/metadados: admin, dono, ou ALL PRIVILEGES na hierarquia."""
    if user.role == "admin":
        return True
    names = ancestry(full_name.lower())
    if db.scalar(select(func.count()).select_from(SecurableMeta).where(
        SecurableMeta.full_name.in_(names), SecurableMeta.owner == user.email
    )):
        return True
    return bool(db.scalar(select(func.count()).select_from(Grant).where(
        Grant.principal.in_(principals_for(user)),
        Grant.securable_name.in_(names),
        Grant.privilege == "ALL PRIVILEGES",
    )))


def infer_layer(full_name: str) -> str | None:
    for part in reversed(full_name.lower().split(".")[:2]):
        for layer in LAYERS:
            if layer in part:
                return layer
    return None


def ensure_meta(db: Session, type_: str, full_name: str, owner: str, comment: str = "") -> SecurableMeta:
    full_name = full_name.lower()
    meta = db.scalar(select(SecurableMeta).where(SecurableMeta.type == type_, SecurableMeta.full_name == full_name))
    if meta:
        return meta
    layer = infer_layer(full_name) if type_ in ("schema", "table") else None
    if type_ == "table" and layer is None:
        parent = db.scalar(select(SecurableMeta).where(
            SecurableMeta.type == "schema", SecurableMeta.full_name == full_name.rsplit(".", 1)[0]
        ))
        layer = parent.layer if parent else None
    meta = SecurableMeta(type=type_, full_name=full_name, owner=owner, comment=comment, layer=layer, tags={})
    db.add(meta)
    db.flush()
    return meta


def drop_meta(db: Session, full_name: str, cascade: bool = False) -> None:
    full_name = full_name.lower()
    conds = [SecurableMeta.full_name == full_name]
    grant_conds = [Grant.securable_name == full_name]
    if cascade:
        conds.append(SecurableMeta.full_name.like(full_name + ".%"))
        grant_conds.append(Grant.securable_name.like(full_name + ".%"))
    db.execute(delete(SecurableMeta).where(or_(*conds)))
    db.execute(delete(Grant).where(or_(*grant_conds)))


def next_version(db: Session, full_name: str) -> int:
    current = db.scalar(select(func.max(TableHistory.version)).where(TableHistory.full_name == full_name))
    return 0 if current is None else current + 1
