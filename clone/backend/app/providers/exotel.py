"""Exotel (India) telephony adapter: REST client for placing calls, reading call details and listing ExoPhones,
plus the per-call URL tokens that guard our webhooks and media socket.

Docs relied on (Dec 2026):
  Auth + regional hosts   https://developer.exotel.com/docs/voice-api/getting-started/authentication
                          https://developer.exotel.com/docs/references/authentication  (rate limit 200/min, retries)
  Connect Voice AI        https://developer.exotel.com/docs/agentstream/connect-voice-ai
                          POST /v1/Accounts/{sid}/Calls/connect  From, CallerId, StreamUrl, StreamType=bidirectional
  Connect to a flow       https://developer.exotel.com/docs/voice-v1/api-reference/connect-to-flow
                          Url=http://my.exotel.com/{sid}/exoml/start_voice/{app_id}
  StatusCallback          https://developer.exotel.com/docs/voice-v1/api-reference/status-callback
  Call details            https://developer.exotel.com/docs/voice-v1/api-reference/call-details
  ExoPhones               https://developer.exotel.com/docs/exophones/api-reference/list-numbers  (v2_beta)

Not confirmed from the docs (verify on a real account): whether `/Calls/connect` needs the `.json` suffix to
answer in JSON (older docs used it, so we send it and also parse an XML <Sid>), the exact array syntax Exotel
accepts for `StatusCallbackEvents` in a urlencoded body (we send `StatusCallbackEvents[]` twice), and the REST
hangup for a live stream leg (we end the call by closing the media socket, which the AgentStream docs say ends
the Voicebot leg).
"""
import hashlib
import hmac
import logging
import random
import re
import time
from urllib.parse import urlencode

import httpx

from .. import config

log = logging.getLogger("exotel")

_transport: httpx.BaseTransport | None = None  # tests inject httpx.MockTransport here
_sleep = time.sleep  # tests replace with a recorder

CALL_SID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
REQUIRED_ENV = ("EXOTEL_SID", "EXOTEL_API_KEY", "EXOTEL_API_TOKEN")


class ExotelError(RuntimeError):
    def __init__(self, status: int | None, message: str):
        super().__init__(f"exotel {status or 'network'}: {message}"[:500])
        self.status, self.message = status, message


# ---------------------------------------------------------------- URL tokens
def call_token(call_id: str, purpose: str) -> str:
    """Exotel does not sign its webhooks, so every URL we hand it carries an HMAC of (purpose, call id) under the
    app secret. 32 hex chars keeps the media URL inside Exotel's 256-char custom-parameter limit."""
    return hmac.new(config.JWT_SECRET.encode(), f"exotel:{purpose}:{call_id}".encode(), hashlib.sha256).hexdigest()[:32]


