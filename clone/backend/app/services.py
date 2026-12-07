"""Domain logic shared by routers and the background runner: ledger, serializers, call execution."""
import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import threading
import uuid
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

import httpx
from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import config
from .catalog import VOICES_BY_ID
from .db import IS_POSTGRES, SessionLocal
from .events import hub
from .models import (Call, Campaign, Contact, Delivery, Employee, InboundMessage, Lead, PhoneNumber,
                     ScheduledCall, Transaction, Workspace, utcnow)
from .providers.telephony import TelephonyConfigError, get_telephony, telephony_name
from .providers.voice_ai import get_voice_ai
from .security import make_token
from .util import aware, check_outbound_url, inr, iso, row

log = logging.getLogger("services")
IST = ZoneInfo("Asia/Kolkata")

# ---------------------------------------------------------------- ledger
# Balance changes are serialised per workspace by a row lock (SELECT ... FOR UPDATE) on Postgres, which holds across
# workers. SQLite ignores FOR UPDATE, so there (single process) a process-wide lock does the serialising.
_ledger_lock = threading.Lock()


def _ledger_guard():
    return contextlib.nullcontext() if IS_POSTGRES else _ledger_lock


def _apply(db: Session, ws_id: str, delta: int, kind: str, desc: str, *, cap: bool = False,
           ref_id=None, employee_id=None, minutes: float = 0) -> int:
    """Apply a signed paise delta. Debits raise 402 when short unless cap=True (then charge what is left).
    Returns the amount actually applied."""
    with _ledger_guard():
        # Lock first, then check for a replay: a concurrent replay waits here and then sees the committed row.
        # The lock lasts until this transaction ends (the commit below, or the caller's session on 402/replay).
        ws = db.query(Workspace).filter_by(id=ws_id).with_for_update().populate_existing().one()
        if ref_id is not None:  # idempotent replay: the money for this (kind, ref) already moved
            prior = db.query(Transaction).filter_by(workspace_id=ws_id, kind=kind, ref_id=ref_id).first()
            if prior:
                return prior.amount_paise
        if delta < 0 and ws.balance_paise + delta < 0:
            if not cap:
                raise HTTPException(402, "Insufficient credits")
            delta = -ws.balance_paise
        ws.balance_paise += delta
        db.add(Transaction(workspace_id=ws_id, kind=kind, amount_paise=delta, balance_after_paise=ws.balance_paise,
                           description=desc, ref_id=ref_id, employee_id=employee_id, minutes=minutes))
        db.commit()
    hub.publish(ws_id, "credits.updated", {"credits_balance": inr(ws.balance_paise), "delta": inr(delta), "kind": kind})
    return delta


def credit(db, ws_id, paise: int, kind: str, desc: str, **kw) -> int:
    assert paise > 0
    return _apply(db, ws_id, paise, kind, desc, **kw)


def debit(db, ws_id, paise: int, kind: str, desc: str, **kw) -> int:
    assert paise >= 0
    return -_apply(db, ws_id, -paise, kind, desc, **kw) if paise else 0


def rate_paise_per_min(tier: str) -> int:
    return round(config.RATE_PER_MIN.get(tier, config.RATE_PER_MIN["standard"]) * 100)


def call_cost_paise(duration_s: int, tier: str) -> int:
    """Per-second billing, rounded up to the next paisa."""
    return -(-duration_s * rate_paise_per_min(tier) // 60) if duration_s > 0 else 0


# ---------------------------------------------------------------- serializers
def workspace_out(ws: Workspace) -> dict:
    return {"id": ws.id, "name": ws.name, "plan": ws.plan, "credits_balance": inr(ws.balance_paise),
            "created_at": iso(ws.created_at)}


def user_out(u) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "created_at": iso(u.created_at)}


