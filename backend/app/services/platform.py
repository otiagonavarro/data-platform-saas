"""Configuração da instalação do blueprint: cada cliente define nuvem, armazenamento, IA, políticas e backup."""

import copy
from typing import Any

from sqlalchemy.orm import Session

from ..crypto import decrypt, encrypt
from ..engine import EngineError
from ..models import PlatformSetting

SIZES = ["XS", "S", "M", "L", "XL"]
ROLES = ["admin", "engineer", "analyst"]

# Presets por destino de implantação: orientam o assistente de configuração e a checagem de prontidão.
TARGETS: dict[str, dict[str, Any]] = {
    "on_premise": {
        "label": "On-premise",
        "description": "Servidores do cliente (VM, bare metal ou Kubernetes interno).",
        "managed_storage_hint": "/srv/lakeforge — disco local, SAN ou NFS montado",
        "object_storage": ["local", "s3"],
        "object_storage_note": "Compartilhamentos de rede montados (local) ou MinIO/Ceph compatíveis com S3.",
        "ai_providers": ["disabled", "anthropic"],
        "regions": [],
    },
    "aws": {
        "label": "AWS",
        "description": "EKS, ECS ou EC2 com volume EBS gp3 para o armazenamento gerenciado.",
        "managed_storage_hint": "/mnt/lakeforge — volume EBS gp3",
        "object_storage": ["s3", "local"],
        "object_storage_note": "Buckets S3 com chaves de acesso ou a role IAM da instância (IRSA).",
        "ai_providers": ["bedrock", "anthropic", "disabled"],
        "regions": ["sa-east-1", "us-east-1", "us-east-2", "us-west-2", "eu-west-1", "eu-central-1"],
    },
    "azure": {
        "label": "Microsoft Azure",
        "description": "AKS ou VM com Azure Managed Disk para o armazenamento gerenciado.",
        "managed_storage_hint": "/mnt/lakeforge — Azure Managed Disk (Premium SSD)",
        "object_storage": ["azure", "local"],
        "object_storage_note": "Contas de armazenamento (Blob/ADLS Gen2) com connection string ou identidade gerenciada.",
        "ai_providers": ["foundry", "anthropic", "disabled"],
        "regions": ["brazilsouth", "eastus", "eastus2", "westeurope", "northeurope"],
    },
    "gcp": {
        "label": "Google Cloud",
        "description": "GKE ou Compute Engine com Persistent Disk para o armazenamento gerenciado.",
        "managed_storage_hint": "/mnt/lakeforge — Persistent Disk (pd-ssd/pd-balanced)",
        "object_storage": ["gcs", "local"],
        "object_storage_note": "Buckets GCS com chave HMAC ou Workload Identity.",
        "ai_providers": ["vertex", "anthropic", "disabled"],
        "regions": ["southamerica-east1", "us-central1", "us-east4", "europe-west1", "global"],
    },
}

AI_PROVIDERS: dict[str, dict[str, Any]] = {
    "disabled": {"label": "Desativado", "default_model": ""},
    "anthropic": {"label": "Claude API (Anthropic)", "default_model": "claude-opus-5-5",
                  "fields": ["api_key"], "note": "Chave de API da Anthropic. Funciona em qualquer destino com saída para a internet."},
    "bedrock": {"label": "Claude no Amazon Bedrock", "default_model": "anthropic.claude-opus-5-5",
                "fields": ["region"], "note": "Usa as credenciais AWS do ambiente (role IAM/IRSA). Dados não saem da conta AWS do cliente."},
    "vertex": {"label": "Claude no Google Vertex AI", "default_model": "claude-opus-5-5",
               "fields": ["project_id", "region"], "note": "Usa Application Default Credentials / Workload Identity."},
    "foundry": {"label": "Claude no Microsoft Foundry", "default_model": "claude-opus-5-5",
                "fields": ["resource", "api_key"], "note": "Recurso do Foundry e chave de API do recurso."},
}

DEFAULTS: dict[str, dict[str, Any]] = {
    "organization": {"name": "", "domain": "", "setup_completed": False},
    "deployment": {"target": "on_premise", "region": "", "environment": "production"},
    "security": {"password_min_length": 10, "session_hours": 12, "allowed_email_domains": []},
    "compute_policy": {
        "allowed_sizes": SIZES, "default_autoterminate_minutes": 60, "max_autoterminate_minutes": 240,
        "max_clusters_per_user": 3, "creator_roles": ["admin", "engineer"],
    },
    "storage": {"default_managed_location_id": None, "volumes_root": None},
    "engine": {"extension_repository": "", "memory_limit": "", "threads": None},
    "ai": {"provider": "disabled", "model": "", "region": "", "project_id": "", "resource": "", "api_key": ""},
    "backup": {"enabled": False, "location_id": None, "cron": "0 3 * * *", "retain": 7, "include_volumes": True, "next_run_at": None},
    "ingestion": {"max_upload_mb": 500, "allow_url_download": True},
}
SECRET_FIELDS = {"ai": {"api_key"}}
EDITABLE = set(DEFAULTS) - {"storage"}


