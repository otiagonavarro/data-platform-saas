from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine import DEFAULT_CATALOG, lakehouse  # pyright: ignore[reportMissingImports]
from ..models import QueryHistory, SavedQuery, User
from ..security import audit, current_user
from ..services import compute  # pyright: ignore[reportMissingImports]
from ..services.sql import run_sql  # pyright: ignore[reportMissingImports]
from ..utils import to_dict  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api", tags=["sql"])


class ExecuteIn(BaseModel):
    sql: str
    cluster_id: int | None = None
    query_id: str | None = None
    catalog: str = DEFAULT_CATALOG
    limit: int | None = None


@router.post("/sql/execute")
def execute(body: ExecuteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    import time

    started = time.perf_counter()
    compute.ensure_running(db, body.cluster_id, user.email)
    res = run_sql(db, user, body.sql, source="sql_editor", cluster_id=body.cluster_id,
                  query_id=body.query_id, default_catalog=body.catalog, limit=body.limit)
    return {**res.to_dict(), "duration_ms": int((time.perf_counter() - started) * 1000)}


@router.post("/sql/cancel/{query_id}")
def cancel(query_id: str, user: User = Depends(current_user)):  # noqa: B008
    return {"canceled": lakehouse().cancel(query_id)}


@router.get("/sql/history")
def history(limit: int = 100, mine: bool = False, status: str | None = None, source: str | None = None,
            user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    q = select(QueryHistory).order_by(QueryHistory.id.desc()).limit(min(limit, 500))
    if mine or user.role != "admin":
        q = q.where(QueryHistory.user == user.email)
    if status:
        q = q.where(QueryHistory.status == status)
    if source:
        q = q.where(QueryHistory.source.like(f"{source}%"))
    return [to_dict(h) for h in db.scalars(q).all()]


class QueryIn(BaseModel):
    name: str
    sql: str
    description: str = ""


@router.get("/queries")
def list_queries(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    return [to_dict(q) for q in db.scalars(select(SavedQuery).order_by(SavedQuery.updated_at.desc())).all()]


@router.post("/queries")
def create_query(body: QueryIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    q = SavedQuery(name=body.name, sql=body.sql, description=body.description, owner=user.email)
    db.add(q)
    db.commit()
    audit(db, user.email, "create_query", "query", q.id)
    return to_dict(q)


def _own(db: Session, user: User, qid: int) -> SavedQuery:
    q = db.get(SavedQuery, qid)
    if not q:
        raise HTTPException(404, "Consulta não encontrada.")
    if q.owner != user.email and user.role != "admin":  # pyright: ignore[reportAttributeAccessIssue]
        raise HTTPException(403, "Somente o dono altera esta consulta.")
    return q  # pyright: ignore[reportReturnType]


@router.put("/queries/{qid}")
def update_query(qid: int, body: QueryIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    q = _own(db, user, qid)
    q.name, q.sql, q.description = body.name, body.sql, body.description
    db.commit()
    return to_dict(q)


@router.delete("/queries/{qid}")
def delete_query(qid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    db.delete(_own(db, user, qid))
    db.commit()
    audit(db, user.email, "delete_query", "query", qid)
    return {"ok": True}