def employee_out(db: Session, e: Employee) -> dict:
    d = row(e, exclude=("config", "lead_webhook", "webhook_slug", "workspace_id"))
    voice = VOICES_BY_ID.get(e.voice_id, {})
    num = db.get(PhoneNumber, e.number_id) if e.number_id else None
    d.update(mode=e.channel, voice_name=voice.get("name"), voice_provider=voice.get("provider", "smallest"),
             number=num.number if num else None, avatar_url=None,
             credit_rate_per_min=config.RATE_PER_MIN.get(e.tier, 5.0),
             lead_webhook_enabled=bool(e.lead_webhook.get("enabled")))
    return d


def recording_url(c: Call) -> str | None:
    if c.status != "completed" or c.duration_s <= 0:
        return None
    sig = make_token(c.id, "rec", ttl=7 * 86400)
    return f"{config.PUBLIC_BASE_URL}/v1/calls/{c.id}/recording.wav?sig={sig}"


def lead_out(l: Lead, employee_name: str | None = None) -> dict:
    d = row(l, exclude=("workspace_id",))
    d.update(contact=l.name, employee_name=employee_name, call_id=l.last_call_id, attempt=l.attempts,
             is_called=l.marked_called_at is not None)
    return d


def call_out(c: Call, employee_name=None, lead: Lead | None = None, detail: bool = False) -> dict:
    d = row(c, exclude=("workspace_id", "cost_paise", "transcript", "provider_trace") if not detail else ("workspace_id", "cost_paise"))
    d.update(employee_name=employee_name, cost_inr=inr(c.cost_paise), credits=inr(c.cost_paise),
             recording_url=recording_url(c), tool_icons=[], billed_minutes=round(c.duration_s / 60, 2))
    d["lead"] = {
        "id": c.lead_id, "phone": c.to_number if c.direction == "outbound" else c.from_number,
        "contact": lead.name if lead else "", "outcome": c.outcome, "captured": c.captured,
        "summary": c.summary, "sentiment": c.sentiment, "source": c.source, "campaign_id": c.campaign_id,
        "attempt": c.attempt, "callback_at": iso(c.callback_at),
        "time_to_call_s": lead.time_to_call_s if lead else None,
        "auto_rescheduled": c.outcome in ("no_answer", "busy", "callback") and c.campaign_id is not None,
    }
    if detail:
        d["tool_events"] = []
    return d


def calls_out(db: Session, calls: list[Call], detail=False) -> list[dict]:
    emp_names = dict(db.query(Employee.id, Employee.name).filter(Employee.id.in_({c.employee_id for c in calls})).all())
    leads = {l.id: l for l in db.query(Lead).filter(Lead.id.in_({c.lead_id for c in calls if c.lead_id})).all()}
    return [call_out(c, emp_names.get(c.employee_id), leads.get(c.lead_id), detail) for c in calls]


def contact_out(c: Contact) -> dict:
    d = row(c, exclude=("workspace_id",))
    d["next_retry_at"] = d["next_attempt_at"]
    return d


def campaign_counts(db: Session, camp_id: str) -> dict:
    by_status = dict(db.query(Contact.status, func.count()).filter_by(campaign_id=camp_id).group_by(Contact.status).all())
    total = sum(by_status.values())
    calls = db.query(func.count(Call.id), func.coalesce(func.sum(Call.cost_paise), 0)).filter(
        Call.campaign_id == camp_id, Call.status == "completed").one()
    connected = db.query(func.count(Call.id)).filter(
        Call.campaign_id == camp_id, Call.outcome.in_(["interested", "callback", "not_interested"])).scalar()
    qualified = db.query(func.count(func.distinct(Call.contact_id))).filter(
        Call.campaign_id == camp_id, Call.outcome == "interested").scalar()
    done = sum(by_status.get(s, 0) for s in ("completed", "exhausted", "failed", "cancelled"))
    return {
        "contacts_total": total, "by_status": by_status, "calls_count": calls[0],
        "spend_inr": inr(calls[1]), "total_cost_inr": inr(calls[1]), "connected": connected,
        "connect_pct": round(100 * connected / calls[0], 1) if calls[0] else 0,
        "qualified_people": qualified, "progress_pct": round(100 * done / total, 1) if total else 0,
        "calling_now": by_status.get("calling", 0),
        "waiting_first_call": by_status.get("pending", 0), "retry_scheduled": by_status.get("retry", 0),
    }


