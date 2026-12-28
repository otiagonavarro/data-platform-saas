"""Checklist de prontidão para produção — o que o consultor confere antes de entregar ao cliente."""

from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..engine import lakehouse
from ..models import Connection, StorageLocation, User, utcnow
from . import backup, platform, storage


def _item(id_: str, area: str, title: str, status: str, detail: str, fix: str = "") -> dict[str, Any]:
    return {"id": id_, "area": area, "title": title, "status": status, "detail": detail, "fix": fix}


def checklist(db: Session) -> list[dict[str, Any]]:
    cfg = platform.get_all(db)
    env = cfg["deployment"]["environment"]
    prod = env == "production"
    items = []

    items.append(_item("secret_key", "Segurança", "Chave de criptografia definida no ambiente",
                       "ok" if settings.secret_from_env else ("fail" if prod else "warn"),
                       "LF_SECRET_KEY vem do ambiente." if settings.secret_from_env else "A chave foi gerada automaticamente no disco.",
                       "Defina LF_SECRET_KEY (≥ 32 caracteres) num cofre de segredos (Secrets Manager, Key Vault, Secret Manager ou Kubernetes Secret) e guarde uma cópia: sem ela as credenciais gravadas não podem ser lidas."))
    admins = db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.active))
    items.append(_item("admins", "Segurança", "Pelo menos dois administradores",
                       "ok" if admins >= 2 else "warn", f"{admins} administrador(es) ativo(s).",
                       "Crie um segundo administrador para não depender de uma única conta."))
    domains = cfg["security"]["allowed_email_domains"]
    items.append(_item("domains", "Segurança", "Domínios de e-mail restritos", "ok" if domains else "warn",
                       ", ".join(domains) if domains else "Qualquer domínio pode ser cadastrado.",
                       "Restrinja aos domínios do cliente em Plataforma → Segurança."))
    cors = [o for o in settings.cors_origins if "localhost" not in o]
    items.append(_item("cors", "Rede", "Origem pública configurada (CORS)", "ok" if cors or not prod else "warn",
                       ", ".join(settings.cors_origins), "Defina LF_CORS_ORIGINS com a URL HTTPS da plataforma."))

    loc = storage.default_managed(db)
    if not loc:
        items.append(_item("managed", "Armazenamento", "Armazenamento gerenciado", "fail", "Nenhum local gerenciado padrão.", "Conclua o setup."))
    else:
        try:
            storage.check_writable(Path(loc.url))
            free, total = storage.free_space(Path(loc.url))
            pct = free / total if total else 0
            items.append(_item("managed", "Armazenamento", "Armazenamento gerenciado gravável com espaço",
                               "ok" if pct > 0.2 else ("warn" if pct > 0.1 else "fail"),
                               f"{loc.url}: {free / 2**30:.1f} GB livres de {total / 2**30:.1f} GB ({pct:.0%}).",
                               "Aumente o volume (EBS/Managed Disk/Persistent Disk) ou mova catálogos para outro local gerenciado."))
        except Exception as exc:
            items.append(_item("managed", "Armazenamento", "Armazenamento gerenciado gravável", "fail", str(exc), "Verifique a montagem do volume."))
        if Path(loc.url).resolve() == settings.data_dir.resolve() or str(Path(loc.url)).startswith("/tmp"):
            items.append(_item("managed_dir", "Armazenamento", "Dados fora do diretório da aplicação", "warn",
                               "O armazenamento gerenciado está no diretório de dados da aplicação.",
                               "Em produção, use um volume dedicado e persistente."))

    externals = db.scalars(select(StorageLocation).where(StorageLocation.purpose == "external")).all()
    conns = db.scalars(select(Connection)).all()
    untested = [s.name for s in [*externals, *conns] if not s.last_test_ok]
    items.append(_item("sources", "Ingestão", "Origens de dados testadas",
                       "info" if not externals and not conns else ("ok" if not untested else "warn"),
                       "Nenhuma origem cadastrada ainda." if not externals and not conns else
                       (f"{len(externals) + len(conns)} origem(ns) com teste OK." if not untested else f"Sem teste OK: {', '.join(untested)}."),
                       "Cadastre e teste os buckets e bancos do cliente em Administração → Armazenamento/Conexões."))

    bk = cfg["backup"]
    last = backup.last_success(db)
    if not bk["enabled"]:
        items.append(_item("backup", "Continuidade", "Backups agendados", "fail" if prod else "warn",
                           "Backups automáticos desativados.", "Ative em Administração → Backups e escolha um local fora do disco principal."))
    else:
        fresh = last and last.ended_at and utcnow() - last.ended_at < timedelta(hours=26)
        items.append(_item("backup", "Continuidade", "Backup recente com sucesso", "ok" if fresh else "warn",
                           f"Último: {last.ended_at:%d/%m %H:%M} UTC em {last.path}" if last else "Nenhum backup concluído ainda.",
                           "Execute um backup manual e valide a restauração conforme o runbook."))

    ai = cfg["ai"]
    items.append(_item("ai", "Assistente de IA", "Provedor do Claude configurado",
                       "info" if ai["provider"] == "disabled" else "ok",
                       "Desativado." if ai["provider"] == "disabled" else f"{platform.AI_PROVIDERS[ai['provider']]['label']} · {ai['model']}",
                       "Opcional. Teste a conexão em Administração → Assistente de IA."))
    items.append(_item("scheduler", "Operação", "Agendador ativo", "ok" if settings.scheduler_enabled else "fail",
                       "Jobs agendados, auto-desligamento e backups rodam." if settings.scheduler_enabled else "LF_SCHEDULER=0.",
                       "Remova LF_SCHEDULER=0 do ambiente."))
    demo = lakehouse().has_catalog("demo")
    items.append(_item("demo", "Operação", "Sem dados de demonstração em produção", "warn" if demo and prod else "ok",
                       "O catálogo 'demo' existe." if demo else "Nenhum dado de demonstração.",
                       "Remova com DROP CATALOG demo CASCADE no editor SQL."))
    return items
