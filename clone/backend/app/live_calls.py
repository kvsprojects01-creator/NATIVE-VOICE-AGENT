"""Lifecycle of real (realtime-provider) calls: placing them, Exotel webhook events, inbound routing, finalising
(billing exactly once) and reconciling calls whose callback never arrived.

Simulated calls finish inside services._run_call. A live call instead moves through:
  queued -> ringing (dial accepted by Exotel) -> in_progress (answered callback / media stream) -> completed
and is finalised when the terminal StatusCallback has arrived *and* the media bridge (if one ran) has saved the
transcript. Billing uses Exotel's ConversationDuration, falls back to the bridge's own measurement, and goes
through the idempotent ledger keyed on the call id, behind a conditional UPDATE that only one finaliser can win.

Status mapping (Exotel -> call): queued/ringing -> ringing; in-progress/answered -> in_progress;
completed -> completed (+ outcome from the conversation); busy -> completed/busy; no-answer, canceled ->
completed/no_answer; failed -> completed/failed (an attempt, retried like busy within the campaign's limits).
"""
import logging
import re
import threading
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from . import config
from .db import SessionLocal
from .models import Call, Employee, InboundMessage, PhoneNumber, ProviderEvent, Workspace, utcnow
from .providers import exotel as ex
from .providers.telephony import TelephonyConfigError, get_telephony, telephony_name
from .util import aware, normalize_phone

log = logging.getLogger("live_calls")

OPEN = ("queued", "ringing", "in_progress")
EXOTEL_STATUSES = {"queued", "ringing", "in-progress", "answered", "completed", "failed", "busy", "no-answer",
                   "canceled"}
TERMINAL = {"completed", "failed", "busy", "no-answer", "canceled"}
NETWORK_OUTCOME = {"busy": "busy", "no-answer": "no_answer", "canceled": "no_answer", "failed": "failed"}
_inbound_lock = threading.Lock()  # shortcut: per-process; a multi-worker deployment needs a DB unique key


def exotel_number(e164: str) -> str:
    """+91XXXXXXXXXX -> 0XXXXXXXXXX, the ExoPhone format the Exotel docs use for CallerId."""
    return "0" + e164[3:] if e164.startswith("+91") and len(e164) == 13 else e164


# ---------------------------------------------------------------- outbound
def place_live_call(call_id: str) -> None:
    """Ask the provider to dial. Never raises: a failure ends the call (no charge) and is recorded on it."""
    from .services import rate_paise_per_min
    with SessionLocal() as db:
        c = db.get(Call, call_id)
        emp = db.get(Employee, c.employee_id)
        ws = db.get(Workspace, c.workspace_id)
        num = db.get(PhoneNumber, emp.number_id) if emp and emp.number_id else None
        caller_id = exotel_number(num.number) if num and num.status != "released" else config.EXOTEL_CALLER_ID
        affordable_s = ws.balance_paise * 60 // rate_paise_per_min(c.tier)
        to, attempt = c.to_number, c.attempt
    try:
        if not caller_id:
            raise ex.ExotelError(None, "no caller id: bind an ExoPhone to the employee or set EXOTEL_CALLER_ID")
        res = get_telephony().dial(to, caller_id, attempt, call_id=call_id, time_limit_s=affordable_s)
    except TelephonyConfigError as e:
        log.error("call %s: %s", call_id, e)
        end_unconnected(call_id, "telephony_misconfigured", status="failed")
        return
    except Exception as e:  # ExotelError, network, bad response: the call never started
        log.warning("call %s: dial failed: %s", call_id, e)
        end_unconnected(call_id, f"dial_error: {e}"[:500])
        return
    with SessionLocal() as db:
        c = db.get(Call, call_id)
        if not c.provider_call_id:  # an early callback may already have stored it
            c.provider_call_id = res.provider_call_id
        db.commit()


def end_unconnected(call_id: str, error: str, status: str = "completed") -> bool:
    """End a call that never connected: no charge. status=failed is for configuration problems (the contact goes
    back to the queue and the campaign pauses); completed/failed outcome counts as an attempt."""
    from .services import _after_call
    with SessionLocal() as db:
        if not _claim(db, call_id):
            return False
        c = db.get(Call, call_id)
        db.refresh(c)
        c.status, c.outcome = status, None if status == "failed" else "failed"
        c.error, c.ended_by, c.duration_s, c.cost_paise = error, "system", 0, 0
        db.commit()
        _after_call(db, c)
    return True


def _claim(db, call_id: str) -> bool:
    """Atomically claim an open call for finalisation (stamps ended_at); only one caller (callback, bridge,
    reconciler) wins. The status flips to final later, in the same commit as the outcome and the charge, so
    readers never see a 'completed' call without them."""
    n = db.query(Call).filter(Call.id == call_id, Call.status.in_(OPEN), Call.ended_at.is_(None)).update(
        {"ended_at": utcnow()}, synchronize_session=False)
    db.commit()
    return n == 1


