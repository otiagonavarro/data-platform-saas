"""Ciclo de vida dos clusters/warehouses e contabilidade de consumo (DBU)."""

import threading
import time
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import session_scope
from ..engine import EngineError
from ..models import Cluster, ClusterEvent, ClusterUptime, utcnow

DBU_PER_HOUR = {"XS": 0.5, "S": 1.0, "M": 2.0, "L": 4.0, "XL": 8.0}
STARTUP_SECONDS = 1.5


def log_event(db: Session, cluster_id: int, type_: str, message: str = "") -> None:
    db.add(ClusterEvent(cluster_id=cluster_id, type=type_, message=message))


def _finish_start(cluster_id: int) -> None:
    time.sleep(STARTUP_SECONDS)
    with session_scope() as db:
        c = db.get(Cluster, cluster_id)
        if c and c.state == "STARTING":
            c.state = "RUNNING"
            c.last_activity_at = utcnow()
            log_event(db, c.id, "RUNNING", "Cluster pronto para receber comandos")


def start(db: Session, cluster: Cluster, by: str, reason: str = "Iniciado manualmente") -> None:
    if cluster.state in ("RUNNING", "STARTING"):
        return
    now = utcnow()
    cluster.state = "STARTING"
    cluster.started_at = now
    cluster.last_activity_at = now
    db.add(ClusterUptime(cluster_id=cluster.id, started_at=now))
    log_event(db, cluster.id, "STARTING", f"{reason} por {by}")
    db.commit()
    threading.Thread(target=_finish_start, args=(cluster.id,), daemon=True).start()


def stop(db: Session, cluster: Cluster, by: str, reason: str = "Encerrado manualmente") -> None:
    from .kernel import kernels

    if cluster.state == "TERMINATED":
        return
    now = utcnow()
    cluster.state = "TERMINATED"
    seg = db.scalar(
        select(ClusterUptime)
        .where(ClusterUptime.cluster_id == cluster.id, ClusterUptime.ended_at.is_(None))
        .order_by(ClusterUptime.id.desc())
    )
    if seg:
        seg.ended_at = now
    log_event(db, cluster.id, "TERMINATED", f"{reason} ({by})")
    db.commit()
    kernels.shutdown_cluster(cluster.id)


def ensure_running(db: Session, cluster_id: int | None, by: str, wait: float = 10.0) -> Cluster | None:
    """Garante que o compute está ativo antes de executar — liga sob demanda, como um warehouse serverless."""
    if cluster_id is None:
        return None
    cluster = db.get(Cluster, cluster_id)
    if cluster is None:
        raise EngineError(f"Cluster {cluster_id} não encontrado.")
    if cluster.state == "TERMINATED":
        start(db, cluster, by, "Iniciado automaticamente para executar um comando")
    deadline = time.monotonic() + wait
    while cluster.state != "RUNNING" and time.monotonic() < deadline:
        time.sleep(0.2)
        db.refresh(cluster)
    if cluster.state != "RUNNING":
        raise EngineError(f"O cluster '{cluster.name}' ainda está iniciando. Tente de novo em instantes.")
    cluster.last_activity_at = utcnow()
    db.commit()
    return cluster


def autoterminate_idle(db: Session) -> list[int]:
    now = utcnow()
    stopped = []
    for c in db.scalars(select(Cluster).where(Cluster.state == "RUNNING")).all():
        if c.autoterminate_minutes and c.last_activity_at and \
                now - c.last_activity_at > timedelta(minutes=c.autoterminate_minutes):
            stop(db, c, "sistema", f"Inatividade por {c.autoterminate_minutes} min")
            stopped.append(c.id)
    return stopped


def uptime_seconds(db: Session, cluster_id: int) -> float:
    now = utcnow()
    total = 0.0
    for seg in db.scalars(select(ClusterUptime).where(ClusterUptime.cluster_id == cluster_id)).all():
        total += ((seg.ended_at or now) - seg.started_at).total_seconds()
    return total


def usage(db: Session, days: int = 30) -> dict:
    now = utcnow()
    since = now - timedelta(days=days)
    clusters = {c.id: c for c in db.scalars(select(Cluster)).all()}
    by_day: dict[str, float] = defaultdict(float)
    by_cluster: dict[int, float] = defaultdict(float)
    segs = db.scalars(select(ClusterUptime).where((ClusterUptime.ended_at.is_(None)) | (ClusterUptime.ended_at >= since)))
    for seg in segs.all():
        c = clusters.get(seg.cluster_id)
        if not c:
            continue
        start_ts = max(seg.started_at, since)
        end_ts = seg.ended_at or now
        cursor = start_ts
        while cursor < end_ts:
            day_end = (cursor + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            chunk_end = min(day_end, end_ts)
            dbu = (chunk_end - cursor).total_seconds() / 3600 * DBU_PER_HOUR.get(c.size, 1.0)
            by_day[cursor.date().isoformat()] += dbu
            by_cluster[c.id] += dbu
            cursor = chunk_end
    return {
        "days": [{"day": d, "dbu": round(v, 3)} for d, v in sorted(by_day.items())],
        "clusters": sorted(
            [{"cluster_id": cid, "name": clusters[cid].name, "kind": clusters[cid].kind,
              "size": clusters[cid].size, "dbu": round(v, 3)} for cid, v in by_cluster.items()],
            key=lambda r: -r["dbu"],
        ),
        "total_dbu": round(sum(by_cluster.values()), 3),
    }
