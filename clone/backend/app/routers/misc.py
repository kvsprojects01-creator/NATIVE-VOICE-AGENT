"""Voices, API keys, inbound inbox, instant queue, scheduled calls, realtime WebSocket and public lead intake."""
import asyncio
import hmac
import logging
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_

from ..catalog import VOICES_BY_ID
from ..db import SessionLocal, get_db
from ..events import hub
from ..models import ApiKey, Call, Employee, InboundMessage, Lead, ScheduledCall, WebhookEvent, utcnow
from ..security import Ctx, current, ctx_for_token, hash_api_key
from ..services import calls_out, intake_lead
from ..util import iso, owned, row
from .employees import map_payload

log = logging.getLogger("misc")
router = APIRouter(tags=["misc"])
public = APIRouter(tags=["lead-intake"])  # mounted both at / and under /v1


# ---------------------------------------------------------------- voices
@router.get("/voices")
def voices(ctx: Ctx = Depends(current)):
    return list(VOICES_BY_ID.values())


# ---------------------------------------------------------------- API keys
def user_session(request: Request, ctx: Ctx = Depends(current)) -> Ctx:
    """Key management needs a signed-in user: an API key must not be able to mint or revoke keys."""
    if request.headers.get("authorization", "")[7:].strip().startswith("opk_"):
        raise HTTPException(403, "API keys cannot manage API keys")
    return ctx


class ApiKeyIn(BaseModel):
    name: str = Field(default="API key", min_length=1, max_length=120)


def _key_out(k: ApiKey) -> dict:
    return row(k, exclude=("workspace_id", "key_hash"))


@router.get("/api-keys")
@router.get("/developer/keys")
def list_keys(ctx: Ctx = Depends(user_session)):
    keys = ctx.db.query(ApiKey).filter_by(workspace_id=ctx.ws.id).order_by(ApiKey.created_at.desc())
    return [_key_out(k) for k in keys]


@router.post("/api-keys", status_code=201)
@router.post("/developer/keys", status_code=201)
def create_key(body: ApiKeyIn, ctx: Ctx = Depends(user_session)):
    raw = "opk_" + secrets.token_urlsafe(32)
    k = ApiKey(workspace_id=ctx.ws.id, name=body.name.strip() or "API key", key_prefix=raw[:12],
               key_hash=hash_api_key(raw))
    ctx.db.add(k)
    ctx.db.commit()
    return {**_key_out(k), "key": raw}  # the only time the raw key is ever returned


@router.delete("/api-keys/{key_id}", status_code=204)
@router.delete("/developer/keys/{key_id}", status_code=204)
@router.post("/api-keys/{key_id}/revoke", status_code=204)
def revoke_key(key_id: str, ctx: Ctx = Depends(user_session)):
    k = owned(ctx.db, ApiKey, key_id, ctx.ws.id)
    if k.revoked_at is None:
        k.revoked_at = utcnow()
        ctx.db.commit()


# ---------------------------------------------------------------- inbound
def _names(ctx: Ctx) -> dict:
    return dict(ctx.db.query(Employee.id, Employee.name).filter_by(workspace_id=ctx.ws.id).all())


@router.get("/inbound/messages")
def inbound_messages(status: str | None = Query(None, pattern="^(open|done|all)?$"),
                     limit: int = Query(200, ge=1, le=1000), ctx: Ctx = Depends(current)):
    q = ctx.db.query(InboundMessage).filter_by(workspace_id=ctx.ws.id)
    if status and status != "all":
        q = q.filter_by(status=status)
    names = _names(ctx)
    return [{**row(m, exclude=("workspace_id",)), "done": m.status == "done", "summary": m.message,
             "employee_name": names.get(m.employee_id)}
            for m in q.order_by(InboundMessage.created_at.desc()).limit(limit)]


@router.post("/inbound/messages/{msg_id}/done")
def inbound_done(msg_id: str, body: dict | None = None, ctx: Ctx = Depends(current)):
    m = owned(ctx.db, InboundMessage, msg_id, ctx.ws.id)
    m.status = "done" if (body or {}).get("done", True) else "open"
    ctx.db.commit()
    return {**row(m, exclude=("workspace_id",)), "done": m.status == "done"}