# ---------------------------------------------------------------- webhook events
def record_event(call_id: str, call_sid: str, status: str, event_type: str, duration_s: int | None,
                 payload: dict) -> dict:
    """Validated StatusCallback -> state change. Raises HTTPException for a call that isn't ours."""
    from .services import _emit_call
    with SessionLocal() as db:
        c = db.get(Call, call_id)
        if c is None or c.provider != "exotel":
            raise HTTPException(404, "Unknown call")
        if c.provider_call_id and c.provider_call_id != call_sid:
            raise HTTPException(409, "CallSid does not match this call")
        if not c.provider_call_id:
            c.provider_call_id = call_sid
        db.add(ProviderEvent(provider="exotel", call_sid=call_sid, event_type=event_type, call_id=call_id,
                             status=status, duration_s=duration_s, payload=payload))
        try:
            db.commit()
        except IntegrityError:  # same CallSid + event delivered again
            db.rollback()
            return {"ok": True, "duplicate": True}
        if event_type == "answered" and c.status in ("queued", "ringing"):
            c.status = "in_progress"
            db.commit()
            _emit_call(c)
    if event_type == "terminal":
        finalize_if_ready(call_id)
    return {"ok": True, "duplicate": False}


_session_lock = threading.Lock()  # orders "bridge ended" against "terminal event arrived" (single process)


def end_session(call_id: str) -> bool:
    """Called by the media bridge after it saved the transcript: drop the session, then finalise if the terminal
    event is already in. Under the same lock as finalize_if_ready's check, so one of the two always finalises."""
    from .media_bridge import live_sessions
    with _session_lock:
        live_sessions.pop(call_id, None)
        ready = _terminal_event(call_id)
    return finalize(call_id, *ready) if ready else False


def _terminal_event(call_id: str) -> tuple[str, int | None] | None:
    with SessionLocal() as db:
        ev = (db.query(ProviderEvent).filter_by(call_id=call_id, provider="exotel", event_type="terminal")
              .order_by(ProviderEvent.created_at).first())
        return (ev.status, ev.duration_s) if ev else None


def finalize_if_ready(call_id: str, force: bool = False) -> bool:
    """Finalise once the terminal event is in and no media bridge is still writing the transcript."""
    from .media_bridge import live_sessions
    with _session_lock:
        if call_id in live_sessions and not force:
            return False  # the bridge finalises through end_session() when its socket closes
        ready = _terminal_event(call_id)
    return finalize(call_id, *ready) if ready else False


def classify_outcome(transcript: list) -> str:
    """shortcut: keyword heuristic over the caller's turns (no extra LLM call). Unclear => not_interested so no
    automatic callback is booked on a guess."""
    said = " ".join(t.get("content", "") for t in transcript or [] if t.get("role") == "user").lower()
    if not said.strip():
        return "no_answer"
    neg = ("not interested", "no thanks", "don't need", "do not need", "नहीं", "ज़रूरत नहीं", "వద్దు", "வேண்டாம்",
           "ಬೇಡ", "വേണ്ട", "नको")
    later = ("call later", "call me later", "busy", "tomorrow", "व्यस्त", "बाद में", "बिजी", "బిజీ", "రేపు", "பிஸி",
             "நாளை", "ಬ್ಯುಸಿ", "ನಾಳೆ", "തിരക്ക", "നാളെ", "उद्या")
    yes = ("interested", "yes", "tell me more", "sure", "हाँ", "हां", "रुचि", "ఆసక్తి", "అవును", "ஆர்வம்", "ஆமாம்",
           "ಆಸಕ್ತಿ", "ಹೌದು", "താല്പര്യ", "അതെ", "रस", "हो")
    if any(k in said for k in neg):
        return "not_interested"
    if any(k in said for k in later):
        return "callback"
    if any(k in said for k in yes):
        return "interested"
    return "not_interested"


def finalize(call_id: str, exotel_status: str, duration_s: int | None, error: str | None = None) -> bool:
    from .providers.voice_ai import SUMMARY
    from .services import _after_call, call_cost_paise, debit, next_callback_at, rate_paise_per_min
    with SessionLocal() as db:
        if not _claim(db, call_id):
            return False
        c = db.get(Call, call_id)
        db.refresh(c)
        ws = db.get(Workspace, c.workspace_id)
        if exotel_status == "completed":
            dur = duration_s if duration_s is not None else c.duration_s
            talked = any(t.get("role") == "user" for t in c.transcript or [])
            if (dur or 0) <= 0 and not talked:
                c.outcome, c.ended_by, dur = "no_answer", "network", 0
            else:
                c.outcome = c.outcome or classify_outcome(c.transcript)
                c.ended_by = c.ended_by or "caller"
        else:
            c.outcome, c.ended_by, dur = NETWORK_OUTCOME.get(exotel_status, "failed"), "network", 0
        affordable_s = ws.balance_paise * 60 // rate_paise_per_min(c.tier)
        if (dur or 0) > affordable_s:
            c.error = c.error or "credits_exhausted"
        c.duration_s = int(min(dur or 0, 14400))
        if c.outcome in SUMMARY and not c.summary:
            c.summary = SUMMARY[c.outcome]
            c.sentiment = {"interested": "positive", "callback": "neutral", "not_interested": "negative"}[c.outcome]
        if c.outcome == "callback":
            c.callback_at = next_callback_at()
        if error:
            c.error = error[:500]
        cost = call_cost_paise(c.duration_s, c.tier)
        c.cost_paise = debit(db, c.workspace_id, cost, "call", f"Call to {c.to_number} ({c.duration_s}s)", cap=True,
                             ref_id=c.id, employee_id=c.employee_id, minutes=round(c.duration_s / 60, 2))
        c.status = "completed"
        db.commit()
        if c.direction == "inbound" and c.outcome == "callback":
            db.add(InboundMessage(workspace_id=c.workspace_id, employee_id=c.employee_id, call_id=c.id,
                                  from_number=c.from_number, caller_name=(c.pre_call or {}).get("name", ""),
                                  message="Caller asked the owner to call back."))
            db.commit()
        _after_call(db, c)
    return True


