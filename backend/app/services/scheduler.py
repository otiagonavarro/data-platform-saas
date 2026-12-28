"""Agendador: dispara jobs por cron e encerra clusters ociosos."""

import logging
import threading
import time

from croniter import croniter
from sqlalchemy import select

from ..db import SessionLocal
from ..models import Job, JobRun, utcnow
from . import compute, jobs

log = logging.getLogger("lakeforge.scheduler")
TICK_SECONDS = 10


def next_fire(cron: str, base=None):
    return croniter(cron, base or utcnow()).get_next(type(utcnow()))


def tick() -> None:
    with SessionLocal() as db:
        now = utcnow()
        for job in db.scalars(select(Job).where(Job.schedule_enabled, Job.schedule_cron.is_not(None))).all():
            if job.next_run_at is None:
                job.next_run_at = next_fire(job.schedule_cron, now)
                continue
            if job.next_run_at <= now:
                running = db.scalar(select(JobRun).where(JobRun.job_id == job.id, JobRun.status.in_(["PENDING", "RUNNING"])))
                if running:
                    log.info("Job %s ainda em execução; disparo agendado ignorado", job.id)
                else:
                    jobs.trigger(job.id, job.owner, "schedule")
                job.next_run_at = next_fire(job.schedule_cron, now)
        db.commit()
        compute.autoterminate_idle(db)
        _maybe_backup(db, now)


def _maybe_backup(db, now) -> None:
    from datetime import datetime

    from . import backup, platform

    cfg = platform.get(db, "backup")
    if not cfg["enabled"]:
        return
    due = cfg.get("next_run_at")
    if due and datetime.fromisoformat(due) > now:
        return
    if due:
        run = backup.run_backup(db, "sistema", "schedule")
        log.info("Backup agendado: %s %s", run.status, run.message)
    platform.put(db, "backup", {"next_run_at": next_fire(cfg["cron"], now).isoformat()}, "sistema", internal=True)


class Scheduler:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, daemon=True, name="scheduler")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                tick()
            except Exception:
                log.exception("Falha no ciclo do agendador")
            self._stop.wait(TICK_SECONDS)


scheduler = Scheduler()
