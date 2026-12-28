import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta  # pyright: ignore[reportAttributeAccessIssue]

import jwt  # pyright: ignore[reportMissingImports]
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import ApiToken, AuditLog, User, utcnow

PAT_PREFIX = "lfpat_"
_ITERATIONS = 200_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), _ITERATIONS).hex()
    return f"pbkdf2${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), _ITERATIONS).hex()
    return hmac.compare_digest(candidate, digest)


def create_access_token(user: User, hours: int | None = None) -> str:
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "exp": datetime.now(UTC) + timedelta(hours=hours or settings.token_ttl_hours),
    }
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_personal_token() -> str:
    return PAT_PREFIX + secrets.token_urlsafe(32)


def _resolve_user(token: str, db: Session) -> User | None:
    if token.startswith(PAT_PREFIX):
        row = db.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(token)))
        if not row or (row.expires_at and row.expires_at < utcnow()):
            return None
        row.last_used_at = utcnow()
        db.commit()
        return db.get(User, row.user_id)  # pyright: ignore[reportReturnType]
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return db.get(User, int(payload["sub"]))  # pyright: ignore[reportReturnType]


def current_user(request: Request, db: Session = Depends(get_db)) -> User:  # noqa: B008
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else ""
    user = _resolve_user(token, db) if token else None
    if not user or not user.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão inválida ou expirada. Entre novamente.")
    return user


def require_role(*roles: str):
    def checker(user: User = Depends(current_user)) -> User:  # noqa: B008
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Ação restrita aos papéis: {', '.join(roles)}.")
        return user

    return checker


require_admin = require_role("admin")
require_writer = require_role("admin", "engineer")


def audit(db: Session, user: str, action: str, resource_type: str, resource_id: str | int = "", **details) -> None:
    db.add(AuditLog(user=user, action=action, resource_type=resource_type, resource_id=str(resource_id), details=details))
    db.commit()
