import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from .config import ACCESS_TTL_S, JWT_SECRET, REFRESH_TTL_S, SESSION_MAX_AGE_S
from .db import get_db
from .models import ApiKey, RefreshToken, User, Workspace, new_id, utcnow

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


# ---- server-side refresh tokens (rotation + reuse detection), see models.RefreshToken

def _sha256(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _revoke_family(db: Session, family_id: str) -> int:
    return (db.query(RefreshToken).filter(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .update({RefreshToken.revoked_at: utcnow()}, synchronize_session=False))


def issue_refresh_token(db: Session, user_id: str, family_id: str | None = None, jti: str | None = None,
                        session_start: int | None = None) -> str:
    """Mint a refresh JWT and record its hash. A new family_id starts a new session. Caller commits.

    `session_start` (epoch s, the `sat` claim) is when the user signed in; the token never outlives
    `sat + SESSION_MAX_AGE_S`, however often it is rotated."""
    jti, family_id = jti or new_id(), family_id or new_id()
    now_s = int(time.time())
    sat = session_start or now_s
    left = sat + SESSION_MAX_AGE_S - now_s
    if left <= 0:
        raise HTTPException(401, SESSION_EXPIRED_MSG)
    token = make_token(user_id, "refresh", ttl=min(REFRESH_TTL_S, left), jti=jti, fam=family_id, sat=sat)
    exp = jwt.decode(token, options={"verify_signature": False})["exp"]
    now = utcnow()
    # Expired rows can go: their JWTs fail signature-time checks anyway, so they're useless for reuse detection.
    db.query(RefreshToken).filter(RefreshToken.user_id == user_id, RefreshToken.expires_at < now).delete(
        synchronize_session=False)
    db.add(RefreshToken(id=jti, user_id=user_id, family_id=family_id, token_hash=_sha256(token), created_at=now,
                        expires_at=datetime.fromtimestamp(exp, timezone.utc)))
    return token


def token_max_age(token: str) -> int:
    """Seconds until a (verified) token expires: the refresh cookie's Max-Age."""
    return max(0, int(jwt.decode(token, options={"verify_signature": False})["exp"]) - int(time.time()))


def _session_start(db: Session, claims: dict, family_id: str) -> int:
    """`sat` claim; pre-T13 tokens lack it, so fall back to the family's oldest stored row (conservative)."""
    if isinstance(claims.get("sat"), int):
        return claims["sat"]
    first = db.query(func.min(RefreshToken.created_at)).filter(RefreshToken.family_id == family_id).scalar()
    if first is None:
        return 0
    if first.tzinfo is None:  # SQLite returns naive UTC
        first = first.replace(tzinfo=timezone.utc)
    return int(first.timestamp())


SESSION_EXPIRED_MSG = "Your session has expired. Please sign in again."
REUSE_MSG = "Refresh token reuse detected; all sessions from that sign-in were signed out. Please sign in again."


def rotate_refresh_token(db: Session, token: str) -> tuple[User, str]:
    """Spend `token` and return its successor in the same family. Commits.

    A token that was already rotated (or loses a concurrent race to be spent) was presented twice: revoke the family.
    """
    claims = decode_token(token, "refresh")
    row = db.query(RefreshToken).filter_by(token_hash=_sha256(token)).first()
    if not row or row.id != claims.get("jti") or row.user_id != claims.get("sub"):
        raise HTTPException(401, "Invalid or expired token")
    if row.revoked_at is not None:
        if row.replaced_by is None:  # revoked by logout / logout-all / an earlier family revoke, not by rotation
            raise HTTPException(401, "Session has been signed out. Please sign in again.")
        _revoke_family(db, row.family_id)  # a rotated (spent) token came back: assume it was copied
        db.commit()
        raise HTTPException(401, REUSE_MSG)
    sat = _session_start(db, claims, row.family_id)
    if sat + SESSION_MAX_AGE_S <= int(time.time()):  # absolute cap: refresh never extends a session
        _revoke_family(db, row.family_id)
        db.commit()
        raise HTTPException(401, SESSION_EXPIRED_MSG)
    user = db.get(User, row.user_id)
    if not user:
        raise HTTPException(401, "User not found")
    new_jti = new_id()
    # Conditional UPDATE: of two concurrent refreshes with the same token only one can flip revoked_at.
    spent = (db.query(RefreshToken).filter(RefreshToken.id == row.id, RefreshToken.revoked_at.is_(None))
             .update({RefreshToken.revoked_at: utcnow(), RefreshToken.replaced_by: new_jti},
                     synchronize_session=False))
    if spent != 1:
        db.rollback()
        _revoke_family(db, row.family_id)
        db.commit()
        raise HTTPException(401, REUSE_MSG)
    new = issue_refresh_token(db, user.id, row.family_id, new_jti, session_start=sat)
    db.commit()
    return user, new


def revoke_refresh_session(db: Session, token: str) -> None:
    """Logout: revoke the presented token's session (its whole family). Silently ignores unknown tokens."""
    try:
        claims = decode_token(token, "refresh")
    except HTTPException:
        return
    row = db.query(RefreshToken).filter_by(token_hash=_sha256(token)).first()
    if row and row.id == claims.get("jti"):
        _revoke_family(db, row.family_id)
        db.commit()


def revoke_all_refresh_tokens(db: Session, user_id: str) -> int:
    """Sign out everywhere: revoke every live refresh token of the user. Returns how many sessions were live."""
    q = db.query(RefreshToken).filter(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
    families = {f for (f,) in q.with_entities(RefreshToken.family_id).distinct()}
    q.update({RefreshToken.revoked_at: utcnow()}, synchronize_session=False)
    db.commit()
    return len(families)


@dataclass
class Ctx:
    user: User
    ws: Workspace
    db: Session
    via: str = "jwt"  # "jwt" = a user's access token, "api_key" = a workspace API key (opk_…)


def ctx_for_token(db: Session, token: str) -> Ctx:
    if token.startswith("opk_"):  # workspace API key
        key = db.query(ApiKey).filter_by(key_hash=hash_api_key(token), revoked_at=None).first()
        if not key:
            raise HTTPException(401, "Invalid API key")
        key.last_used_at = utcnow()
        db.commit()
        ws = db.get(Workspace, key.workspace_id)
        return Ctx(db.get(User, ws.owner_id), ws, db, via="api_key")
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


def require_user_session(action: str):
    """Dependency factory for routes only a signed-in user may call, never a workspace API key.

    `action` completes the 403 message: "Workspace API keys cannot <action>. Sign in ..."."""
    def dep(ctx: Ctx = Depends(current)) -> Ctx:
        if ctx.via != "jwt":
            raise HTTPException(403, f"Workspace API keys cannot {action}. "
                                     "Sign in as a user and call this with your access token.")
        return ctx
    return dep