# ---------------------------------------------------------------- inbound / flow resolver
def resolve_stream(call_sid: str, call_from: str, call_to: str, custom_field: str) -> str:
    """Voicebot applet dynamic URL: return the wss URL for this call. Outbound calls placed through a flow are
    matched by CustomField (our call id) + CallSid; anything else is an inbound call routed by the dialled
    ExoPhone to the employee bound to it."""
    from .services import _emit_call, create_call
    with _inbound_lock, SessionLocal() as db:
        if custom_field and re.fullmatch(r"[0-9a-f]{32}", custom_field):
            c = db.get(Call, custom_field)
            if c and c.provider == "exotel" and c.direction == "outbound" and c.status in OPEN \
                    and c.provider_call_id in (None, call_sid):
                c.provider_call_id = call_sid
                db.commit()
                return ex.media_url(c.id)
        seen = db.query(Call).filter_by(provider="exotel", provider_call_id=call_sid).first()
        if seen:  # Exotel retried the GET
            if seen.status not in OPEN:
                raise HTTPException(410, "Call already ended")
            return ex.media_url(seen.id)
        try:
            dialled = normalize_phone(call_to)
        except ValueError:
            raise HTTPException(404, "No number to route")
        num = db.query(PhoneNumber).filter(PhoneNumber.number == dialled, PhoneNumber.status != "released").first()
        emp = db.get(Employee, num.assigned_employee_id) if num and num.assigned_employee_id else None
        if not emp or emp.status == "archived":
            raise HTTPException(404, "Number is not bound to an employee")
        ws = db.get(Workspace, num.workspace_id)
        if ws.balance_paise <= 0:
            raise HTTPException(402, "Insufficient credits")
        try:
            caller = normalize_phone(call_from)
        except ValueError:
            caller = "unknown"
        c = create_call(db, ws_id=ws.id, emp=emp, to=caller, source="inbound", direction="inbound")
        c.to_number, c.provider, c.provider_call_id = num.number, "exotel", call_sid
        c.status, c.started_at = "ringing", utcnow()
        db.commit()
        _emit_call(c)
        return ex.media_url(c.id)


# ---------------------------------------------------------------- reconciliation
def reconcile_stale() -> int:
    """Finalise live calls whose terminal callback never arrived (Exotel warns callbacks can be lost) by asking
    the Call Details API, and calls whose callback came but whose bridge never closed. Returns how many."""
    if telephony_name() != "exotel":
        return 0
    done = 0
    with SessionLocal() as db:
        stuck = [cid for (cid,) in db.query(ProviderEvent.call_id).join(Call, Call.id == ProviderEvent.call_id).filter(
            ProviderEvent.event_type == "terminal", ProviderEvent.created_at < utcnow() - timedelta(seconds=60),
            Call.status.in_(OPEN))]
        cutoff = utcnow() - timedelta(seconds=config.EXOTEL_MAX_CALL_S + 900)
        stale = [(c.id, c.provider_call_id) for c in db.query(Call).filter(
            Call.provider == "exotel", Call.status.in_(OPEN), Call.is_web_call.is_(False)).all()
            if aware(c.started_at or c.created_at) < cutoff and c.id not in stuck]
    for cid in stuck:
        done += finalize_if_ready(cid, force=True)
    if not stale:
        return done
    try:
        tel = get_telephony()
    except TelephonyConfigError:
        return done
    for cid, sid in stale:
        try:
            details = tel.fetch_call(sid) if sid else None
        except Exception as e:
            log.warning("reconcile %s: call details failed: %s", cid, e)
            details = None
        if details is None:
            done += finalize(cid, "failed", 0, error="stale: no status callback and no call details")
            continue
        status = str(details.get("Status") or "").lower()
        if status in TERMINAL:
            try:
                dur = max(0, min(int(details.get("Duration") or 0), 14400))
            except (TypeError, ValueError):
                dur = 0
            done += finalize(cid, status, dur)
    return done
