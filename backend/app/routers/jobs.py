from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine import EngineError  # pyright: ignore[reportMissingImports]
from ..models import Job, JobRun, JobTask, Notebook, User
from ..security import audit, current_user, require_writer
from ..services import jobs as orchestrator  # pyright: ignore[reportMissingImports]
from ..services.scheduler import next_fire  # pyright: ignore[reportMissingImports]
from ..utils import to_dict  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api", tags=["workflows"])


class TaskIn(BaseModel):
    key: str
    type: str
    notebook_id: int | None = None
    sql: str | None = None
    quality_table: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    max_retries: int = 0
    config: dict | None = None


class JobIn(BaseModel):
    name: str
    description: str = ""
    cluster_id: int | None = None
    schedule_cron: str | None = None
    schedule_enabled: bool = False
    timeout_seconds: int = 3600
    tags: dict = Field(default_factory=dict)
    tasks: list[TaskIn]


def _run_dict(run: JobRun, with_tasks: bool = True) -> dict:
    data = to_dict(run)
    if with_tasks:
        data["task_runs"] = [to_dict(t) for t in run.task_runs]
    return data


def _job_dict(db: Session, job: Job, detail: bool = False) -> dict:
    last = db.scalar(select(JobRun).where(JobRun.job_id == job.id).order_by(JobRun.id.desc()))
    data = to_dict(job, tasks=[to_dict(t) for t in job.tasks], last_run=_run_dict(last, False) if last else None)
    if detail:
        runs = db.scalars(select(JobRun).where(JobRun.job_id == job.id).order_by(JobRun.id.desc()).limit(50)).all()
        data["runs"] = [_run_dict(r) for r in runs]
        total = db.scalar(select(func.count()).select_from(JobRun).where(JobRun.job_id == job.id))
        ok = db.scalar(select(func.count()).select_from(JobRun).where(JobRun.job_id == job.id, JobRun.status == "SUCCESS"))
        data["stats"] = {"total_runs": total, "success_rate": round(ok / total, 3) if total else None}
    return data


def _apply(db: Session, job: Job, body: JobIn) -> None:
    for t in body.tasks:
        if t.type not in ("notebook", "sql", "quality", "ingest"):
            raise HTTPException(400, f"Tipo de tarefa inválido: {t.type}")
        if t.type == "notebook" and not (t.notebook_id and db.get(Notebook, t.notebook_id)):
            raise HTTPException(400, f"A tarefa '{t.key}' precisa de um notebook válido.")
        if t.type == "sql" and not (t.sql or "").strip():
            raise HTTPException(400, f"A tarefa '{t.key}' precisa de SQL.")
        if t.type == "ingest" and not (t.config and t.config.get("source") and t.config.get("object") and t.config.get("target")):
            raise HTTPException(400, f"A tarefa '{t.key}' precisa de origem, objeto e tabela de destino.")
        if t.type == "quality" and not t.quality_table:
            raise HTTPException(400, f"A tarefa '{t.key}' precisa da tabela a validar.")
    try:
        orchestrator.validate_dag([t.model_dump() for t in body.tasks])
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc
    if body.schedule_cron and not croniter.is_valid(body.schedule_cron):
        raise HTTPException(400, "Expressão cron inválida. Exemplo: '0 6 * * *' (todo dia às 06:00 UTC).")
    job.name, job.description, job.cluster_id = body.name, body.description, body.cluster_id
    job.schedule_cron = body.schedule_cron or None
    job.schedule_enabled = bool(body.schedule_enabled and body.schedule_cron)
    job.next_run_at = next_fire(body.schedule_cron) if job.schedule_enabled else None
    job.timeout_seconds, job.tags = body.timeout_seconds, body.tags
    job.tasks = [JobTask(**t.model_dump()) for t in body.tasks]


@router.get("/jobs")
def list_jobs(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    return [_job_dict(db, j) for j in db.scalars(select(Job).order_by(Job.name)).all()]


@router.post("/jobs")
def create_job(body: JobIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    job = Job(owner=user.email, name=body.name)
    _apply(db, job, body)
    db.add(job)
    db.commit()
    audit(db, user.email, "create_job", "job", job.id, name=job.name)
    return _job_dict(db, job, detail=True)


def _get(db: Session, job_id: int) -> Job:
    if job := db.get(Job, job_id):
        return job  # pyright: ignore[reportReturnType]
    else:
        raise HTTPException(404, "Job não encontrado.")


@router.get("/jobs/{job_id}")
def get_job(job_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    return _job_dict(db, _get(db, job_id), detail=True)


@router.put("/jobs/{job_id}")
def update_job(job_id: int, body: JobIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    job = _get(db, job_id)
    _apply(db, job, body)
    db.commit()
    audit(db, user.email, "update_job", "job", job.id)
    return _job_dict(db, job, detail=True)


@router.delete("/jobs/{job_id}")
def delete_job(job_id: int, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    db.delete(_get(db, job_id))
    db.commit()
    audit(db, user.email, "delete_job", "job", job_id)
    return {"ok": True}


@router.post("/jobs/{job_id}/run")
def run_now(job_id: int, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    _get(db, job_id)
    try:
        run_id = orchestrator.trigger(job_id, user.email, "manual")
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc
    audit(db, user.email, "run_job", "job", job_id, run_id=run_id)
    return {"run_id": run_id}


@router.get("/runs")
def list_runs(limit: int = 50, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    rows = db.scalars(select(JobRun).order_by(JobRun.id.desc()).limit(min(limit, 200))).all()
    names = {j.id: j.name for j in db.scalars(select(Job)).all()}
    return [{**_run_dict(r), "job_name": names.get(r.job_id)} for r in rows]


@router.get("/runs/{run_id}")
def get_run(run_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    run = db.get(JobRun, run_id)
    if not run:
        raise HTTPException(404, "Run não encontrado.")
    if job := db.get(Job, run.job_id):  # pyright: ignore[reportAttributeAccessIssue]
        return {**_run_dict(run), "job": to_dict(job, tasks=[to_dict(t) for t in job.tasks])}  # pyright: ignore[reportUnknownReturnType, reportAttributeAccessIssue, reportArgumentType]
    raise HTTPException(404, "Job não encontrado.")


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    ok = orchestrator.cancel(run_id)
    audit(db, user.email, "cancel_run", "run", run_id)
    return {"canceled": ok}
