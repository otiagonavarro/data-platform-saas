"""Criptografia em repouso de credenciais (segredos, chaves de nuvem, senhas de conexões).

A chave Fernet é derivada de LF_SECRET_KEY — perder essa variável significa perder as credenciais
gravadas; por isso o blueprint exige defini-la explicitamente em produção.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from .config import settings

_PREFIX = "enc:"


def _fernet() -> Fernet:
    digest = hashlib.sha256(("lakeforge-at-rest:" + settings.secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(value: str) -> str:
    return _PREFIX + _fernet().encrypt(value.encode()).decode()


def decrypt(value: str | None) -> str | None:
    if value is None:
        return None
    if not value.startswith(_PREFIX):
        return value  # gravado antes da criptografia existir
    try:
        return _fernet().decrypt(value[len(_PREFIX):].encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Não foi possível decifrar a credencial: LF_SECRET_KEY mudou desde que ela foi gravada.") from exc


def encrypt_dict(values: dict) -> dict:
    return {k: encrypt(str(v)) for k, v in values.items() if v not in (None, "")}


def decrypt_dict(values: dict | None) -> dict:
    return {k: decrypt(v) for k, v in (values or {}).items()}
