"""Telephony provider endpoints: Exotel StatusCallback, the Voicebot applet's dynamic-URL resolver (inbound and
flow-based outbound), the bidirectional media WebSocket, and a provider status read for the UI.

Exotel does not sign webhooks (https://developer.exotel.com/docs/references/authentication#webhook-security
recommends HTTPS, source-IP checks, payload validation and CallSid idempotency). So:
  * every per-call URL we give Exotel carries an HMAC token of (purpose, call id)  -> 403 without it;
  * the static inbound URL carries EXOTEL_INBOUND_TOKEN (set by the operator)      -> 403 / 503 when unset;
  * EXOTEL_ALLOWED_IPS (CIDRs) optionally restricts the HTTP webhooks by source IP;
  * payloads are size-capped and validated field by field; events are deduplicated on (CallSid, event type).
"""
import hmac
import ipaddress
import json
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.concurrency import run_in_threadpool

from .. import config, live_calls
from ..media_bridge import MediaBridge
from ..providers import exotel as ex
from ..providers.telephony import telephony_name
from ..security import Ctx, current

log = logging.getLogger("telephony")
router = APIRouter(prefix="/telephony", tags=["telephony"])
MAX_BODY = 64 * 1024
_CALL_ID = re.compile(r"^[0-9a-f]{32}$")


def _client_ip(request: Request) -> str:
    if config.EXOTEL_TRUST_FORWARDED:
        fwd = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if fwd:
            return fwd
    return request.client.host if request.client else ""


def _check_source(request: Request) -> None:
    allowed = [s.strip() for s in config.EXOTEL_ALLOWED_IPS.split(",") if s.strip()]
    if not allowed:
        return
    try:
        ip = ipaddress.ip_address(_client_ip(request))
    except ValueError:
        raise HTTPException(403, "Source not allowed")
    if not any(ip in ipaddress.ip_network(net, strict=False) for net in allowed):
        raise HTTPException(403, "Source not allowed")


async def _payload(request: Request) -> dict:
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(413, "Payload too large")
    ctype = request.headers.get("content-type", "")
    if "json" in ctype:
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            raise HTTPException(422, "Body must be JSON")
    elif raw:  # Exotel's default is multipart/form-data; urlencoded also accepted
        form = await request.form()
        data = {k: v for k, v in form.items() if isinstance(v, str)}
    else:
        data = dict(request.query_params)
    if not isinstance(data, dict):
        raise HTTPException(422, "Body must be an object")
    return data


def _int_field(data: dict, key: str) -> int | None:
    v = data.get(key)
    if v in (None, ""):
        return None
    try:
        n = int(str(v).strip())
    except ValueError:
        raise HTTPException(422, f"{key} must be an integer")
    if not 0 <= n <= 14400:
        raise HTTPException(422, f"{key} out of range")
    return n


@router.post("/exotel/status/{call_id}")
async def exotel_status(call_id: str, request: Request, t: str | None = None):
    _check_source(request)
    if not _CALL_ID.match(call_id) or not ex.verify_call_token(call_id, "status", t):
        raise HTTPException(403, "Invalid callback token")
    data = await _payload(request)
    call_sid = str(data.get("CallSid") or "")
    if not ex.CALL_SID_RE.match(call_sid):
        raise HTTPException(422, "CallSid missing or malformed")
    status = str(data.get("Status") or data.get("CallStatus") or "").strip().lower()
    if status not in live_calls.EXOTEL_STATUSES:
        raise HTTPException(422, "Unknown Status")
    event = str(data.get("EventType") or "").strip().lower()
    if event not in ("", "terminal", "answered", "ringing"):
        raise HTTPException(422, "Unknown EventType")
    if not event:  # default payload (no StatusCallbackEvents) is sent only at the end of the call
        event = "terminal" if status in live_calls.TERMINAL else "answered"
    if event == "terminal" and status not in live_calls.TERMINAL:
        raise HTTPException(422, "terminal event needs a terminal Status")
    duration = _int_field(data, "ConversationDuration")
    keep = {k: data[k] for k in ("CallSid", "Status", "EventType", "ConversationDuration", "Direction", "DateUpdated",
                                 "StartTime", "EndTime", "RecordingUrl") if k in data}
    keep = {k: str(v)[:500] for k, v in keep.items()}
    return await run_in_threadpool(live_calls.record_event, call_id, call_sid, status, event, duration, keep)


@router.api_route("/exotel/voicebot", methods=["GET", "POST"])
async def exotel_voicebot(request: Request, t: str | None = None):
    """Voicebot applet 'dynamic URL': Exotel GETs this and connects to the wss URL we return as {"url": ...}."""
    _check_source(request)
    if not config.EXOTEL_INBOUND_TOKEN:
        raise HTTPException(503, "Inbound calling is not configured (set EXOTEL_INBOUND_TOKEN)")
    if not t or not hmac.compare_digest(t.encode(), config.EXOTEL_INBOUND_TOKEN.encode()):
        raise HTTPException(403, "Invalid token")
    data = {**dict(request.query_params), **(await _payload(request) if request.method == "POST" else {})}
    call_sid = str(data.get("CallSid") or "")
    if not ex.CALL_SID_RE.match(call_sid):
        raise HTTPException(422, "CallSid missing or malformed")
    call_from = str(data.get("CallFrom") or data.get("From") or "")[:32]
    call_to = str(data.get("CallTo") or data.get("To") or "")[:32]
    custom = str(data.get("CustomField") or "")[:128]
    url = await run_in_threadpool(live_calls.resolve_stream, call_sid, call_from, call_to, custom)
    return {"url": url}


@router.websocket("/exotel/media/{call_id}")
async def exotel_media(websocket: WebSocket, call_id: str, t: str = ""):
    ok = bool(_CALL_ID.match(call_id)) and ex.verify_call_token(call_id, "media", t)
    await MediaBridge(websocket, call_id).run(token_ok=ok)


@router.get("/status")
def telephony_status(ctx: Ctx = Depends(current)):
    """Which provider places calls and whether it is fully configured. Never returns secrets."""
    name = telephony_name()
    out = {"provider": name, "realtime": name == "exotel", "configured": True, "missing_env": []}
    if name == "exotel":
        missing = ex.missing_env()
        out.update(configured=not missing, missing_env=missing, subdomain=config.EXOTEL_SUBDOMAIN,
                   mode="flow" if config.EXOTEL_APP_ID else "connect_voice_ai",
                   caller_id_set=bool(config.EXOTEL_CALLER_ID), inbound_enabled=bool(config.EXOTEL_INBOUND_TOKEN),
                   inbound_url=ex.inbound_url(), public_base_url=config.PUBLIC_BASE_URL)
    return out