def campaign_out(db: Session, c: Campaign, employee_name=None, counts=True) -> dict:
    d = row(c, exclude=("workspace_id",))
    d.update(employee_name=employee_name, display_status=c.status,
             retry_mode="fixed", retry_gap_days=0, retry_ladder_min=None)
    if counts:
        d.update(campaign_counts(db, c.id))
    return d


def number_out(n: PhoneNumber, emp_name=None) -> dict:
    d = row(n, exclude=("workspace_id",))
    d.update(assigned_employee_name=emp_name, did_number=n.number)
    return d


# ---------------------------------------------------------------- calling hours
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def within_calling_hours(window: str | None, tz: str, days: list | None, now: datetime | None = None) -> bool:
    now = (now or utcnow()).astimezone(ZoneInfo(tz or "Asia/Kolkata"))
    if days and DAYS[now.weekday()] not in days:
        return False
    if not window:
        return True
    start, end = (dtime.fromisoformat(x.strip()) for x in window.split("-"))
    t = now.time()
    return start <= t < end if start <= end else (t >= start or t < end)  # overnight window


def next_callback_at() -> datetime:
    """Callers asking for a callback get one tomorrow at 18:00 IST."""
    tomorrow = (utcnow().astimezone(IST) + timedelta(days=1)).date()
    return datetime.combine(tomorrow, dtime(18, 0), IST).astimezone(ZoneInfo("UTC"))


# ---------------------------------------------------------------- call execution
def create_call(db: Session, *, ws_id: str, emp: Employee, to: str, source: str, name: str = "",
                campaign_id=None, contact_id=None, lead_id=None, attempt=1, pre_call=None,
                direction="outbound", is_web_call=False) -> Call:
    num = db.get(PhoneNumber, emp.number_id) if emp.number_id else None
    call = Call(workspace_id=ws_id, employee_id=emp.id, campaign_id=campaign_id, contact_id=contact_id,
                lead_id=lead_id, to_number=to if direction == "outbound" else (num.number if num else ""),
                from_number=(num.number if num else "+918000000000") if direction == "outbound" else to,
                source=source, attempt=attempt, tier=emp.tier, pre_call={"name": name, **(pre_call or {})},
                direction=direction, is_web_call=is_web_call,
                provider="simulator" if is_web_call else telephony_name())
    db.add(call)
    db.commit()
    return call


def _emit_call(c: Call):
    hub.publish(c.workspace_id, "call.updated", {
        "id": c.id, "status": c.status, "outcome": c.outcome, "employee_id": c.employee_id,
        "campaign_id": c.campaign_id, "contact_id": c.contact_id, "duration_s": c.duration_s,
        "cost_inr": inr(c.cost_paise), "to_number": c.to_number})


def _upsert_lead(db: Session, c: Call) -> Lead:
    lead = db.get(Lead, c.lead_id) if c.lead_id else None
    if lead is None and c.campaign_id:
        lead = db.query(Lead).filter_by(campaign_id=c.campaign_id, phone=c.to_number).first()
    if lead is None:
        lead = Lead(workspace_id=c.workspace_id, employee_id=c.employee_id, campaign_id=c.campaign_id,
                    phone=c.to_number if c.direction == "outbound" else c.from_number,
                    name=c.pre_call.get("name", ""), source=c.source,
                    fields={k: v for k, v in c.pre_call.items() if k != "name"})
        db.add(lead)
        db.flush()
    lead.attempts = (lead.attempts or 0) + 1
    lead.outcome = c.outcome
    lead.last_call_id = c.id
    lead.captured = {**(lead.captured or {}), **(c.captured or {})}
    if c.summary:
        lead.summary, lead.sentiment = c.summary, c.sentiment
    if c.outcome == "interested":
        lead.status, lead.priority = "qualified", "hot"
    elif c.outcome in ("callback", "not_interested"):
        lead.status = "contacted"
        lead.priority = "normal" if c.outcome == "callback" else "low"
    lead.callback_at = c.callback_at
    if lead.time_to_call_s is None and c.started_at:
        lead.time_to_call_s = round((aware(c.started_at) - aware(lead.created_at)).total_seconds(), 1)
    c.lead_id = lead.id
    return lead


