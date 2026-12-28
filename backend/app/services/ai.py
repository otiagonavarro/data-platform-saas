"""Assistente de dados com Claude, no provedor que o cliente escolher (API, Bedrock, Vertex ou Foundry)."""

import json
import time
from typing import Any

import anthropic
from sqlalchemy.orm import Session

from ..engine import EngineError
from . import platform

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "sql": {"type": "string", "description": "Consulta SQL pronta para executar"},
        "explanation": {"type": "string", "description": "Explicação curta do que a consulta faz"},
    },
    "required": ["sql", "explanation"],
    "additionalProperties": False,
}


class AssistantUnavailable(EngineError):
    pass


def config(db: Session) -> dict[str, Any]:
    return platform.get(db, "ai", reveal=True)


def _client(cfg: dict[str, Any]):
    provider = cfg["provider"]
    if provider == "anthropic":
        return anthropic.Anthropic(api_key=cfg["api_key"]) if cfg.get("api_key") else anthropic.Anthropic()
    if provider == "bedrock":
        return anthropic.AnthropicBedrockMantle(aws_region=cfg["region"])
    if provider == "vertex":
        return anthropic.AnthropicVertex(project_id=cfg["project_id"], region=cfg["region"])
    if provider == "foundry":
        return anthropic.AnthropicFoundry(api_key=cfg["api_key"], resource=cfg["resource"])
    raise AssistantUnavailable("O assistente de IA está desativado nesta instalação.")


def _create(cfg: dict[str, Any], **kwargs):
    client = _client(cfg)
    model = cfg.get("model") or platform.AI_PROVIDERS[cfg["provider"]]["default_model"]
    try:
        if cfg["provider"] == "anthropic":
            # Fallback de recusa no servidor só existe na API da Anthropic.
            return client.beta.messages.create(model=model, betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
        return client.messages.create(model=model, **kwargs)
    except anthropic.AuthenticationError as exc:
        raise AssistantUnavailable("Credenciais do provedor de IA inválidas.") from exc
    except anthropic.PermissionDeniedError as exc:
        raise AssistantUnavailable("A identidade do servidor não tem permissão para usar este modelo no provedor.") from exc
    except anthropic.NotFoundError as exc:
        raise AssistantUnavailable(f"Modelo '{model}' não encontrado neste provedor/região.") from exc
    except anthropic.RateLimitError as exc:
        raise EngineError("Limite de uso do assistente atingido. Tente de novo em instantes.") from exc
    except anthropic.APIStatusError as exc:
        raise EngineError(f"O provedor de IA respondeu com erro {exc.status_code}.") from exc
    except anthropic.APIConnectionError as exc:
        raise AssistantUnavailable("Não foi possível conectar ao provedor de IA a partir deste servidor.") from exc


def ask_sql(db: Session, system: str, content: str) -> dict[str, Any]:
    cfg = config(db)
    response = _create(
        cfg, max_tokens=16000, system=system, messages=[{"role": "user", "content": content}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
    )
    if response.stop_reason == "refusal":
        raise EngineError("O assistente não pôde atender a este pedido. Reformule a pergunta.")
    text = next((b.text for b in response.content if b.type == "text"), "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise EngineError("Resposta do assistente em formato inesperado.") from exc
    return {"sql": data["sql"], "explanation": data["explanation"], "model": response.model}


def test(db: Session) -> dict[str, Any]:
    cfg = config(db)
    started = time.perf_counter()
    response = _create(cfg, max_tokens=2000, output_config={"effort": "low"},
                       messages=[{"role": "user", "content": "Responda apenas: OK"}])
    text = next((b.text for b in response.content if b.type == "text"), "").strip()
    return {"ok": True, "model": response.model, "reply": text[:50], "latency_ms": int((time.perf_counter() - started) * 1000)}
