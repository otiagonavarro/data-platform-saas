"""Orquestrador de workflows: DAG de tarefas (notebook, SQL, qualidade) com dependências e retentativas."""

import threading
import time
import traceback
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from sqlalchemy import select

from ..db import SessionLocal
from ..engine import EngineError
from ..models import Cluster, Job, JobRun, JobTask, Notebook, TaskRun, User, utcnow
from . import compute
from .kernel import Kernel
from .quality import run_table_checks
from .sql import run_sql

TERMINAL = {"SUCCESS", "FAILED", "CANCELED", "SKIPPED"}
_cancel_flags: dict[int, threading.Event] = {}


class TaskFailed(Exception):
    pass


def validate_dag(tasks: list[dict]) -> None:
    keys = [t["key"] for t in tasks]
    if len(set(keys)) != len(keys):
        raise EngineError("Cada tarefa precisa de uma chave única.")
    graph = {t["key"]: list(t.get("depends_on") or []) for t in tasks}
    for k, deps in graph.items():
        for d in deps:
            if d not in graph:
                raise EngineError(f"A tarefa '{k}' depende de '{d}', que não existe.")
    visiting, done = set(), set()

    def visit(n):
        if n in done:
            return
        if n in visiting:
            raise EngineError(f"O workflow tem um ciclo envolvendo '{n}'.")
        visiting.add(n)
        for d in graph[n]:
            visit(d)
        visiting.discard(n)
        done.add(n)

    for k in graph:
        visit(k)


def trigger(job_id: int, by: str, trigger_type: str = "manual") -> int:
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        if not job:
            raise EngineError("Job não encontrado.")
        if not job.tasks:
            raise EngineError("O job não tem tarefas.")
        run = JobRun(job_id=job.id, trigger=trigger_type, triggered_by=by, status="PENDING")
        run.task_runs = [TaskRun(task_key=t.key, status="PENDING") for t in job.tasks]
        db.add(run)
        db.commit()
        run_id = run.id
    _cancel_flags[run_id] = threading.Event()
    threading.Thread(target=_execute_run, args=(run_id,), daemon=True, name=f"job-run-{run_id}").start()
    return run_id


def cancel(run_id: int) -> bool:
    flag = _cancel_flags.get(run_id)
    if not flag:
        return False
    flag.set()
    return True


def _log(db, task_run: TaskRun, line: str) -> None:
    task_run.log = (task_run.log or "") + f"[{utcnow().strftime('%H:%M:%S')}] {line}\n"
    db.commit()


def _run_task(run_id: int, task_id: int, cluster_id: int | None, owner_email: str, job_id: int) -> str:
    db = SessionLocal()
    try:
        task = db.get(JobTask, task_id)
        tr = db.scalar(select(TaskRun).where(TaskRun.run_id == run_id, TaskRun.task_key == task.key))
        user = db.scalar(select(User).where(User.email == owner_email))
        source = f"job:{job_id}"
        last_error = None
        for attempt in range(task.max_retries + 1):
            tr.attempt, tr.status, tr.started_at = attempt, "RUNNING", utcnow()
            db.commit()
            _log(db, tr, f"Tentativa {attempt + 1} de {task.max_retries + 1}: {task.type}")
            try:
                if cluster_id:
                    compute.ensure_running(db, cluster_id, owner_email)
                if task.type == "notebook":
                    nb = db.get(Notebook, task.notebook_id) if task.notebook_id else None
                    if not nb:
                        raise TaskFailed("Notebook da tarefa não encontrado.")
                    kernel = Kernel(user.id, cluster_id, nb.id, source=source)
                    for i, cell in enumerate(nb.cells, start=1):
                        if cell.language == "markdown" or not cell.source.strip():
                            continue
                        status, outputs, _ = kernel.run(cell.language, cell.source)
                        for out in outputs:
                            if out["type"] == "stream":
                                _log(db, tr, f"célula {i}: {out['text'].rstrip()}")
                            elif out["type"] == "table":
                                _log(db, tr, f"célula {i}: tabela com {out['row_count']} linhas")
                            elif out["type"] == "error":
                                raise TaskFailed(f"Célula {i} falhou: {out['ename']}: {out['evalue']}")
                        if status != "success":
                            raise TaskFailed(f"Célula {i} falhou.")
                elif task.type == "sql":
                    res = run_sql(db, user, task.sql or "", source=source, cluster_id=cluster_id)
                    _log(db, tr, f"SQL concluído ({res.statement_type}, {res.row_count} linhas de resultado)")
                elif task.type == "ingest":
                    from .ingestion import run as run_ingest

                    res = run_ingest(db, user, task.config or {}, source=source)
                    _log(db, tr, f"{res['rows_loaded']} linhas extraídas de {res['source']} → {res['table']} ({res['row_count']} no total)")
                    if res.get("watermark") is not None:
                        _log(db, tr, f"Incremental a partir de {res['watermark']}")
                elif task.type == "quality":
                    results = run_table_checks(db, user, task.quality_table or "")
                    if not results:
                        _log(db, tr, "Nenhuma regra ativa para a tabela.")
                    failed = []
                    for rule, res in results:
                        mark = "OK " if res.passed else ("ERRO" if rule.severity == "fail" else "AVISO")
                        _log(db, tr, f"{mark} {rule.name}: {res.message}")
                        if not res.passed and rule.severity == "fail":
                            failed.append(rule.name)
                    if failed:
                        raise TaskFailed(f"Expectativas violadas: {', '.join(failed)}")
                else:
                    raise TaskFailed(f"Tipo de tarefa desconhecido: {task.type}")
                tr.status, tr.ended_at, tr.error = "SUCCESS", utcnow(), None
                _log(db, tr, "Concluída com sucesso")
                return "SUCCESS"
            except (TaskFailed, EngineError) as exc:
                last_error = str(exc)
            except Exception as exc:  # erro inesperado também falha a tarefa, com stack no log
                last_error = f"{type(exc).__name__}: {exc}"
                _log(db, tr, traceback.format_exc())
            _log(db, tr, f"Falhou: {last_error}")
            if attempt < task.max_retries:
                time.sleep(min(2 ** attempt, 10))
        tr.status, tr.ended_at, tr.error = "FAILED", utcnow(), last_error
        db.commit()
        return "FAILED"
    finally:
        db.close()