@router.get("/inbound/missed")
def inbound_missed(limit: int = Query(200, ge=1, le=1000), ctx: Ctx = Depends(current)):
    q = (ctx.db.query(Call).filter(Call.workspace_id == ctx.ws.id, Call.direction == "inbound",
                                   or_(Call.status == "failed", Call.outcome.in_(["no_answer", "busy"])))
         .order_by(Call.created_at.desc()).limit(limit))
    return calls_out(ctx.db, q.all())


# ---------------------------------------------------------------- instant
def _scheduled_out(sc: ScheduledCall, names: dict, leads: dict | None = None) -> dict:
    lead = (leads or {}).get(sc.lead_id)
    return {**row(sc, exclude=("workspace_id",)), "employee_name": names.get(sc.employee_id),
            "lead_status": lead.status if lead else None, "lead_outcome": lead.outcome if lead else None}


@router.get("/instant/queue")
def instant_queue(include_done: bool = False, ctx: Ctx = Depends(current)):
    q = ctx.db.query(ScheduledCall).filter(ScheduledCall.workspace_id == ctx.ws.id, ScheduledCall.source == "instant")
    if not include_done:
        q = q.filter(ScheduledCall.status.in_(["pending", "calling"]))
    items = q.order_by(ScheduledCall.run_at.desc()).limit(500).all()
    leads = {l.id: l for l in ctx.db.query(Lead).filter(Lead.id.in_({s.lead_id for s in items if s.lead_id}))}
    names = _names(ctx)
    return [_scheduled_out(s, names, leads) for s in items]


@router.get("/instant/sources")
def instant_sources(ctx: Ctx = Depends(current)):
    emps = ctx.db.query(Employee).filter(Employee.workspace_id == ctx.ws.id, Employee.webhook_slug.isnot(None),
                                         Employee.status != "archived").all()
    counts = dict(ctx.db.query(WebhookEvent.employee_id, func.count()).filter(
        WebhookEvent.workspace_id == ctx.ws.id, WebhookEvent.status == "accepted").group_by(WebhookEvent.employee_id))
    last = dict(ctx.db.query(WebhookEvent.employee_id, func.max(WebhookEvent.created_at)).filter(
        WebhookEvent.workspace_id == ctx.ws.id).group_by(WebhookEvent.employee_id))
    return [{"employee_id": e.id, "employee_name": e.name, "slug": e.webhook_slug,
             "enabled": bool((e.lead_webhook or {}).get("enabled")),
             "intake_path": f"/lead-intake/{e.webhook_slug}", "leads_received": counts.get(e.id, 0),
             "last_event_at": iso(last.get(e.id))} for e in emps]


# ---------------------------------------------------------------- scheduled calls
@router.get("/scheduled-calls")
def scheduled_calls(status: str | None = None, employee_id: str | None = None, source: str | None = None,
                    limit: int = Query(200, ge=1, le=1000), ctx: Ctx = Depends(current)):
    q = ctx.db.query(ScheduledCall).filter_by(workspace_id=ctx.ws.id)
    if status:
        q = q.filter(ScheduledCall.status.in_(status.split(",")))
    if employee_id:
        q = q.filter_by(employee_id=employee_id)
    if source:
        q = q.filter_by(source=source)
    names = _names(ctx)
    return [_scheduled_out(s, names) for s in q.order_by(ScheduledCall.run_at).limit(limit)]


def _sc(ctx: Ctx, sc_id: str) -> ScheduledCall:
    return owned(ctx.db, ScheduledCall, sc_id, ctx.ws.id)


def _sc_set(ctx: Ctx, sc: ScheduledCall, allowed: tuple, **changes) -> dict:
    if sc.status not in allowed:
        raise HTTPException(409, f"Scheduled call is {sc.status}")
    for k, v in changes.items():
        setattr(sc, k, v)
    ctx.db.commit()
    return _scheduled_out(sc, _names(ctx))


@router.post("/scheduled-calls/{sc_id}/cancel")
def cancel_scheduled(sc_id: str, ctx: Ctx = Depends(current)):
    return _sc_set(ctx, _sc(ctx, sc_id), ("pending",), status="cancelled")


