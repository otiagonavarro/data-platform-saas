"""Metastore: todo o estado de controle da plataforma (o dado em si vive no DuckDB)."""

from datetime import UTC, datetime  # pyright: ignore[reportAttributeAccessIssue]
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship  # pyright: ignore[reportAttributeAccessIssue]

from .db import Base


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)  # pyright: ignore[reportInvalidTypeArguments]
    name: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    password_hash: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    role: Mapped[str] = mapped_column(String(32), default="engineer")  # admin | engineer | analyst  # pyright: ignore[reportInvalidTypeArguments]
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # pyright: ignore[reportInvalidTypeArguments]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments]
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments]


class ApiToken(Base):
    __tablename__ = "api_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))  # pyright: ignore[reportInvalidTypeArguments]
    name: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)  # pyright: ignore[reportInvalidTypeArguments]
    prefix: Mapped[str] = mapped_column(String(32))  # pyright: ignore[reportInvalidTypeArguments]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments]
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments]
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments]


# ---------------------------------------------------------------- governança

class SecurableMeta(Base):
    """Metadados de catálogo / schema / tabela / volume (estilo Unity Catalog)."""

    __tablename__ = "securables"
    __table_args__ = (UniqueConstraint("type", "full_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    type: Mapped[str] = mapped_column(String(16))  # catalog | schema | table | volume  # pyright: ignore[reportInvalidTypeArguments]
    full_name: Mapped[str] = mapped_column(String(512), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    owner: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    comment: Mapped[str] = mapped_column(Text, default="")  # pyright: ignore[reportInvalidTypeArguments]
    layer: Mapped[str | None] = mapped_column(String(16), nullable=True)  # bronze | silver | gold  # pyright: ignore[reportInvalidTypeArguments]
    tags: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # pyright: ignore[reportInvalidTypeArguments]
    column_comments: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)  # pyright: ignore[reportInvalidTypeArguments]
    location: Mapped[str | None] = mapped_column(String(1024), nullable=True)  # diretório físico (catálogos)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)  # pyright: ignore[reportInvalidTypeArguments]


class Grant(Base):
    __tablename__ = "grants"
    __table_args__ = (UniqueConstraint("principal", "securable_type", "securable_name", "privilege"),)
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    principal: Mapped[str] = mapped_column(String(255))  # e-mail ou "role:<nome>"  # pyright: ignore[reportInvalidTypeArguments]
    securable_type: Mapped[str] = mapped_column(String(16))  # pyright: ignore[reportInvalidTypeArguments]
    securable_name: Mapped[str] = mapped_column(String(512))  # pyright: ignore[reportInvalidTypeArguments]
    privilege: Mapped[str] = mapped_column(String(32))  # SELECT | MODIFY | ALL PRIVILEGES  # pyright: ignore[reportInvalidTypeArguments]
    granted_by: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


class TableHistory(Base):
    __tablename__ = "table_history"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    full_name: Mapped[str] = mapped_column(String(512), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    version: Mapped[int] = mapped_column(Integer)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    operation: Mapped[str] = mapped_column(String(32))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    statement: Mapped[str] = mapped_column(Text)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    user: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    source: Mapped[str] = mapped_column(String(64), default="sql")  # pyright: ignore[reportInvalidTypeArguments]
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


class LineageEdge(Base):
    __tablename__ = "lineage"
    __table_args__ = (UniqueConstraint("source", "target"),)
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    source: Mapped[str] = mapped_column(String(512), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    target: Mapped[str] = mapped_column(String(512), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    via: Mapped[str] = mapped_column(String(128), default="sql")  # pyright: ignore[reportInvalidTypeArguments]
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    user: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    action: Mapped[str] = mapped_column(String(64))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    resource_type: Mapped[str] = mapped_column(String(32))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    resource_id: Mapped[str] = mapped_column(String(512), default="")  # pyright: ignore[reportInvalidTypeArguments]
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # pyright: ignore[reportInvalidTypeArguments]


class Secret(Base):
    __tablename__ = "secrets"
    __table_args__ = (UniqueConstraint("scope", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    scope: Mapped[str] = mapped_column(String(128))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    key: Mapped[str] = mapped_column(String(128))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    value: Mapped[str] = mapped_column(Text)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    created_by: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


# ---------------------------------------------------------------- compute

class Cluster(Base):
    __tablename__ = "clusters"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    name: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    kind: Mapped[str] = mapped_column(String(32), default="all_purpose")  # all_purpose | sql_warehouse | job  # pyright: ignore[reportInvalidTypeArguments]
    size: Mapped[str] = mapped_column(String(8), default="S")  # XS S M L XL  # pyright: ignore[reportInvalidTypeArguments]
    state: Mapped[str] = mapped_column(String(16), default="TERMINATED")  # pyright: ignore[reportInvalidTypeArguments]
    autoterminate_minutes: Mapped[int] = mapped_column(Integer, default=60)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    created_by: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    runtime_version: Mapped[str] = mapped_column(String(32), default="lf-runtime 1.0 (DuckDB)")  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    tags: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # pyright: ignore[reportInvalidTypeArguments]
    cluster_events: Mapped[list["ClusterEvent"]] = relationship(  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType ]
        back_populates="cluster", order_by="ClusterEvent.ts", cascade="all, delete-orphan"
    )  # pyright: ignore[reportInvalidTypeArguments]

class ClusterEvent(Base):
    __tablename__ = "cluster_events"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    cluster_id: Mapped[int] = mapped_column(ForeignKey("clusters.id", ondelete="CASCADE"), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    type: Mapped[str] = mapped_column(String(32))  # pyright: ignore[reportInvalidTypeArguments]
    message: Mapped[str] = mapped_column(Text, default="")  # pyright: ignore[reportInvalidTypeArguments]
    cluster: Mapped[Cluster] = relationship(back_populates="cluster_events")  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


class ClusterUptime(Base):
    """Segmentos em que o cluster ficou ligado — base para o consumo (DBU)."""

    __tablename__ = "cluster_uptime"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    cluster_id: Mapped[int] = mapped_column(ForeignKey("clusters.id", ondelete="CASCADE"), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    started_at: Mapped[datetime] = mapped_column(DateTime)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


# ---------------------------------------------------------------- workspace

class Notebook(Base):
    __tablename__ = "notebooks"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    name: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    folder: Mapped[str] = mapped_column(String(512), default="/Shared")  # pyright: ignore[reportInvalidTypeArguments]
    default_language: Mapped[str] = mapped_column(String(16), default="python")  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    owner: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    cluster_id: Mapped[int | None] = mapped_column(ForeignKey("clusters.id", ondelete="SET NULL"), nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    cells: Mapped[list["Cell"]] = relationship(  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType ]
        back_populates="notebook", order_by="Cell.position", cascade="all, delete-orphan"
    )


class Cell(Base):
    __tablename__ = "cells"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    notebook_id: Mapped[int] = mapped_column(ForeignKey("notebooks.id", ondelete="CASCADE"), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    position: Mapped[int] = mapped_column(Integer, default=0)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    language: Mapped[str] = mapped_column(String(16), default="python")  # python | sql | markdown  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    source: Mapped[str] = mapped_column(Text, default="")  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    outputs: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    status: Mapped[str | None] = mapped_column(String(16), nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    exec_count: Mapped[int | None] = mapped_column(Integer, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    notebook: Mapped[Notebook] = relationship(back_populates="cells")  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


class SavedQuery(Base):
    __tablename__ = "saved_queries"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    name: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    description: Mapped[str] = mapped_column(Text, default="")  # pyright: ignore[reportInvalidTypeArguments]
    sql: Mapped[str] = mapped_column(Text)  # pyright: ignore[reportInvalidTypeArguments]
    owner: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


class QueryHistory(Base):
    __tablename__ = "query_history"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    sql: Mapped[str] = mapped_column(Text)  # pyright: ignore[reportInvalidTypeArguments]
    user: Mapped[str] = mapped_column(String(255), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    status: Mapped[str] = mapped_column(String(16))  # pyright: ignore[reportInvalidTypeArguments]
    source: Mapped[str] = mapped_column(String(32), default="sql_editor")  # pyright: ignore[reportInvalidTypeArguments]
    cluster_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    row_count: Mapped[int] = mapped_column(Integer, default=0)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    error: Mapped[str | None] = mapped_column(Text, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


# ---------------------------------------------------------------- workflows

class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    name: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    description: Mapped[str] = mapped_column(Text, default="")  # pyright: ignore[reportInvalidTypeArguments]
    owner: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    cluster_id: Mapped[int | None] = mapped_column(ForeignKey("clusters.id", ondelete="SET NULL"), nullable=True)  # pyright: ignore[reportInvalidTypeArguments]
    schedule_cron: Mapped[str | None] = mapped_column(String(64), nullable=True)  # pyright: ignore[reportInvalidTypeArguments]
    schedule_enabled: Mapped[bool] = mapped_column(Boolean, default=False)  # pyright: ignore[reportInvalidTypeArguments]
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=3600)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    tags: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # pyright: ignore[reportInvalidTypeArguments]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    tasks: Mapped[list["JobTask"]] = relationship(  # pyright: ignore[reportInvalidTypeArguments]
        back_populates="job", order_by="JobTask.id", cascade="all, delete-orphan"  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType ]
    )


class JobTask(Base):
    __tablename__ = "job_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    key: Mapped[str] = mapped_column(String(128))  # pyright: ignore[reportInvalidTypeArguments]
    type: Mapped[str] = mapped_column(String(16))  # notebook | sql | quality  # pyright: ignore[reportInvalidTypeArguments]
    notebook_id: Mapped[int | None] = mapped_column(ForeignKey("notebooks.id", ondelete="SET NULL"), nullable=True)  # pyright: ignore[reportInvalidTypeArguments]
    sql: Mapped[str | None] = mapped_column(Text, nullable=True)  # pyright: ignore[reportInvalidTypeArguments]
    quality_table: Mapped[str | None] = mapped_column(String(512), nullable=True)  # pyright: ignore[reportInvalidTypeArguments]
    depends_on: Mapped[list[str]] = mapped_column(JSON, default=list)  # pyright: ignore[reportInvalidTypeArguments]
    max_retries: Mapped[int] = mapped_column(Integer, default=0)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    config: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # tarefas de ingestão
    job: Mapped[Job] = relationship(back_populates="tasks")  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


class JobRun(Base):
    __tablename__ = "job_runs"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    trigger: Mapped[str] = mapped_column(String(16), default="manual")  # manual | schedule | api  # pyright: ignore[reportInvalidTypeArguments]
    status: Mapped[str] = mapped_column(String(16), default="PENDING")  # pyright: ignore[reportInvalidTypeArguments]
    triggered_by: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    task_runs: Mapped[list["TaskRun"]] = relationship(  # pyright: ignore[reportInvalidTypeArguments]
        back_populates="run", order_by="TaskRun.id", cascade="all, delete-orphan"  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType ]
    )


class TaskRun(Base):
    __tablename__ = "task_runs"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    run_id: Mapped[int] = mapped_column(ForeignKey("job_runs.id", ondelete="CASCADE"), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    task_key: Mapped[str] = mapped_column(String(128))  # pyright: ignore[reportInvalidTypeArguments]
    status: Mapped[str] = mapped_column(String(16), default="PENDING")  # pyright: ignore[reportInvalidTypeArguments]
    attempt: Mapped[int] = mapped_column(Integer, default=0)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    log: Mapped[str] = mapped_column(Text, default="")  # pyright: ignore[reportInvalidTypeArguments]
    error: Mapped[str | None] = mapped_column(Text, nullable=True)  # pyright: ignore[reportInvalidTypeArguments]
    run: Mapped[JobRun] = relationship(back_populates="task_runs")  # pyright: ignore[reportInvalidTypeArguments]


# ---------------------------------------------------------------- qualidade

class QualityRule(Base):
    __tablename__ = "quality_rules"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    table_name: Mapped[str] = mapped_column(String(512), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    name: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    rule_type: Mapped[str] = mapped_column(String(32))  # pyright: ignore[reportInvalidTypeArguments]
    column: Mapped[str | None] = mapped_column(String(255), nullable=True)  # pyright: ignore[reportInvalidTypeArguments]
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # pyright: ignore[reportInvalidTypeArguments]
    severity: Mapped[str] = mapped_column(String(8), default="fail")  # warn | fail  # pyright: ignore[reportInvalidTypeArguments]
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)  # pyright: ignore[reportInvalidTypeArguments]
    created_by: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


class QualityResult(Base):
    __tablename__ = "quality_results"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    rule_id: Mapped[int] = mapped_column(ForeignKey("quality_rules.id", ondelete="CASCADE"), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    run_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    passed: Mapped[bool] = mapped_column(Boolean)  # pyright: ignore[reportInvalidTypeArguments]
    observed: Mapped[float | None] = mapped_column(Float, nullable=True)  # pyright: ignore[reportInvalidTypeArguments]
    message: Mapped[str] = mapped_column(Text, default="")  # pyright: ignore[reportInvalidTypeArguments]


# ---------------------------------------------------------------- dashboards

class Dashboard(Base):
    __tablename__ = "dashboards"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    name: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    description: Mapped[str] = mapped_column(Text, default="")  # pyright: ignore[reportInvalidTypeArguments]
    owner: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    widgets: Mapped[list["Widget"]] = relationship(  # pyright: ignore[reportInvalidTypeArguments]
        back_populates="dashboard", order_by="Widget.position", cascade="all, delete-orphan"  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType ]
    )


class Widget(Base):
    __tablename__ = "widgets"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    dashboard_id: Mapped[int] = mapped_column(ForeignKey("dashboards.id", ondelete="CASCADE"), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    title: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    sql: Mapped[str] = mapped_column(Text)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    viz: Mapped[str] = mapped_column(String(16), default="table")  # table | bar | line | area | pie | counter  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # {x, y}  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    width: Mapped[int] = mapped_column(Integer, default=1)  # 1..3 colunas  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    position: Mapped[int] = mapped_column(Integer, default=0)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    dashboard: Mapped[Dashboard] = relationship(back_populates="widgets")  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType, reportUnknownParameterType]


# ---------------------------------------------------------------- ML

class Experiment(Base):
    __tablename__ = "experiments"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    name: Mapped[str] = mapped_column(String(255), unique=True)  # pyright: ignore[reportInvalidTypeArguments]
    description: Mapped[str] = mapped_column(Text, default="")  # pyright: ignore[reportInvalidTypeArguments]
    owner: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


class MLRun(Base):
    __tablename__ = "ml_runs"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    experiment_id: Mapped[int] = mapped_column(ForeignKey("experiments.id", ondelete="CASCADE"), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    name: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    status: Mapped[str] = mapped_column(String(16), default="RUNNING")  # pyright: ignore[reportInvalidTypeArguments]
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # pyright: ignore[reportInvalidTypeArguments]
    metrics: Mapped[dict[str, float]] = mapped_column(JSON, default=dict)  # pyright: ignore[reportInvalidTypeArguments]
    tags: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # pyright: ignore[reportInvalidTypeArguments]
    user: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


class RegisteredModel(Base):
    __tablename__ = "registered_models"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    name: Mapped[str] = mapped_column(String(255), unique=True)  # pyright: ignore[reportInvalidTypeArguments]
    description: Mapped[str] = mapped_column(Text, default="")  # pyright: ignore[reportInvalidTypeArguments]
    owner: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    versions: Mapped[list["ModelVersion"]] = relationship(  # pyright: ignore[reportInvalidTypeArguments]
        back_populates="model", order_by="ModelVersion.version", cascade="all, delete-orphan"
    )


class ModelVersion(Base):
    __tablename__ = "model_versions"
    id: Mapped[int] = mapped_column(primary_key=True)  # pyright: ignore[reportInvalidTypeArguments]
    model_id: Mapped[int] = mapped_column(ForeignKey("registered_models.id", ondelete="CASCADE"), index=True)  # pyright: ignore[reportInvalidTypeArguments]
    version: Mapped[int] = mapped_column(Integer)  # pyright: ignore[reportInvalidTypeArguments]
    run_id: Mapped[int | None] = mapped_column(ForeignKey("ml_runs.id", ondelete="SET NULL"), nullable=True)  # pyright: ignore[reportInvalidTypeArguments]
    stage: Mapped[str] = mapped_column(String(16), default="None")  # None | Staging | Production | Archived  # pyright: ignore[reportInvalidTypeArguments]
    created_by: Mapped[str] = mapped_column(String(255))  # pyright: ignore[reportInvalidTypeArguments]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]
    model: Mapped[RegisteredModel] = relationship(back_populates="versions")  # pyright: ignore[reportInvalidTypeArguments, reportUnknownReturnType]


# ---------------------------------------------------------------- configuração do blueprint

class PlatformSetting(Base):
    """Configuração da instalação, por seção (organização, implantação, IA, backup...)."""

    __tablename__ = "platform_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    updated_by: Mapped[str] = mapped_column(String(255), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class StorageLocation(Base):
    """Local de armazenamento: 'managed' guarda catálogos e volumes; 'external' é origem de ingestão."""

    __tablename__ = "storage_locations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    purpose: Mapped[str] = mapped_column(String(16))  # managed | external
    type: Mapped[str] = mapped_column(String(16))  # local | s3 | azure | gcs
    url: Mapped[str] = mapped_column(String(1024))
    options: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # region, endpoint, auth...
    credentials: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)  # cifradas
    allowed_roles: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["admin", "engineer"])
    comment: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Connection(Base):
    """Conexão com banco de dados de origem (PostgreSQL, MySQL) para ingestão."""

    __tablename__ = "connections"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    type: Mapped[str] = mapped_column(String(16))  # postgres | mysql
    options: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # host, port, database, user, sslmode
    credentials: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)  # password (cifrada)
    allowed_roles: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["admin", "engineer"])
    comment: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BackupRun(Base):
    __tablename__ = "backup_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="RUNNING")
    trigger: Mapped[str] = mapped_column(String(16), default="manual")
    path: Mapped[str] = mapped_column(String(1024), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    triggered_by: Mapped[str] = mapped_column(String(255), default="system")