async def run_call(call_id: str, business_name: str = "") -> None:
    """Dial, converse, bill, persist and notify. Never raises: failures are recorded on the call."""
    try:
        await _run_call(call_id, business_name)
    except Exception as e:  # keep the worker alive; surface the error on the call row
        log.exception("call %s crashed", call_id)
        with SessionLocal() as db:
            c = db.get(Call, call_id)
            if c and c.status not in ("completed", "failed"):
                c.status, c.error, c.ended_at = "failed", str(e)[:500], utcnow()
                db.commit()
                _after_call(db, c)


async def _run_call(call_id: str, business_name: str) -> None:
    scale = config.SIM_TIME_SCALE
    ai = get_voice_ai()
    try:
        telephony = get_telephony()
    except TelephonyConfigError as e:
        telephony, config_error = None, str(e)
    with SessionLocal() as db:
        c = db.get(Call, call_id)
        emp = db.get(Employee, c.employee_id)
        ws = db.get(Workspace, c.workspace_id)
        dials_out = c.direction == "outbound" and not c.is_web_call
        error = ("insufficient_credits" if ws.balance_paise <= 0
                 else "telephony_misconfigured" if dials_out and telephony is None else None)
        if error:
            if error == "telephony_misconfigured":
                log.error("call %s not placed: %s", call_id, config_error)
            c.status, c.error, c.ended_at = "failed", error, utcnow()
            db.commit()
            _emit_call(c)
            _after_call(db, c)
            return
        c.status, c.started_at = "ringing", utcnow()
        db.commit()
        _emit_call(c)
        live = dials_out and telephony.realtime
    if live:  # real provider: the call continues through webhooks and the media stream (app/live_calls.py)
        from .live_calls import place_live_call
        await asyncio.to_thread(place_live_call, call_id)
        return
    with SessionLocal() as db:
        c = db.get(Call, call_id)
        emp = db.get(Employee, c.employee_id)
        if c.direction == "inbound" or c.is_web_call:
            from types import SimpleNamespace
            res = SimpleNamespace(status="answered", provider_call_id=f"web_{uuid.uuid4().hex[:12]}", ring_s=1)
        else:
            res = telephony.dial(c.to_number, c.from_number, c.attempt)
        c.provider_call_id = res.provider_call_id
        db.commit()
        emp_d = {"name": emp.name, "language": emp.language, "welcome_message": emp.welcome_message,
                 "script": emp.script, "variables": emp.variables, "tier": emp.tier,
                 "voice": VOICES_BY_ID.get(emp.voice_id)}
        # every pre-call column (CSV extras, lead fields) is available to {{placeholders}}
        contact = {**(c.pre_call or {}), "name": (c.pre_call or {}).get("name", ""), "phone": c.to_number}
    await asyncio.sleep(res.ring_s * scale)

    if res.status != "answered":
        with SessionLocal() as db:
            c = db.get(Call, call_id)
            c.status, c.outcome, c.ended_by, c.ended_at = "completed", res.status, "network", utcnow()
            db.commit()
            _after_call(db, c)
        return

    # provider HTTP calls block, so the turn loop runs off the event loop
    conv = await asyncio.to_thread(ai.converse, employee=emp_d, contact=contact, seed=call_id,
                                   business_name=business_name)
    with SessionLocal() as db:
        c = db.get(Call, call_id)
        c.status = "in_progress"
        db.commit()
        _emit_call(c)
        ws = db.get(Workspace, c.workspace_id)
        affordable_s = ws.balance_paise * 60 // rate_paise_per_min(c.tier)
    duration = min(conv.duration_s, affordable_s)
    await asyncio.sleep(duration * scale)

    with SessionLocal() as db:
        c = db.get(Call, call_id)
        c.duration_s = duration
        c.outcome = conv.outcome
        c.ended_by = conv.ended_by if duration == conv.duration_s else "system"
        if duration < conv.duration_s:  # credits ran out mid-call: cut the transcript too
            conv.transcript = [t for t in conv.transcript if t["t"] <= duration]
            c.error = "credits_exhausted"
        c.transcript, c.captured, c.summary, c.sentiment = conv.transcript, conv.captured, conv.summary, conv.sentiment
        c.provider_trace = conv.provider_trace
        if conv.outcome == "callback":
            c.callback_at = next_callback_at()
        cost = call_cost_paise(duration, c.tier)
        c.cost_paise = debit(db, c.workspace_id, cost, "call", f"Call to {c.to_number} ({duration}s)", cap=True,
                             ref_id=c.id, employee_id=c.employee_id, minutes=round(duration / 60, 2))
        c.status, c.ended_at = "completed", utcnow()
        db.commit()
        if c.direction == "inbound" and conv.outcome == "callback":
            db.add(InboundMessage(workspace_id=c.workspace_id, employee_id=c.employee_id, call_id=c.id,
                                  from_number=c.from_number, caller_name=contact["name"],
                                  message="Caller asked the owner to call back."))
            db.commit()
        _after_call(db, c)


