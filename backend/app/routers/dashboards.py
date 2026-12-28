from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine import EngineError  # pyright: ignore[reportMissingImports]
from ..models import Dashboard, User, Widget
from ..security import audit, current_user
from ..services.sql import run_sql  # pyright: ignore[reportMissingImports]
from ..utils import to_dict  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api/dashboards", tags=["dashboards"])
VIZ = ("table", "bar", "line", "area", "pie", "counter")


class DashboardIn(BaseModel):
    name: str
    description: str = ""


class WidgetIn(BaseModel):
    title: str
    sql: str
    viz: str = "table"
    config: dict = Field(default_factory=dict)
    width: int = 1
    position: int | None = None


def _dash(d: Dashboard) -> dict:
    return to_dict(d, widgets=[to_dict(w) for w in d.widgets])


def _get(db: Session, did: int) -> Dashboard:
    if d := db.get(Dashboard, did):
        return d  # pyright: ignore[reportReturnType]
    if not d:
        raise HTTPException(404, "Dashboard não encontrado.")
    return d  # pyright: ignore[reportReturnType]


def _can_edit(user: User, d: Dashboard) -> None:
    if d.owner != user.email and user.role != "admin":
        raise HTTPException(403, "Somente o dono edita este dashboard.")


@router.get("")
def list_dashboards(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    return [to_dict(d, widget_count=len(d.widgets)) for d in db.scalars(select(Dashboard).order_by(Dashboard.name)).all()]


@router.post("")
def create_dashboard(body: DashboardIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    d = Dashboard(name=body.name, description=body.description, owner=user.email)
    db.add(d)
    db.commit()
    audit(db, user.email, "create_dashboard", "dashboard", d.id)
    return _dash(d)


@router.get("/{did}")
def get_dashboard(did: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    return _dash(_get(db, did))


@router.put("/{did}")
def update_dashboard(did: int, body: DashboardIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    d = _get(db, did)
    _can_edit(user, d)
    d.name, d.description = body.name, body.description
    db.commit()
    return _dash(d)


@router.delete("/{did}")
def delete_dashboard(did: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    d = _get(db, did)
    _can_edit(user, d)
    db.delete(d)
    db.commit()
    audit(db, user.email, "delete_dashboard", "dashboard", did)
    return {"ok": True}


@router.post("/{did}/widgets")
def add_widget(did: int, body: WidgetIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    d = _get(db, did)
    _can_edit(user, d)
    if body.viz not in VIZ:
        raise HTTPException(400, f"Visualização deve ser uma de: {', '.join(VIZ)}.")
    w = Widget(dashboard_id=d.id, title=body.title, sql=body.sql, viz=body.viz, config=body.config,
               width=max(1, min(body.width, 3)), position=body.position if body.position is not None else len(d.widgets))
    db.add(w)
    db.commit()
    return to_dict(w)


@router.put("/{did}/widgets/{wid}")
def update_widget(did: int, wid: int, body: WidgetIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    d = _get(db, did)
    _can_edit(user, d)
    w = db.get(Widget, wid)
    if not w or w.dashboard_id != d.id:  # pyright: ignore[reportAttributeAccessIssue]
        raise HTTPException(404, "Widget não encontrado.")
    w.title = body.title  # pyright: ignore[reportAttributeAccessIssue]
    w.sql = body.sql  # pyright: ignore[reportAttributeAccessIssue]
    w.viz = body.viz  # pyright: ignore[reportAttributeAccessIssue]
    w.config = body.config  # pyright: ignore[reportAttributeAccessIssue]
    w.width = max(1, min(body.width, 3))  # pyright: ignore[reportAttributeAccessIssue]
    if body.position is not None:
        w.position = body.position  # pyright: ignore[reportAttributeAccessIssue]
    db.commit()
    return to_dict(w)


@router.delete("/{did}/widgets/{wid}")
def delete_widget(did: int, wid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    d = _get(db, did)
    _can_edit(user, d)
    w = db.get(Widget, wid)
    if not w or w.dashboard_id != d.id:  # pyright: ignore[reportAttributeAccessIssue]
        raise HTTPException(404, "Widget não encontrado.")
    db.delete(w)
    db.commit()
    return {"ok": True}


@router.get("/{did}/widgets/{wid}/data")
def widget_data(did: int, wid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    w = db.get(Widget, wid)
    if not w or w.dashboard_id != did:  # pyright: ignore[reportAttributeAccessIssue]
        raise HTTPException(404, "Widget não encontrado.")
    try:
        return run_sql(db, user, w.sql, source=f"dashboard:{did}", limit=5000).to_dict()  # pyright: ignore[reportAttributeAccessIssue]
    except EngineError as exc:
        return {"error": str(exc)}
