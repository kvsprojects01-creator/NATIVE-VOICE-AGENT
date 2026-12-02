import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .config import ACCESS_TTL_S, JWT_SECRET, REFRESH_TTL_S
from .db import get_db
from .models import ApiKey, User, Workspace, utcnow

_ITER = 200_000


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, _ITER)
    return f"pbkdf2_sha256${_ITER}${salt.hex()}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, it, salt, digest = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(dk.hex(), digest)
    except ValueError:
        return False


def make_token(user_id: str, kind: str, ttl: int | None = None, **extra) -> str:
    now = int(time.time())
    ttl = ttl or (ACCESS_TTL_S if kind == "access" else REFRESH_TTL_S)
    return jwt.encode({"sub": user_id, "typ": kind, "iat": now, "exp": now + ttl, **extra}, JWT_SECRET, "HS256")


def decode_token(token: str, kind: str) -> dict:
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token")
    if claims.get("typ") != kind:
        raise HTTPException(401, "Wrong token type")
    return claims


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


@dataclass
class Ctx:
    user: User
    ws: Workspace
    db: Session


def ctx_for_token(db: Session, token: str) -> Ctx:
    if token.startswith("opk_"):  # workspace API key
        key = db.query(ApiKey).filter_by(key_hash=hash_api_key(token), revoked_at=None).first()
        if not key:
            raise HTTPException(401, "Invalid API key")
        key.last_used_at = utcnow()
        db.commit()
        ws = db.get(Workspace, key.workspace_id)
        return Ctx(db.get(User, ws.owner_id), ws, db)
    claims = decode_token(token, "access")
    user = db.get(User, claims["sub"])
    if not user:
        raise HTTPException(401, "User not found")
    ws = db.query(Workspace).filter_by(owner_id=user.id).first()
    if not ws:
        raise HTTPException(401, "Workspace not found")
    return Ctx(user, ws, db)


def current(request: Request, db: Session = Depends(get_db)) -> Ctx:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(401, "Missing bearer token")
    return ctx_for_token(db, auth[7:].strip())