def _execute_run(run_id: int) -> None:
    db = SessionLocal()
    ephemeral: Cluster | None = None
    try:
        run = db.get(JobRun, run_id)
        job = db.get(Job, run.job_id)
        run.status = "RUNNING"
        db.commit()
        cluster_id = job.cluster_id
        if cluster_id is None:
            ephemeral = Cluster(name=f"job-{job.id}-run-{run.id}", kind="job", size="S",
                                autoterminate_minutes=0, created_by=job.owner)
            db.add(ephemeral)
            db.commit()
            compute.start(db, ephemeral, job.owner, f"Cluster de job para o run {run.id}")
            cluster_id = ephemeral.id

        tasks = {t.key: t for t in job.tasks}
        status = {k: "PENDING" for k in tasks}
        flag = _cancel_flags.get(run_id) or threading.Event()
        futures = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            while True:
                for key, t in tasks.items():
                    if status[key] != "PENDING":
                        continue
                    deps = [status[d] for d in t.depends_on or []]
                    if any(d in ("FAILED", "SKIPPED", "CANCELED") for d in deps) or flag.is_set():
                        status[key] = "CANCELED" if flag.is_set() else "SKIPPED"
                        tr = next(x for x in run.task_runs if x.task_key == key)
                        tr.status = status[key]
                        tr.error = "Run cancelado" if flag.is_set() else "Dependência falhou"
                        db.commit()
                    elif all(d == "SUCCESS" for d in deps):
                        status[key] = "RUNNING"
                        futures[pool.submit(_run_task, run_id, t.id, cluster_id, job.owner, job.id)] = key
                if not futures:
                    break
                done, _ = wait(list(futures), return_when=FIRST_COMPLETED)
                for f in done:
                    status[futures.pop(f)] = f.result()

        db.expire_all()
        run = db.get(JobRun, run_id)
        if flag.is_set():
            run.status = "CANCELED"
        else:
            run.status = "SUCCESS" if all(s == "SUCCESS" for s in status.values()) else "FAILED"
    except Exception as exc:
        db.rollback()
        run = db.get(JobRun, run_id)
        run.status = "FAILED"
        for tr in run.task_runs:
            if tr.status not in TERMINAL:
                tr.status, tr.error = "FAILED", f"Erro interno do orquestrador: {exc}"
    finally:
        run.ended_at = utcnow()
        run.duration_ms = int((run.ended_at - run.started_at).total_seconds() * 1000)
        db.commit()
        if ephemeral is not None:
            db.refresh(ephemeral)
            compute.stop(db, ephemeral, "sistema", "Run finalizado")
        _cancel_flags.pop(run_id, None)
        db.close()