RETRYABLE = ("no_answer", "busy", "failed")  # "failed": the provider could not place/complete the call


def _after_call(db: Session, c: Call) -> None:
    """Update lead, campaign contact / scheduled call state, notify and fire deliveries."""
    lead = None
    if c.status == "completed" and c.source not in ("test", "web"):
        lead = _upsert_lead(db, c)
    if c.contact_id:
        ct = db.get(Contact, c.contact_id)
        camp = db.get(Campaign, ct.campaign_id) if ct else None
        if ct and camp:
            ct.last_call_id = c.id
            if c.status == "failed":  # not billed, not an attempt: put back and stop the campaign
                ct.status = "pending"
                if c.error in ("insufficient_credits", "telephony_misconfigured") and camp.status == "running":
                    camp.status, camp.paused_reason = "paused", c.error
                    hub.publish(camp.workspace_id, "campaign.updated", {"id": camp.id, "status": camp.status,
                                                                        "paused_reason": camp.paused_reason})
            else:
                ct.attempts += 1
                ct.last_outcome = c.outcome
                if c.outcome in RETRYABLE and camp.retry_enabled and ct.attempts < camp.max_attempts:
                    ct.status, ct.next_attempt_at = "retry", utcnow() + timedelta(minutes=camp.retry_gap_min)
                elif c.outcome in RETRYABLE:
                    ct.status = "exhausted"
                else:
                    ct.status = "completed"
                    if c.outcome == "callback" and (db.get(Employee, c.employee_id).config or {}).get(
                            "dialer", {}).get("auto_callback", True):
                        db.add(ScheduledCall(workspace_id=c.workspace_id, employee_id=c.employee_id, lead_id=c.lead_id,
                                             campaign_id=camp.id, phone=ct.phone, name=ct.name, vars=ct.vars,
                                             source="callback", run_at=c.callback_at))
            if c.error == "credits_exhausted" and camp.status == "running":
                camp.status, camp.paused_reason = "paused", "insufficient_credits"
    sc = db.query(ScheduledCall).filter_by(call_id=c.id).first()
    if sc:
        sc.last_outcome = c.outcome
        sc.attempts += 1 if c.status == "completed" else 0
        if c.status == "failed":
            sc.status = "failed"
        elif c.outcome in RETRYABLE and sc.attempts < sc.max_attempts:
            sc.status, sc.run_at, sc.call_id = "pending", utcnow() + timedelta(minutes=5 * sc.attempts), None
        else:
            sc.status = "done"
    db.commit()
    _emit_call(c)
    if lead:
        hub.publish(c.workspace_id, "lead.updated", {"id": lead.id, "outcome": lead.outcome, "status": lead.status})
    if c.status == "completed":
        _schedule_deliveries(c.id)


