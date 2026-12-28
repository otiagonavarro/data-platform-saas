"""Expectativas de qualidade de dados (estilo DLT expectations / Great Expectations)."""

from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..engine import EngineError, lakehouse, quote_ident
from ..models import QualityResult, QualityRule, User, utcnow
from .sql import run_sql

RULE_TYPES = {
    "not_null": "Coluna sem nulos",
    "unique": "Valores únicos",
    "range": "Valores dentro de um intervalo",
    "accepted_values": "Somente valores aceitos",
    "row_count_min": "Quantidade mínima de linhas",
    "freshness": "Dados atualizados (horas)",
    "custom_sql": "SQL personalizado (conta linhas inválidas)",
}
NEEDS_COLUMN = {"not_null", "unique", "range", "accepted_values", "freshness"}


def _literal(v: Any) -> str:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def validate_rule(rule_type: str, table: str, column: str | None, params: dict[str, Any]) -> None:
    if rule_type not in RULE_TYPES:
        raise EngineError(f"Tipo de regra desconhecido: {rule_type}")
    if not lakehouse().table_exists(table):
        raise EngineError(f"A tabela '{table}' não existe.")
    if rule_type in NEEDS_COLUMN:
        cols = {c["name"] for c in lakehouse().columns(table)}
        if column not in cols:
            raise EngineError(f"A coluna '{column}' não existe em {table}.")
    if rule_type == "range" and params.get("min") is None and params.get("max") is None:
        raise EngineError("Informe 'min' e/ou 'max' para a regra de intervalo.")
    if rule_type == "accepted_values" and not params.get("values"):
        raise EngineError("Informe a lista de valores aceitos.")
    if rule_type == "custom_sql" and not str(params.get("sql", "")).strip().lower().startswith(("select", "with")):
        raise EngineError("A regra personalizada precisa ser um SELECT que retorna a contagem de linhas inválidas.")


def rule_sql(rule: QualityRule) -> str:
    t = rule.table_name
    col = quote_ident(rule.column) if rule.column else None
    p = rule.params or {}
    match rule.rule_type:
        case "not_null":
            return f"SELECT count(*) FROM {t} WHERE {col} IS NULL"
        case "unique":
            return f"SELECT count(*) FROM (SELECT {col} FROM {t} WHERE {col} IS NOT NULL GROUP BY 1 HAVING count(*) > 1)"
        case "range":
            conds = []
            if p.get("min") is not None:
                conds.append(f"{col} < {_literal(p['min'])}")
            if p.get("max") is not None:
                conds.append(f"{col} > {_literal(p['max'])}")
            return f"SELECT count(*) FROM {t} WHERE {' OR '.join(conds)}"
        case "accepted_values":
            values = ", ".join(_literal(v) for v in p["values"])
            return f"SELECT count(*) FROM {t} WHERE {col} IS NOT NULL AND {col} NOT IN ({values})"
        case "row_count_min":
            return f"SELECT count(*) FROM {t}"
        case "freshness":
            return f"SELECT date_diff('minute', max({col})::TIMESTAMP, now()::TIMESTAMP) / 60.0 FROM {t}"
        case "custom_sql":
            return p["sql"]
    raise EngineError(f"Tipo de regra desconhecido: {rule.rule_type}")


def evaluate(db: Session, user: User, rule: QualityRule) -> QualityResult:
    p = rule.params or {}
    try:
        res = run_sql(db, user, rule_sql(rule), source="quality", record_history=False)
        observed = res.rows[0][0] if res.rows else None
        observed = float(observed) if observed is not None else None
        if rule.rule_type == "row_count_min":
            passed = observed is not None and observed >= float(p.get("min", 1))
            message = f"{int(observed or 0)} linhas (mínimo {p.get('min', 1)})"
        elif rule.rule_type == "freshness":
            limit = float(p.get("max_hours", 24))
            passed = observed is not None and observed <= limit
            message = "Tabela vazia" if observed is None else f"Último registro há {observed:.1f} h (limite {limit:g} h)"
        else:
            passed = (observed or 0) == 0
            message = "Nenhuma linha inválida" if passed else f"{int(observed)} linhas violam a regra"
    except EngineError as exc:
        observed, passed, message = None, False, f"Erro ao avaliar: {exc}"
    result = QualityResult(rule_id=rule.id, passed=passed, observed=observed, message=message, run_at=utcnow())
    db.add(result)
    db.commit()
    return result


def run_table_checks(db: Session, user: User, table: str) -> list[tuple[QualityRule, QualityResult]]:
    rules = db.scalars(select(QualityRule).where(QualityRule.table_name == table, QualityRule.enabled)).all()
    return [(r, evaluate(db, user, r)) for r in rules]


def latest_results(db: Session, rule_ids: list[int]) -> dict[int, QualityResult]:
    out: dict[int, QualityResult] = {}
    if not rule_ids:
        return out
    rows = db.scalars(
        select(QualityResult).where(QualityResult.rule_id.in_(rule_ids)).order_by(QualityResult.run_at.desc())
    ).all()
    for r in rows:
        out.setdefault(r.rule_id, r)
    return out


def recent_failures(db: Session, hours: int = 24) -> int:
    since = utcnow() - timedelta(hours=hours)
    latest = latest_results(db, [r.id for r in db.scalars(select(QualityRule)).all()])
    return sum(1 for r in latest.values() if not r.passed and r.run_at >= since)
