import threading
import time
from collections import deque
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from .. import analytics, config
from ..config import FREE_CREDITS
from ..db import get_db
from ..models import User, Workspace
from ..security import (Ctx, current, hash_password, issue_refresh_token, make_token, revoke_all_refresh_tokens,
                        require_user_session, revoke_refresh_session, rotate_refresh_token, token_max_age,
                        verify_password)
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
    """API clients send the refresh token in the body; the browser UI omits it and uses the HttpOnly cookie."""
    refresh_token: str | None = Field(default=None, max_length=4096)


class MePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)  # workspace / business name
    owner_name: str | None = Field(default=None, min_length=1, max_length=200)


# ---- token transport. Browser UI (`X-VD-Client: web`): refresh token only in an HttpOnly, SameSite=Strict cookie
# scoped to /v1/auth, access token in the response body (kept in memory). API clients: both tokens in the body.

def _is_web(request: Request) -> bool:
    return request.headers.get(config.CLIENT_HEADER, "").strip().lower() == "web"


def _origin_allowed(origin: str, request: Request) -> bool:
    origin = origin.rstrip("/")
    if origin in config.CORS_ORIGINS:
        return True
    parts = urlsplit(origin)  # same-origin deployment (UI served by the API's host)
    return parts.scheme in ("http", "https") and bool(parts.netloc) and parts.netloc == request.headers.get("host")


def _check_csrf(request: Request) -> None:
    """CSRF for cookie-authenticated calls: the custom header (a cross-site page can't send it without a CORS
    preflight, which only CORS_ORIGINS pass) plus an allowed Origin (or Referer when a browser omits Origin)."""
    if not _is_web(request):
        raise HTTPException(403, f"CSRF check failed: cookie sessions require the {config.CLIENT_HEADER}: web header")
    origin = request.headers.get("origin")
    if not origin and request.headers.get("referer"):
        ref = urlsplit(request.headers["referer"])
        origin = f"{ref.scheme}://{ref.netloc}" if ref.scheme and ref.netloc else None
    if not origin or origin == "null" or not _origin_allowed(origin, request):
        raise HTTPException(403, "CSRF check failed: request origin is not allowed")


def _cookie_kwargs() -> dict:
    return {"path": config.REFRESH_COOKIE_PATH, "secure": config.COOKIE_SECURE, "httponly": True, "samesite": "strict"}


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(config.REFRESH_COOKIE, token, max_age=token_max_age(token), **_cookie_kwargs())


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(config.REFRESH_COOKIE, **_cookie_kwargs())


def _clear_cookie_header() -> dict:
    """Set-Cookie header for an HTTPException (error responses are built by the app's error handler)."""
    r = Response()
    _clear_refresh_cookie(r)
    return {"set-cookie": r.headers["set-cookie"]}


def _tokens(user: User, refresh_token: str, request: Request, response: Response) -> dict:
    out = {"access_token": make_token(user.id, "access"), "token_type": "bearer", "user": user_out(user)}
    if _is_web(request):
        _set_refresh_cookie(response, refresh_token)
    else:
        out["refresh_token"] = refresh_token
    return out


def _new_session(db: Session, user: User, request: Request, response: Response) -> dict:
    """Sign-in: a new refresh-token family (its `sat` starts the absolute session cap)."""
    rt = issue_refresh_token(db, user.id)
    db.commit()
    return _tokens(user, rt, request, response)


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
def signup(body: SignupIn, request: Request, response: Response, db: Session = Depends(get_db)):
    if _is_web(request):
        _check_csrf(request)
    if db.query(User).filter_by(email=body.email.lower()).first():
        raise HTTPException(409, "An account with this email already exists")
    user, ws = create_account(db, body.email, body.password, body.name.strip(), body.business_name.strip())
    analytics.capture(user.id, "signed_up", {"workspace_id": ws.id})
    return _new_session(db, user, request, response)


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
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    if _is_web(request):  # login CSRF: a foreign page must not sign the browser into another account
        _check_csrf(request)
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
    return _new_session(db, user, request, response)


def _presented_token(request: Request, body: RefreshIn | None) -> str | None:
    """The body token (API clients, or a one-time localStorage migration) wins; otherwise the cookie, which is
    only accepted with CSRF proof. Returns None when nothing was presented."""
    if body and body.refresh_token:
        if _is_web(request):
            _check_csrf(request)  # the response will set a cookie
        return body.refresh_token
    cookie = request.cookies.get(config.REFRESH_COOKIE)
    if cookie or _is_web(request):
        _check_csrf(request)
    return cookie


@router.post("/auth/refresh")
def refresh(request: Request, response: Response, body: RefreshIn | None = None, db: Session = Depends(get_db)):
    """Rotates: the presented refresh token is spent and its successor is returned (body) or set (web cookie)."""
    token = _presented_token(request, body)
    if not token:
        raise HTTPException(401, "Missing refresh token", headers=_clear_cookie_header() if _is_web(request) else None)
    try:
        user, rt = rotate_refresh_token(db, token)
    except HTTPException as e:
        if _is_web(request) and e.status_code == 401:  # dead session: drop the cookie too
            e.headers = {**(e.headers or {}), **_clear_cookie_header()}
        raise
    return _tokens(user, rt, request, response)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, body: RefreshIn | None = None, db: Session = Depends(get_db)):
    """Revokes the presented refresh token's session and clears the cookie. 204 for unknown tokens too, so it
    can't be used to probe tokens; 403 only when a cookie session is presented without CSRF proof."""
    token = _presented_token(request, body)
    if token:
        revoke_refresh_session(db, token)
    resp = Response(status_code=204)
    if _is_web(request):
        _clear_refresh_cookie(resp)
    return resp


@router.post("/auth/logout-all")
def logout_all(response: Response, ctx: Ctx = Depends(require_user_session("sign users out"))):
    """Revokes every refresh token of the signed-in user (all devices) and clears this browser's cookie. Access
    tokens live out their short TTL. User access tokens only: a workspace API key gets 403 and nothing is revoked."""
    _clear_refresh_cookie(response)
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
