"""Assistente de dados: gera, corrige e explica SQL com Claude, usando o catálogo como contexto."""


from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine import EngineError, lakehouse  # pyright: ignore[reportMissingImports]
from ..models import User
from ..security import audit, current_user
from ..services import ai, platform
from ..services import governance as gov  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api/assistant", tags=["assistant"])

SYSTEM_PROMPT = """Você é o assistente de dados do Lakeforge, uma plataforma lakehouse.
O motor SQL é DuckDB, com namespace de três níveis catalogo.schema.tabela.
Escreva SQL no dialeto DuckDB e sempre use nomes de tabela totalmente qualificados.
Use apenas tabelas e colunas que aparecem no catálogo fornecido; se a pergunta não puder
ser respondida com elas, diga isso na explicação e devolva o SQL mais próximo possível.
Arquivos em volumes são lidos com read_csv_auto('/Volumes/...'), read_parquet ou read_json_auto.
Responda em português do Brasil. A explicação deve ter no máximo três frases."""

def _catalog_context(db: Session, user: User, max_tables: int = 150) -> str:
    lh = lakehouse()
    lines = []
    for cat in lh.catalogs():
        for sch in lh.schemas(cat):
            for t in lh.tables(cat, sch):
                full = f"{cat}.{sch}.{t['name']}"
                if not gov.has_privilege(db, user, "SELECT", full):
                    continue
                try:
                    cols = ", ".join(f"{c['name']} {c['type']}" for c in lh.columns(full))
                except EngineError:
                    continue
                lines.append(f"- {full} ({cols})")
                if len(lines) >= max_tables:
                    return "\n".join(lines)
    return "\n".join(lines) or "(nenhuma tabela acessível)"


@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    cfg = ai.config(db)
    enabled = cfg["provider"] != "disabled"
    return {"enabled": enabled, "provider": cfg["provider"], "model": cfg.get("model") if enabled else None,
            "provider_label": platform.AI_PROVIDERS[cfg["provider"]]["label"]}


class AskIn(BaseModel):
    prompt: str
    mode: str = "generate"  # generate | fix | explain
    sql: str | None = None
    error: str | None = None


@router.post("/sql")
def ask(body: AskIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    task = {
        "generate": f"Escreva uma consulta para: {body.prompt}",
        "fix": f"Corrija a consulta abaixo.\nErro: {body.error}\nPedido adicional: {body.prompt or '-'}",
        "explain": f"Explique a consulta abaixo e devolva-a formatada e comentada. {body.prompt or ''}",
    }.get(body.mode)
    if task is None:
        raise HTTPException(400, "Modo deve ser generate, fix ou explain.")
    content = f"<catalogo>\n{_catalog_context(db, user)}\n</catalogo>\n\n{task}"
    if body.sql:
        content += f"\n\n<sql>\n{body.sql}\n</sql>"
    try:
        result = ai.ask_sql(db, SYSTEM_PROMPT, content)
    except ai.AssistantUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except EngineError as exc:
        raise HTTPException(502, str(exc)) from exc
    audit(db, user.email, "assistant_sql", "assistant", body.mode, prompt=body.prompt[:200])
    return result
