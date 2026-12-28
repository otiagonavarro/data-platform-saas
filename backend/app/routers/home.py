from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine import lakehouse  # pyright: ignore[reportMissingImports]
from ..models import (
    Cluster,
    Dashboard,
    Job,
    JobRun,
    Notebook,
    QueryHistory,
    SavedQuery,
    SecurableMeta,
    User,
    utcnow,
)
from ..security import current_user
from ..services import compute, quality  # pyright: ignore[reportMissingImports]
from ..services import governance as gov  # pyright: ignore[reportMissingImports]
from ..utils import iso, to_dict  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api", tags=["home"])


@router.get("/home")
def summary(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    lh = lakehouse()
    layers = {"bronze": 0, "silver": 0, "gold": 0, "none": 0}
    meta = {m.full_name: m for m in db.scalars(select(SecurableMeta).where(SecurableMeta.type == "table")).all()}
    table_count = 0
    for cat in lh.catalogs():
        for sch in lh.schemas(cat):
            for t in lh.tables(cat, sch):
                full = f"{cat}.{sch}.{t['name']}"
                table_count += 1
                layer = meta[full].layer if full in meta else gov.infer_layer(full)
                layers[layer or "none"] += 1
    since = utcnow() - timedelta(hours=24)
    runs = db.scalars(select(JobRun).where(JobRun.started_at >= since)).all()
    names = {j.id: j.name for j in db.scalars(select(Job)).all()}
    recent_runs = db.scalars(select(JobRun).order_by(JobRun.id.desc()).limit(8)).all()
    queries = db.scalars(select(QueryHistory).where(QueryHistory.user == user.email)
                         .order_by(QueryHistory.id.desc()).limit(6)).all()
    nbs = db.scalars(select(Notebook).order_by(Notebook.updated_at.desc()).limit(6)).all()
    q24 = db.scalar(select(func.count()).select_from(QueryHistory).where(QueryHistory.started_at >= since))
    usage = compute.usage(db, days=7)
    return {
        "catalogs": len(lh.catalogs()),
        "tables": table_count,
        "layers": layers,
        "notebooks": db.scalar(select(func.count()).select_from(Notebook)),
        "jobs": len(names),
        "dashboards": db.scalar(select(func.count()).select_from(Dashboard)),
        "clusters_running": db.scalar(
            select(func.count())
            .select_from(Cluster)
            .where(Cluster.state == "RUNNING", Cluster.kind != "job")
        ),
        "runs_24h": {
            s: sum(r.status == s for r in runs)
            for s in ("SUCCESS", "FAILED", "RUNNING", "CANCELED")
        },
        "queries_24h": q24,
        "quality_failures": quality.recent_failures(db, hours=24 * 7),
        "dbu_7d": usage["total_dbu"],
        "dbu_by_day": usage["days"],
        "recent_runs": [
            {**to_dict(r), "job_name": names.get(r.job_id)}
            for r in recent_runs
        ],
        "recent_queries": [to_dict(q) for q in queries],
        "recent_notebooks": [
            {
                "id": n.id,
                "name": n.name,
                "folder": n.folder,
                "updated_at": iso(n.updated_at),
            }
            for n in nbs
        ],
    }


@router.get("/search")
def search(q: str, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    term = q.strip().lower()
    if not term:
        return []
    like = f"%{term}%"
    results = []
    lh = lakehouse()
    for cat in lh.catalogs():
        for sch in lh.schemas(cat):
            for t in lh.tables(cat, sch):
                full = f"{cat}.{sch}.{t['name']}"
                if term in full and gov.has_privilege(db, user, "SELECT", full):
                    results.append({"type": "table", "id": full, "title": full, "subtitle": t["type"].lower()})
    results.extend(
        {"type": "notebook", "id": n.id, "title": n.name, "subtitle": n.folder}
        for n in db.scalars(
            select(Notebook)
            .where(func.lower(Notebook.name).like(like))
            .limit(10)
        ).all()
    )
    results.extend(
        {"type": "job", "id": j.id, "title": j.name, "subtitle": "workflow"}
        for j in db.scalars(
            select(Job).where(func.lower(Job.name).like(like)).limit(10)
        ).all()
    )
    results.extend(
        {
            "type": "dashboard",
            "id": d.id,
            "title": d.name,
            "subtitle": "dashboard",
        }
        for d in db.scalars(
            select(Dashboard)
            .where(func.lower(Dashboard.name).like(like))
            .limit(10)
        ).all()
    )
    results.extend(
        {
            "type": "query",
            "id": s.id,
            "title": s.name,
            "subtitle": "consulta salva",
        }
        for s in db.scalars(
            select(SavedQuery)
            .where(func.lower(SavedQuery.name).like(like))
            .limit(10)
        ).all()
    )
    return results[:40]