# ---------------------------------------------------------------- webhooks
def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def delivery_payload(db: Session, c: Call, include_transcript: bool) -> dict:
    lead = db.get(Lead, c.lead_id) if c.lead_id else None
    payload = {"event": "call.completed", "event_id": uuid.uuid4().hex, "created_at": iso(utcnow()),
               "call": call_out(c, lead=lead, detail=include_transcript)}
    if lead:
        payload["lead"] = lead_out(lead)
    return payload


async def send_delivery(delivery_id: str, payload: dict) -> dict:
    with SessionLocal() as db:
        d = db.get(Delivery, delivery_id)
        url, secret = d.url, d.secret
    body = json.dumps(payload, default=str).encode()
    headers = {"Content-Type": "application/json", "X-Signature": sign(secret, body),
               "X-Event-Id": payload.get("event_id", ""), "User-Agent": "telecall-clone-webhooks/1"}
    status, err = None, None
    try:
        # re-check at send time: the host may now resolve to a private address (DNS rebinding), or the row
        # may predate the save-time check. getaddrinfo blocks, so run it off the event loop.
        await asyncio.to_thread(check_outbound_url, url)
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as cl:
            r = await cl.post(url, content=body, headers=headers)
            status = r.status_code
            if status >= 300:
                err = r.text[:300]
    except HTTPException as e:
        err = f"blocked: {e.detail}"
    except httpx.HTTPError as e:
        err = str(e)[:300] or e.__class__.__name__
    with SessionLocal() as db:
        d = db.get(Delivery, delivery_id)
        d.last_status_code, d.last_error = status, err
        if err is None:
            d.last_success_at, d.consecutive_failures = utcnow(), 0
        else:
            d.consecutive_failures += 1
        db.commit()
    return {"ok": err is None, "status_code": status, "error": err}


def _schedule_deliveries(call_id: str) -> None:
    with SessionLocal() as db:
        c = db.get(Call, call_id)
        targets = db.query(Delivery).filter_by(employee_id=c.employee_id, enabled=True).all()
        jobs = [(d.id, delivery_payload(db, c, d.include_transcript)) for d in targets
                if not d.outcomes or c.outcome in d.outcomes]
    if not jobs:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    for did, payload in jobs:
        if loop:
            loop.create_task(send_delivery(did, payload))
        elif hub.loop:
            asyncio.run_coroutine_threadsafe(send_delivery(did, payload), hub.loop)


# ---------------------------------------------------------------- instant lead intake
RESERVED_LEAD_KEYS = {"phone", "name", "mobile", "phone_number"}


def intake_lead(db: Session, emp: Employee, payload: dict, source: str = "instant",
                delay_s: float | None = None) -> tuple[Lead, ScheduledCall]:
    """Create a lead from a webhook payload and schedule the instant call. Raises ValueError on bad phone."""
    from .util import normalize_phone
    raw_phone = payload.get("phone") or payload.get("mobile") or payload.get("phone_number")
    phone = normalize_phone(raw_phone)
    name = str(payload.get("name") or "")[:200]
    fields = {k: v for k, v in payload.items() if k not in RESERVED_LEAD_KEYS and isinstance(v, (str, int, float, bool))}
    lead = Lead(workspace_id=emp.workspace_id, employee_id=emp.id, phone=phone, name=name, source=source,
                fields=fields, priority="hot")
    db.add(lead)
    db.flush()
    delay = config.INSTANT_DELAY_S if delay_s is None else delay_s
    sc = ScheduledCall(workspace_id=emp.workspace_id, employee_id=emp.id, lead_id=lead.id, phone=phone, name=name,
                       vars=fields, source=source, run_at=utcnow() + timedelta(seconds=delay),
                       max_attempts=int((emp.config or {}).get("dialer", {}).get("max_attempts", 3)))
    db.add(sc)
    db.commit()
    hub.publish(emp.workspace_id, "lead.updated", {"id": lead.id, "status": lead.status, "source": source})
    return lead, sc
