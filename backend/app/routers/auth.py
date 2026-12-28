from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ApiToken, User, utcnow
from ..services import platform
from ..security import (
    audit,
    create_access_token,
    current_user,
    hash_token,
    new_personal_token,
    verify_password,
)
from ..utils import to_dict  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api/auth", tags=["auth"])


def public_user(u: User) -> dict:
    return to_dict(u, exclude={"password_hash"})


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):  # noqa: B008
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if not user or not user.active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "E-mail ou senha incorretos.")
    user.last_login_at = utcnow()
    db.commit()
    audit(db, user.email, "login", "user", user.id)
    hours = platform.get(db, "security")["session_hours"]
    return {"token": create_access_token(user, hours), "user": public_user(user)}


@router.get("/me")
def me(user: User = Depends(current_user)):  # noqa: B008
    return public_user(user)


class TokenIn(BaseModel):
    name: str
    days: int | None = 90


@router.get("/tokens")
def list_tokens(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    rows = db.scalars(select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.id.desc())).all()
    return [to_dict(t, exclude={"token_hash"}) for t in rows]


@router.post("/tokens")
def create_token(body: TokenIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    raw = new_personal_token()
    tok = ApiToken(
        user_id=user.id, name=body.name, token_hash=hash_token(raw), prefix=raw[:12],
        expires_at=utcnow() + timedelta(days=body.days) if body.days else None,
    )
    db.add(tok)
    db.commit()
    audit(db, user.email, "create_token", "token", tok.id, name=body.name)
    return {**to_dict(tok, exclude={"token_hash"}), "token": raw}


@router.delete("/tokens/{token_id}")
def revoke_token(token_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    tok = db.get(ApiToken, token_id)
    if not tok or tok.user_id != user.id:  # pyright: ignore[reportAttributeAccessIssue]
        raise HTTPException(404, "Token não encontrado.")
    db.delete(tok)
    db.commit()
    audit(db, user.email, "revoke_token", "token", token_id)
    return {"ok": True}
