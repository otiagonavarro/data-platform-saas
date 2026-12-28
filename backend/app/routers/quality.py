from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine import EngineError  # pyright: ignore[reportMissingImports]
from ..models import QualityResult, QualityRule, User
from ..security import audit, current_user, require_writer
from ..services import governance as gov  # pyright: ignore[reportMissingImports]
from ..services import quality as svc  # pyright: ignore[reportMissingImports]
from ..utils import to_dict  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api/quality", tags=["quality"])


class RuleIn(BaseModel):
    table_name: str
    name: str
    rule_type: str
    column: str | None = None
    params: dict = Field(default_factory=dict)
    severity: str = "fail"
    enabled: bool = True


def _rule_dict(rule: QualityRule, latest: QualityResult | None) -> dict:
    return to_dict(rule, sql=svc.rule_sql(rule), latest=to_dict(latest) if latest else None)


@router.get("/rule-types")
def rule_types():
    return [{"id": k, "label": v, "needs_column": k in svc.NEEDS_COLUMN} for k, v in svc.RULE_TYPES.items()]


@router.get("/rules")
def list_rules(table: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    q = select(QualityRule).order_by(QualityRule.table_name, QualityRule.name)
    if table:
        q = q.where(QualityRule.table_name == table.lower())
    rules = db.scalars(q).all()
    latest = svc.latest_results(db, [r.id for r in rules])
    return [_rule_dict(r, latest.get(r.id)) for r in rules]


@router.post("/rules")
def create_rule(body: RuleIn, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    table = body.table_name.lower()
    if not gov.has_privilege(db, user, "SELECT", table):
        raise HTTPException(403, f"Você não tem SELECT em '{table}'.")
    if body.severity not in ("warn", "fail"):
        raise HTTPException(400, "Severidade deve ser warn ou fail.")
    try:
        svc.validate_rule(body.rule_type, table, body.column, body.params)
    except EngineError as exc:
        raise HTTPException(400, str(exc)) from exc
    rule = QualityRule(**{**body.model_dump(), "table_name": table}, created_by=user.email)
    db.add(rule)
    db.commit()
    audit(db, user.email, "create_quality_rule", "table", table, rule=rule.name)
    return _rule_dict(rule, svc.evaluate(db, user, rule))


@router.patch("/rules/{rule_id}")
def toggle_rule(rule_id: int, enabled: bool, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    rule = db.get(QualityRule, rule_id)
    if not rule:
        raise HTTPException(404, "Regra não encontrada.")
    rule.enabled = enabled  # pyright: ignore[reportAttributeAccessIssue]
    db.commit()
    return _rule_dict(rule, svc.latest_results(db, [rule.id]).get(rule.id))  # pyright: ignore[reportAttributeAccessIssue, reportArgumentType]


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, user: User = Depends(require_writer), db: Session = Depends(get_db)):  # noqa: B008
    rule = db.get(QualityRule, rule_id)
    if not rule:
        raise HTTPException(404, "Regra não encontrada.")
    db.delete(rule)
    db.commit()
    audit(db, user.email, "delete_quality_rule", "table", rule.table_name, rule=rule.name)  # pyright: ignore[reportAttributeAccessIssue]
    return {"ok": True}


class RunIn(BaseModel):
    table: str | None = None
    rule_ids: list[int] | None = None


@router.post("/run")
def run_checks(body: RunIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    q = select(QualityRule).where(QualityRule.enabled)
    if body.rule_ids:
        q = q.where(QualityRule.id.in_(body.rule_ids))
    elif body.table:
        q = q.where(QualityRule.table_name == body.table.lower())
    rules = db.scalars(q).all()
    out = []
    out.extend(
        _rule_dict(r, svc.evaluate(db, user, r))
        for r in rules
        if gov.has_privilege(db, user, "SELECT", r.table_name)
    )
    return out


@router.get("/rules/{rule_id}/results")
def results(rule_id: int, limit: int = 50, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    rows = db.scalars(select(QualityResult).where(QualityResult.rule_id == rule_id)
                      .order_by(QualityResult.run_at.desc()).limit(limit)).all()
    return [to_dict(r) for r in rows]


@router.get("/summary")
def summary(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    rules = db.scalars(select(QualityRule)).all()
    latest = svc.latest_results(db, [r.id for r in rules])
    tables: dict[str, dict] = {}
    for r in rules:
        t = tables.setdefault(r.table_name, {"table": r.table_name, "rules": 0, "passing": 0, "failing": 0, "warnings": 0, "last_run": None})
        t["rules"] += 1
        res = latest.get(r.id)
        if not res:
            continue
        if res.passed:
            t["passing"] += 1
        elif r.severity == "warn":
            t["warnings"] += 1
        else:
            t["failing"] += 1
        stamp = f"{res.run_at.isoformat()}Z"
        t["last_run"] = max(t["last_run"] or stamp, stamp)
    for t in tables.values():
        evaluated = t["passing"] + t["failing"] + t["warnings"]
        t["score"] = round(t["passing"] / evaluated, 3) if evaluated else None
    return sorted(tables.values(), key=lambda t: (t["score"] is None, t["score"] or 0))