@router.post("/scheduled-calls/{sc_id}/call-now")
def call_now_scheduled(sc_id: str, ctx: Ctx = Depends(current)):
    return _sc_set(ctx, _sc(ctx, sc_id), ("pending",), run_at=utcnow())  # the runner picks it up next tick


@router.post("/scheduled-calls/{sc_id}/retry")
def retry_scheduled(sc_id: str, ctx: Ctx = Depends(current)):
    sc = _sc(ctx, sc_id)
    return _sc_set(ctx, sc, ("failed", "done", "cancelled"), status="pending", run_at=utcnow(), call_id=None,
                   max_attempts=max(sc.max_attempts, sc.attempts + 1))


# ---------------------------------------------------------------- realtime
@router.websocket("/ws")
async def ws_endpoint(websocket: WebSocket, token: str = ""):
    await websocket.accept()  # accept first so the client sees our close code, not a bare 403
    try:
        with SessionLocal() as db:
            ws_id = ctx_for_token(db, token).ws.id if token else None
    except HTTPException:
        ws_id = None
    if not ws_id:
        await websocket.close(code=4401, reason="unauthorized")
        return
    if hub.loop is None or hub.loop.is_closed():
        hub.loop = asyncio.get_running_loop()
    hub.sockets[ws_id].add(websocket)
    try:
        await websocket.send_json({"type": "hello", "data": {"workspace_id": ws_id}})
        while True:
            if await websocket.receive_text() == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        pass
    finally:
        hub.sockets[ws_id].discard(websocket)


# ---------------------------------------------------------------- public lead intake
RATE_LIMIT, RATE_WINDOW_S, MAX_BODY = 60, 60.0, 64 * 1024
_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()


def _rate_limited(slug: str) -> bool:
    """Sliding window per slug; counts every attempt (bad secrets too) so secrets can't be brute-forced.
    shortcut: in-process memory, so limits are per worker and reset on restart; move to Redis for multi-worker."""
    now = time.monotonic()
    with _hits_lock:
        if len(_hits) > 10_000:  # bound memory under random-slug spam
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > RATE_WINDOW_S]:
                del _hits[k]
        q = _hits[slug]
        while q and now - q[0] > RATE_WINDOW_S:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            return True
        q.append(now)
        return False


def _err(status: int, code: str, message: str, request: Request) -> JSONResponse:
    rid = getattr(request.state, "request_id", None)
    return JSONResponse({"error": {"code": code, "message": message, "request_id": rid}}, status,
                        headers={"Retry-After": str(int(RATE_WINDOW_S))} if status == 429 else None)


@public.post("/lead-intake/{slug}", status_code=202)
async def lead_intake(slug: str, request: Request, db=Depends(get_db)):
    if len(slug) > 64 or _rate_limited(slug):
        return _err(429, "rate_limited", "Too many requests for this intake URL", request)
    emp = db.query(Employee).filter_by(webhook_slug=slug).first()
    hook = (emp.lead_webhook or {}) if emp else {}
    if not emp or emp.status == "archived" or not hook.get("enabled") or not hook.get("secret"):
        raise HTTPException(404, "Unknown intake URL")
    given = request.headers.get("x-lead-secret")
    if not given:
        raise HTTPException(401, "Missing X-Lead-Secret header")
    if not hmac.compare_digest(given.encode(), hook["secret"].encode()):
        raise HTTPException(403, "Invalid lead secret")
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(413, "Payload too large")
    try:
        payload = (await request.json()) if raw else None
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        raise HTTPException(422, "Body must be a JSON object")
    payload = map_payload(emp, payload)
    try:
        lead, sc = intake_lead(db, emp, payload, source="instant")
    except ValueError as e:
        db.add(WebhookEvent(workspace_id=emp.workspace_id, employee_id=emp.id, status="rejected",
                            error=str(e)[:300], payload=payload))
        db.commit()
        raise HTTPException(422, str(e))
    db.add(WebhookEvent(workspace_id=emp.workspace_id, employee_id=emp.id, status="accepted", payload=payload,
                        lead_id=lead.id))
    db.commit()
    return {"accepted": True, "lead_id": lead.id, "scheduled_call_id": sc.id, "call_at": iso(sc.run_at)}
