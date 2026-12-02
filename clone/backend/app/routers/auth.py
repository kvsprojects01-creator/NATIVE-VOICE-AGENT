from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from .. import analytics
from ..config import FREE_CREDITS
from ..db import get_db
from ..models import User, Workspace
from ..security import Ctx, current, decode_token, hash_password, make_token, verify_password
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


def _tokens(user: User) -> dict:
    return {"access_token": make_token(user.id, "access"), "refresh_token": make_token(user.id, "refresh"),
            "token_type": "bearer", "user": user_out(user)}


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
    return _tokens(user)


@router.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.query(User).filter_by(email=body.email.lower()).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    analytics.capture(user.id, "logged_in")
    return _tokens(user)


@router.post("/auth/refresh")
def refresh(body: RefreshIn, db: Session = Depends(get_db)):
    claims = decode_token(body.refresh_token, "refresh")
    user = db.get(User, claims["sub"])
    if not user:
        raise HTTPException(401, "User not found")
    return _tokens(user)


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