def verify_call_token(call_id: str, purpose: str, token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(call_token(call_id, purpose).encode(), str(token).encode())


def ws_base() -> str:
    base = config.PUBLIC_BASE_URL.rstrip("/")
    return "wss://" + base[8:] if base.startswith("https://") else "ws://" + base.split("://", 1)[-1]


def media_url(call_id: str) -> str:
    # Exotel forwards query parameters as start.custom_parameters (max 3, 256 chars): one is enough.
    return f"{ws_base()}/v1/telephony/exotel/media/{call_id}?t={call_token(call_id, 'media')}"


def status_callback_url(call_id: str) -> str:
    return f"{config.PUBLIC_BASE_URL.rstrip('/')}/v1/telephony/exotel/status/{call_id}?t={call_token(call_id, 'status')}"


def inbound_url() -> str:
    """What to paste into the Voicebot applet (dynamic URL), minus the secret token."""
    return f"{config.PUBLIC_BASE_URL.rstrip('/')}/v1/telephony/exotel/voicebot?t=<EXOTEL_INBOUND_TOKEN>"


def missing_env() -> list[str]:
    return [k for k in REQUIRED_ENV if not getattr(config, k)]


# ---------------------------------------------------------------- REST client
def _rest_message(r: httpx.Response) -> str:
    try:
        body = r.json()
        return str((body.get("RestException") or {}).get("Message") or body)[:300]
    except ValueError:
        return r.text[:300] or r.reason_phrase


class ExotelClient:
    """Thin REST client. Retries with exponential backoff + jitter, but only where a retry cannot duplicate a
    side effect: idempotent requests on network errors, 429 and 5xx; non-idempotent requests (placing a call)
    only when the request provably never created anything (connection refused / connect timeout, or a 429
    rejection)."""

    def __init__(self, transport: httpx.BaseTransport | None = None):
        missing = missing_env()
        if missing:
            from .telephony import TelephonyConfigError
            raise TelephonyConfigError(f"exotel telephony needs env: {', '.join(missing)}")
        self.sid = config.EXOTEL_SID
        self.host = f"https://{config.EXOTEL_SUBDOMAIN}"
        self.auth = (config.EXOTEL_API_KEY, config.EXOTEL_API_TOKEN)
        self.transport = transport if transport is not None else _transport

    def request(self, method: str, path: str, *, idempotent: bool, **kw) -> httpx.Response:
        url = path if path.startswith("http") else f"{self.host}{path}"
        attempts = max(1, config.EXOTEL_MAX_RETRIES)
        timeout = httpx.Timeout(config.EXOTEL_HTTP_TIMEOUT_S, connect=min(5.0, config.EXOTEL_HTTP_TIMEOUT_S))
        last: ExotelError | None = None
        with httpx.Client(auth=self.auth, timeout=timeout, transport=self.transport,
                          headers={"Accept": "application/json", "User-Agent": "vaanidesk/1"}) as cl:
            for i in range(attempts):
                try:
                    r = cl.request(method, url, **kw)
                except (httpx.ConnectError, httpx.ConnectTimeout) as e:  # nothing reached Exotel
                    last, retry = ExotelError(None, f"{e.__class__.__name__}: {e}"), True
                except httpx.TransportError as e:  # sent, outcome unknown: only safe to repeat if idempotent
                    last, retry = ExotelError(None, f"{e.__class__.__name__}: {e}"), idempotent
                else:
                    if r.status_code < 400:
                        return r
                    last = ExotelError(r.status_code, _rest_message(r))
                    retry = r.status_code == 429 or (idempotent and r.status_code >= 500)
                if not retry or i == attempts - 1:
                    break
                delay = 0.5 * (2 ** i) * (1 + random.random() * 0.1)
                log.warning("exotel %s %s failed (%s); retry %d in %.2fs", method, path, last, i + 1, delay)
                _sleep(delay)
        raise last  # type: ignore[misc]

    # -- endpoints
    def connect(self, form: list[tuple[str, str]]) -> str:
        r = self.request("POST", f"/v1/Accounts/{self.sid}/Calls/connect.json", idempotent=False,
                         content=urlencode(form).encode(),
                         headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            sid = (r.json().get("Call") or {}).get("Sid")
        except ValueError:  # XML answer
            m = re.search(r"<Sid>([^<]+)</Sid>", r.text)
            sid = m.group(1) if m else None
        if not sid or not CALL_SID_RE.match(str(sid)):
            raise ExotelError(r.status_code, f"no call Sid in response: {r.text[:200]}")
        return str(sid)

    def call_details(self, call_sid: str) -> dict:
        if not CALL_SID_RE.match(call_sid or ""):
            raise ValueError("bad CallSid")
        r = self.request("GET", f"/v1/Accounts/{self.sid}/Calls/{call_sid}.json", idempotent=True)
        return r.json().get("Call") or {}

    def incoming_numbers(self) -> list[dict]:
        r = self.request("GET", f"/v2_beta/Accounts/{self.sid}/IncomingPhoneNumbers", idempotent=True)
        return r.json().get("incoming_phone_numbers") or []


# ---------------------------------------------------------------- telephony provider
from .telephony import DialResult, Telephony  # noqa: E402  (telephony imports this module lazily)


class ExotelTelephony(Telephony):
    """Real calls over Exotel. Placing a call only starts it: progress arrives later through the StatusCallback
    webhook and the media WebSocket (see app/live_calls.py and app/media_bridge.py)."""
    name = "exotel"
    realtime = True

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.client = ExotelClient(transport)

    def connect_form(self, to: str, caller_id: str, call_id: str, time_limit_s: int | None) -> list[tuple[str, str]]:
        form = [("From", to), ("CallerId", caller_id), ("CallType", "trans"),
                ("TimeOut", str(config.EXOTEL_RING_TIMEOUT_S)),
                ("StatusCallback", status_callback_url(call_id)),
                ("StatusCallbackEvents[]", "answered"), ("StatusCallbackEvents[]", "terminal"),
                ("StatusCallbackContentType", "application/json"),
                ("CustomField", call_id)]  # echoed to the flow's Voicebot URL and to StatusCallback (max 128)
        if config.EXOTEL_APP_ID:  # "Connect with flow": the flow's Voicebot applet asks our resolver for the socket
            form.append(("Url", f"http://my.exotel.com/{self.client.sid}/exoml/start_voice/{config.EXOTEL_APP_ID}"))
        else:  # "Connect Voice AI": no flow, Exotel opens the bidirectional socket on answer
            form += [("StreamUrl", media_url(call_id)), ("StreamType", "bidirectional")]
        limit = min(time_limit_s or config.EXOTEL_MAX_CALL_S, config.EXOTEL_MAX_CALL_S, 14400)
        form.append(("TimeLimit", str(max(1, int(limit)))))
        if config.EXOTEL_RECORD:
            form.append(("Record", "true"))
        return form

    def dial(self, to: str, from_: str, attempt: int = 1, *, call_id: str | None = None,
             time_limit_s: int | None = None) -> DialResult:
        if not call_id:
            raise ValueError("exotel dial needs the call id (it is part of the callback and media URLs)")
        sid = self.client.connect(self.connect_form(to, from_, call_id, time_limit_s))
        return DialResult("initiated", sid, 0)

    def fetch_call(self, call_sid: str) -> dict:
        return self.client.call_details(call_sid)

    def list_exophones(self) -> list[str]:
        return [n["phone_number"] for n in self.client.incoming_numbers() if n.get("phone_number")]

    def hangup(self, provider_call_id: str) -> bool:
        """Closing the media socket ends the Voicebot leg (AgentStream docs); that is how we hang up."""
        from ..media_bridge import close_session_for_sid
        return close_session_for_sid(provider_call_id)
