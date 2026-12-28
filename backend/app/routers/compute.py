from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Cluster, ClusterEvent, Notebook, User
from ..security import audit, current_user, require_admin, require_writer
from ..services import compute  # pyright: ignore[reportMissingImports]
from ..services import platform
from ..services.kernel import kernels  # pyright: ignore[reportMissingImports]
from ..utils import to_dict  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api/compute", tags=["compute"])
SIZES = tuple(compute.DBU_PER_HOUR)


def _cluster_dict(db: Session, c: Cluster) -> dict:
    attached = db.scalars(select(Notebook.id).where(Notebook.cluster_id == c.id)).all()
    return to_dict(
        c,
        dbu_per_hour=compute.DBU_PER_HOUR.get(c.size, 1.0),
        uptime_seconds=round(compute.uptime_seconds(db, c.id)),
        attached_notebooks=len(attached),
        active_kernels=sum(k["cluster_id"] == c.id for k in kernels.active()),
    )


def _enforce_policy(db: Session, user: User, size: str, autoterminate: int | None, creating: bool = False) -> dict:
    """Política de compute definida pelo administrador do cliente (tamanhos, auto-desligamento, cotas)."""
    policy = platform.get(db, "compute_policy")
    if user.role == "admin":
        return policy
    if creating and user.role not in policy["creator_roles"]:
        raise HTTPException(403, "A política de compute não permite que seu papel crie clusters.")
    if size not in policy["allowed_sizes"]:
        raise HTTPException(403, f"A política permite apenas os tamanhos {', '.join(policy['allowed_sizes'])}.")
    if autoterminate is not None and (autoterminate == 0 or autoterminate > policy["max_autoterminate_minutes"]):
        raise HTTPException(403, f"O auto-desligamento deve ficar entre 1 e {policy['max_autoterminate_minutes']} minutos.")
    if creating:
        mine = db.scalar(select(func.count()).select_from(Cluster).where(Cluster.created_by == user.email, Cluster.kind != "job"))
        if mine >= policy["max_clusters_per_user"]:
            raise HTTPException(403, f"Limite de {policy['max_clusters_per_user']} computes por pessoa atingido.")
    return policy


class ClusterIn(BaseModel):
    name: str
    kind: str = "all_purpose"
    size: str = "S"
    autoterminate_minutes: int | None = None
    tags: dict = {}
    start: bool = True


@router.get("/clusters")
def list_clusters(include_job: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    q = select(Cluster).order_by(Cluster.kind, Cluster.name)
    if not include_job:
        q = q.where(Cluster.kind != "job")
    return [_cluster_dict(db, c) for c in db.scalars(q).all()]


@router.post("/clusters")
def create_cluster(body: ClusterIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    if body.kind not in ("all_purpose", "sql_warehouse"):
        raise HTTPException(400, "Tipo deve ser all_purpose ou sql_warehouse.")
    policy = _enforce_policy(db, user, body.size, body.autoterminate_minutes, creating=True)
    if body.autoterminate_minutes is None:
        body.autoterminate_minutes = policy["default_autoterminate_minutes"]
    c = Cluster(name=body.name, kind=body.kind, size=body.size, autoterminate_minutes=body.autoterminate_minutes,
                tags=body.tags, created_by=user.email)
    db.add(c)
    db.commit()
    compute.log_event(db, c.id, "CREATED", f"Criado por {user.email}")
    db.commit()
    if body.start:
        compute.start(db, c, user.email)
    audit(db, user.email, "create_cluster", "cluster", c.id, name=c.name)
    return _cluster_dict(db, c)


def _get(db: Session, cid: int) -> Cluster:
    if c := db.get(Cluster, cid):
        return c  # pyright: ignore[reportReturnType]
    else:
        raise HTTPException(404, "Cluster não encontrado.")


class ClusterPatch(BaseModel):
    name: str | None = None
    size: str | None = None
    autoterminate_minutes: int | None = None


@router.patch("/clusters/{cid}")
def update_cluster(cid: int, body: ClusterPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    c = _get(db, cid)
    _enforce_policy(db, user, body.size or c.size,
                    body.autoterminate_minutes if body.autoterminate_minutes is not None else c.autoterminate_minutes)
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(c, k, v)
    compute.log_event(db, c.id, "EDITED", ", ".join(f"{k}={v}" for k, v in changes.items()))
    db.commit()
    audit(db, user.email, "update_cluster", "cluster", cid, **changes)
    return _cluster_dict(db, c)


@router.post("/clusters/{cid}/start")
def start_cluster(cid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    c = _get(db, cid)
    compute.start(db, c, user.email)
    audit(db, user.email, "start_cluster", "cluster", cid)
    return _cluster_dict(db, c)


@router.post("/clusters/{cid}/stop")
def stop_cluster(cid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    c = _get(db, cid)
    compute.stop(db, c, user.email)
    audit(db, user.email, "stop_cluster", "cluster", cid)
    return _cluster_dict(db, c)


@router.delete("/clusters/{cid}")
def delete_cluster(cid: int, user: User = Depends(require_admin), db: Session = Depends(get_db)):  # noqa: B008
    c = _get(db, cid)
    compute.stop(db, c, user.email, "Removido")
    db.delete(c)
    db.commit()
    audit(db, user.email, "delete_cluster", "cluster", cid)
    return {"ok": True}


@router.get("/clusters/{cid}/events")
def events(cid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    rows = db.scalars(select(ClusterEvent).where(ClusterEvent.cluster_id == cid).order_by(ClusterEvent.id.desc()).limit(200)).all()
    return [to_dict(e) for e in rows]


@router.get("/usage")
def usage(days: int = 30, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    return compute.usage(db, days)
