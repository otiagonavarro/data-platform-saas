"""Rastreamento de experimentos e registro de modelos (subconjunto da API do MLflow)."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Experiment, MLRun, ModelVersion, RegisteredModel, User, utcnow
from ..security import audit, current_user, require_writer
from ..utils import to_dict  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api/ml", tags=["ml"])
STAGES = ("None", "Staging", "Production", "Archived")


class ExperimentIn(BaseModel):
    name: str
    description: str = ""


@router.get("/experiments")
def list_experiments(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    out = []
    for e in db.scalars(select(Experiment).order_by(Experiment.created_at.desc())).all():
        count = db.scalar(select(func.count()).select_from(MLRun).where(MLRun.experiment_id == e.id))
        last = db.scalar(select(func.max(MLRun.started_at)).where(MLRun.experiment_id == e.id))
        out.append(
            to_dict(
                e,
                run_count=count,
                last_run_at=f"{last.isoformat()}Z" if last else None,
            )
        )
    return out


@router.post("/experiments")
def create_experiment(body: ExperimentIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    if db.scalar(select(Experiment).where(Experiment.name == body.name)):
        raise HTTPException(409, "Já existe um experimento com esse nome.")
    e = Experiment(name=body.name, description=body.description, owner=user.email)
    db.add(e)
    db.commit()
    return to_dict(e)


@router.get("/experiments/{eid}")
def get_experiment(eid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    e = db.get(Experiment, eid)
    if not e:
        raise HTTPException(404, "Experimento não encontrado.")
    runs = db.scalars(select(MLRun).where(MLRun.experiment_id == eid).order_by(MLRun.started_at.desc())).all()
    return to_dict(e, runs=[to_dict(r) for r in runs])


class RunIn(BaseModel):
    experiment_id: int
    name: str
    params: dict = Field(default_factory=dict)
    metrics: dict[str, float] = Field(default_factory=dict)
    tags: dict = Field(default_factory=dict)
    status: str = "RUNNING"


@router.post("/runs")
def create_run(body: RunIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    if not db.get(Experiment, body.experiment_id):
        raise HTTPException(404, "Experimento não encontrado.")
    r = MLRun(**body.model_dump(), user=user.email)
    if body.status != "RUNNING":
        r.ended_at = utcnow()
    db.add(r)
    db.commit()
    return to_dict(r)


class RunPatch(BaseModel):
    params: dict | None = None
    metrics: dict[str, float] | None = None
    status: str | None = None


@router.patch("/runs/{rid}")
def update_run(rid: int, body: RunPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    r = db.get(MLRun, rid)
    if not r:
        raise HTTPException(404, "Run não encontrado.")
    if body.params:
        r.params = {**r.params, **body.params}  # pyright: ignore[reportAttributeAccessIssue]
    if body.metrics:
        r.metrics = {**r.metrics, **body.metrics}  # pyright: ignore[reportAttributeAccessIssue]
    if body.status:
        r.status = body.status  # pyright: ignore[reportAttributeAccessIssue]
        if body.status != "RUNNING":
            r.ended_at = utcnow()  # pyright: ignore[reportAttributeAccessIssue]
    db.commit()
    return to_dict(r)


class ModelIn(BaseModel):
    name: str
    description: str = ""


@router.get("/models")
def list_models(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    out = []
    out.extend(
        to_dict(m, versions=[to_dict(v) for v in m.versions])
        for m in db.scalars(
            select(RegisteredModel).order_by(RegisteredModel.name)
        ).all()
    )
    return out


@router.post("/models")
def create_model(body: ModelIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    if db.scalar(select(RegisteredModel).where(RegisteredModel.name == body.name)):
        raise HTTPException(409, "Já existe um modelo com esse nome.")
    m = RegisteredModel(name=body.name, description=body.description, owner=user.email)
    db.add(m)
    db.commit()
    audit(db, user.email, "register_model", "model", m.id, name=m.name)
    return to_dict(m, versions=[])


class VersionIn(BaseModel):
    run_id: int | None = None


@router.post("/models/{mid}/versions")
def create_version(mid: int, body: VersionIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    m = db.get(RegisteredModel, mid)
    if not m:
        raise HTTPException(404, "Modelo não encontrado.")
    v = ModelVersion(model_id=m.id, version=len(m.versions) + 1, run_id=body.run_id, created_by=user.email)  # pyright: ignore[reportAttributeAccessIssue]
    db.add(v)
    db.commit()
    audit(db, user.email, "create_model_version", "model", m.id, version=v.version)  # pyright: ignore[reportAttributeAccessIssue]
    return to_dict(v)


class StageIn(BaseModel):
    stage: str
    archive_existing: bool = True


@router.post("/models/{mid}/versions/{version}/stage")
def transition(mid: int, version: int, body: StageIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    if body.stage not in STAGES:
        raise HTTPException(400, f"Estágio deve ser um de: {', '.join(STAGES)}.")
    m = db.get(RegisteredModel, mid)
    if not m:
        raise HTTPException(404, "Modelo não encontrado.")
    target = next((v for v in m.versions if v.version == version), None)  # pyright: ignore[reportAttributeAccessIssue]
    if not target:
        raise HTTPException(404, "Versão não encontrada.")
    if body.archive_existing and body.stage in ("Staging", "Production"):
        for v in m.versions:  # pyright: ignore[reportAttributeAccessIssue]
            if v.stage == body.stage and v.id != target.id:
                v.stage = "Archived"
    target.stage = body.stage
    db.commit()
    audit(db, user.email, "transition_model", "model", m.id, version=version, stage=body.stage)  # pyright: ignore[reportAttributeAccessIssue]
    return to_dict(m, versions=[to_dict(v) for v in m.versions])  # pyright: ignore[reportAttributeAccessIssue]
