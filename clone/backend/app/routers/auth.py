import threading
import time
from collections import deque

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from .. import analytics
from ..config import FREE_CREDITS
from ..db import get_db
from ..models import User, Workspace
from ..security import (Ctx, current, hash_password, issue_refresh_token, make_token, revoke_all_refresh_tokens,
                        require_user_session, revoke_refresh_session, rotate_refresh_token, verify_password)
from ..services import credit, user_out, workspace_out

router = APIRouter(tags=["auth"])


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    business_name: str = Field(min_length=1, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str


class MePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)  # workspace / business name
    owner_name: str | None = Field(default=None, min_length=1, max_length=200)


def _tokens(user: User, refresh_token: str) -> dict:
    return {"access_token": make_token(user.id, "access"), "refresh_token": refresh_token,
            "token_type": "bearer", "user": user_out(user)}


def _new_session(db: Session, user: User) -> dict:
    """Sign-in: a new refresh-token family."""
    rt = issue_refresh_token(db, user.id)
    db.commit()
    return _tokens(user, rt)


def create_account(db: Session, email: str, password: str, name: str, business: str) -> tuple[User, Workspace]:
    user = User(email=email.lower(), password_hash=hash_password(password), name=name)
    db.add(user)
    db.flush()
    ws = Workspace(owner_id=user.id, name=business, settings={})
    db.add(ws)
    db.commit()
    credit(db, ws.id, FREE_CREDITS * 100, "bonus", "Welcome credits")
    return user, ws


@router.post("/auth/signup", status_code=201)
def signup(body: SignupIn, db: Session = Depends(get_db)):
    if db.query(User).filter_by(email=body.email.lower()).first():
        raise HTTPException(409, "An account with this email already exists")
    user, ws = create_account(db, body.email, body.password, body.name.strip(), body.business_name.strip())
    analytics.capture(user.id, "signed_up", {"workspace_id": ws.id})
    return _new_session(db, user)


# Login throttling: sliding window of failed attempts per (client IP, email).
# shortcut: in-process memory, so limits are per worker and reset on restart; move to Redis for multi-worker.
LOGIN_MAX_FAILURES, LOGIN_WINDOW_S = 5, 300.0
_login_failures: dict[tuple[str, str], deque] = {}
_login_lock = threading.Lock()


def _login_key(request: Request, email: str) -> tuple[str, str]:
    return (request.client.host if request.client else "unknown", email.strip().lower())


def _login_blocked(key: tuple[str, str]) -> int:
    """Seconds until the key may try again (0 = allowed)."""
    now = time.monotonic()
    with _login_lock:
        if len(_login_failures) > 10_000:  # bound memory under credential-stuffing spam
            for k in [k for k, q in _login_failures.items() if not q or now - q[-1] > LOGIN_WINDOW_S]:
                del _login_failures[k]
        q = _login_failures.get(key)
        if not q:
            return 0
        while q and now - q[0] > LOGIN_WINDOW_S:
            q.popleft()
        if len(q) >= LOGIN_MAX_FAILURES:
            return max(1, int(LOGIN_WINDOW_S - (now - q[0])) + 1)
        return 0


def _login_failed(key: tuple[str, str]) -> None:
    with _login_lock:
        _login_failures.setdefault(key, deque()).append(time.monotonic())


def _login_ok(key: tuple[str, str]) -> None:
    with _login_lock:
        _login_failures.pop(key, None)


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    key = _login_key(request, body.email)
    wait = _login_blocked(key)
    if wait:
        raise HTTPException(429, "Too many failed sign-in attempts. Try again in a few minutes.",
                            headers={"Retry-After": str(wait)})
    user = db.query(User).filter_by(email=body.email.lower()).first()
    if not user or not verify_password(body.password, user.password_hash):
        _login_failed(key)
        raise HTTPException(401, "Invalid email or password")
    _login_ok(key)
    analytics.capture(user.id, "logged_in")
    return _new_session(db, user)


@router.post("/auth/refresh")
def refresh(body: RefreshIn, db: Session = Depends(get_db)):
    """Rotates: the presented refresh token is spent and the response carries its successor (store it)."""
    user, rt = rotate_refresh_token(db, body.refresh_token)
    return _tokens(user, rt)


@router.post("/auth/logout", status_code=204)
def logout(body: RefreshIn, db: Session = Depends(get_db)):
    """Revokes the presented refresh token's session. Always 204, so it can't be used to probe tokens."""
    revoke_refresh_session(db, body.refresh_token)
    return Response(status_code=204)


@router.post("/auth/logout-all")
def logout_all(ctx: Ctx = Depends(require_user_session("sign users out"))):
    """Revokes every refresh token of the signed-in user (all devices). Access tokens live out their short TTL.
    User access tokens only: a workspace API key gets 403 and nothing is revoked."""
    return {"revoked": revoke_all_refresh_tokens(ctx.db, ctx.user.id)}


@router.get("/me")
@router.get("/accounts/me")
def me(ctx: Ctx = Depends(current)):
    return _me(ctx)


@router.patch("/me")
def patch_me(body: MePatch, ctx: Ctx = Depends(current)):
    if body.name:
        ctx.ws.name = body.name.strip()
    if body.owner_name:
        ctx.user.name = body.owner_name.strip()
    ctx.db.commit()
    return _me(ctx)


def _me(ctx: Ctx) -> dict:
    return {"user": user_out(ctx.user), "workspace": workspace_out(ctx.ws),
            # flat aliases the original UI reads off /accounts/me
            "business_name": ctx.ws.name, "owner_name": ctx.user.name, "shared_line_calling_enabled": True}