def _row(db: Session, key: str) -> PlatformSetting | None:
    return db.get(PlatformSetting, key)


def get(db: Session, section: str, reveal: bool = False) -> dict[str, Any]:
    if section not in DEFAULTS:
        raise EngineError(f"Seção de configuração desconhecida: {section}")
    data = copy.deepcopy(DEFAULTS[section])
    row = _row(db, section)
    if row:
        data.update(row.value or {})
    for field in SECRET_FIELDS.get(section, ()):
        stored = data.get(field) or ""
        if reveal:
            data[field] = decrypt(stored) if stored else ""
        else:
            data[field] = ""
            data[f"has_{field}"] = bool(stored)
    return data


def get_all(db: Session) -> dict[str, dict[str, Any]]:
    return {s: get(db, s) for s in DEFAULTS}


def _validate(section: str, data: dict[str, Any]) -> None:
    if section == "deployment":
        if data["target"] not in TARGETS:
            raise EngineError("Destino deve ser on_premise, aws, azure ou gcp.")
        if data["environment"] not in ("production", "staging", "development"):
            raise EngineError("Ambiente deve ser production, staging ou development.")
    elif section == "security":
        if not 8 <= int(data["password_min_length"]) <= 64:
            raise EngineError("O tamanho mínimo de senha deve ficar entre 8 e 64.")
        if not 1 <= int(data["session_hours"]) <= 168:
            raise EngineError("A duração da sessão deve ficar entre 1 e 168 horas.")
        data["allowed_email_domains"] = [d.strip().lower().lstrip("@") for d in data["allowed_email_domains"] if d.strip()]
    elif section == "compute_policy":
        if not data["allowed_sizes"] or any(s not in SIZES for s in data["allowed_sizes"]):
            raise EngineError(f"Tamanhos permitidos devem estar em {', '.join(SIZES)}.")
        if int(data["default_autoterminate_minutes"]) > int(data["max_autoterminate_minutes"]):
            raise EngineError("O auto-desligamento padrão não pode passar do máximo.")
        if any(r not in ROLES for r in data["creator_roles"]):
            raise EngineError("Papéis inválidos em quem pode criar compute.")
    elif section == "ai":
        if data["provider"] not in AI_PROVIDERS:
            raise EngineError("Provedor de IA desconhecido.")
        if not data.get("model") and data["provider"] != "disabled":
            data["model"] = AI_PROVIDERS[data["provider"]]["default_model"]
        if data["provider"] == "bedrock" and not data.get("region"):
            raise EngineError("Informe a região AWS do Bedrock.")
        if data["provider"] == "vertex" and not (data.get("project_id") and data.get("region")):
            raise EngineError("Informe o projeto e a região do Vertex AI.")
        if data["provider"] == "foundry" and not data.get("resource"):
            raise EngineError("Informe o nome do recurso do Foundry.")
    elif section == "backup":
        from croniter import croniter

        if data["enabled"] and not data.get("location_id"):
            raise EngineError("Escolha um local de armazenamento para os backups.")
        if not croniter.is_valid(data["cron"]):
            raise EngineError("Expressão cron de backup inválida.")
        if not 1 <= int(data["retain"]) <= 365:
            raise EngineError("Mantenha entre 1 e 365 backups.")


def put(db: Session, section: str, changes: dict[str, Any], by: str, *, internal: bool = False) -> dict[str, Any]:
    if section not in DEFAULTS or (not internal and section not in EDITABLE):
        raise EngineError(f"A seção '{section}' não pode ser alterada por aqui.")
    current = get(db, section, reveal=True)
    allowed = set(DEFAULTS[section])
    for k, v in changes.items():
        if k not in allowed:
            continue
        if k in SECRET_FIELDS.get(section, ()) and not v:
            continue  # campo de segredo vazio = manter o valor atual
        current[k] = v
    _validate(section, current)
    stored = dict(current)
    for field in SECRET_FIELDS.get(section, ()):
        stored[field] = encrypt(stored[field]) if stored.get(field) else ""
    row = _row(db, section)
    if row:
        row.value, row.updated_by = stored, by
    else:
        db.add(PlatformSetting(key=section, value=stored, updated_by=by))
    db.commit()
    return get(db, section)


def setup_completed(db: Session) -> bool:
    return bool(get(db, "organization").get("setup_completed"))
