"""Exotel telephony (T10): REST client, status callbacks, inbound routing and the media-stream bridge.
All Exotel HTTP is served by httpx.MockTransport; media frames are fake JSON frames over the TestClient socket."""
import base64
import io
import json
import math
import struct
import uuid
import wave
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from starlette.websockets import WebSocketDisconnect

from app import config, media_bridge
from app.db import SessionLocal
from app.models import Call, Employee, PhoneNumber, Transaction, Workspace, utcnow
from app.providers import audio, exotel as ex
from app.providers.telephony import SimulatorTelephony, TelephonyConfigError, get_telephony
from app.providers.voice_ai import FailoverChain, VoiceEngine
from conftest import signup, wait_for

SID = "acme1"
CALLER_ID = "08047112233"
BASE = "https://vd.example.com"
INBOUND_TOKEN = "inbound-secret-0123456789"


# ---------------------------------------------------------------- fixtures
@pytest.fixture
def exo(monkeypatch):
    """Switch the app to Exotel with fake credentials and a mock Exotel API."""
    env = {"TELEPHONY_PROVIDER": "exotel", "EXOTEL_SID": SID, "EXOTEL_API_KEY": "key-1", "EXOTEL_API_TOKEN": "tok-1",
           "EXOTEL_SUBDOMAIN": "api.in.exotel.com", "EXOTEL_CALLER_ID": CALLER_ID, "EXOTEL_APP_ID": "",
           "PUBLIC_BASE_URL": BASE, "EXOTEL_INBOUND_TOKEN": INBOUND_TOKEN, "EXOTEL_ALLOWED_IPS": ""}
    for k, v in env.items():
        monkeypatch.setattr(config, k, v)
    state = SimpleNamespace(requests=[], sleeps=[], counter=0)

    def connect_ok(request):
        state.counter += 1
        state.last_sid = "exo" + uuid.uuid4().hex  # Exotel CallSids are unique per call
        return httpx.Response(200, json={"Call": {"Sid": state.last_sid, "Status": "in-progress"}})

    state.handler = connect_ok

    def dispatch(request):
        state.requests.append(request)
        return state.handler(request)

    monkeypatch.setattr(ex, "_transport", httpx.MockTransport(dispatch))
    monkeypatch.setattr(ex, "_sleep", state.sleeps.append)
    return state


def form(request) -> dict:
    return parse_qs(request.content.decode())


def balance(ws_id: str) -> int:
    with SessionLocal() as db:
        return db.get(Workspace, ws_id).balance_paise


def ws_id_of(client, headers) -> str:
    return client.get("/v1/me", headers=headers).json()["workspace"]["id"]


def call_row(call_id: str) -> Call:
    with SessionLocal() as db:
        c = db.get(Call, call_id)
        db.expunge(c)
        return c


def place_outbound(client, auth, employee, exo) -> Call:
    r = client.post(f"/v1/employees/{employee['id']}/outbound-test-call", headers=auth,
                    json={"to_number": "9876543210"})
    assert r.status_code == 201, r.text
    cid = r.json()["call_id"]
    return wait_for(lambda: (c := call_row(cid)).provider_call_id and c)


def status_url(call_id: str) -> str:
    return f"/v1/telephony/exotel/status/{call_id}?t={ex.call_token(call_id, 'status')}"


# ---------------------------------------------------------------- REST client
def test_default_provider_is_the_simulator():
    assert isinstance(get_telephony(), SimulatorTelephony)


def test_missing_credentials_is_a_config_error(monkeypatch, exo):
    monkeypatch.setattr(config, "EXOTEL_API_TOKEN", "")
    with pytest.raises(TelephonyConfigError) as e:
        get_telephony()
    assert "EXOTEL_API_TOKEN" in str(e.value)


def test_connect_voice_ai_request_shape(exo):
    cid = "c" * 32
    res = ex.ExotelTelephony().dial("+919876543210", CALLER_ID, call_id=cid, time_limit_s=120)
    assert res.status == "initiated" and res.provider_call_id == exo.last_sid
    (req,) = exo.requests
    assert req.method == "POST"
    assert str(req.url) == f"https://api.in.exotel.com/v1/Accounts/{SID}/Calls/connect.json"
    assert req.headers["authorization"] == "Basic " + base64.b64encode(b"key-1:tok-1").decode()
    f = form(req)
    assert f["From"] == ["+919876543210"] and f["CallerId"] == [CALLER_ID]
    assert f["StreamType"] == ["bidirectional"]
    stream = urlsplit(f["StreamUrl"][0])
    assert stream.scheme == "wss" and stream.netloc == "vd.example.com"
    assert stream.path == f"/v1/telephony/exotel/media/{cid}"
    assert parse_qs(stream.query)["t"] == [ex.call_token(cid, "media")]
    assert f["StatusCallback"] == [f"{BASE}/v1/telephony/exotel/status/{cid}?t={ex.call_token(cid, 'status')}"]
    assert sorted(f["StatusCallbackEvents[]"]) == ["answered", "terminal"]
    assert f["StatusCallbackContentType"] == ["application/json"]
    assert f["CustomField"] == [cid] and f["TimeLimit"] == ["120"] and f["CallType"] == ["trans"]
    assert "Url" not in f


def test_flow_mode_points_the_call_at_the_exotel_app(monkeypatch, exo):
    monkeypatch.setattr(config, "EXOTEL_APP_ID", "556677")
    ex.ExotelTelephony().dial("+919876543210", CALLER_ID, call_id="d" * 32)
    f = form(exo.requests[0])
    assert f["Url"] == [f"http://my.exotel.com/{SID}/exoml/start_voice/556677"]
    assert "StreamUrl" not in f and f["CustomField"] == ["d" * 32]


def test_connect_is_not_retried_after_a_server_error(exo):
    exo.handler = lambda r: httpx.Response(503, json={"RestException": {"Status": 503, "Message": "down"}})
    with pytest.raises(ex.ExotelError) as e:
        ex.ExotelTelephony().dial("+919876543210", CALLER_ID, call_id="e" * 32)
    assert e.value.status == 503 and "down" in str(e.value)
    assert len(exo.requests) == 1  # POST /Calls/connect is not idempotent: a retry could ring the customer twice


@pytest.mark.parametrize("first", ["connect_error", "rate_limited"])
def test_connect_retries_only_when_the_call_was_never_created(exo, first):
    seen = []

    def handler(request):
        seen.append(1)
        if len(seen) == 1:
            if first == "connect_error":
                raise httpx.ConnectError("refused", request=request)
            return httpx.Response(429, json={"RestException": {"Status": 429, "Message": "slow down"}})
        return httpx.Response(200, json={"Call": {"Sid": "retrysid0000000000000000000000001"}})

    exo.handler = handler
    res = ex.ExotelTelephony().dial("+919876543210", CALLER_ID, call_id="f" * 32)
    assert res.provider_call_id == "retrysid0000000000000000000000001"
    assert len(exo.requests) == 2 and len(exo.sleeps) == 1


def test_idempotent_reads_retry_with_exponential_backoff(exo):
    exo.handler = lambda r: httpx.Response(500, text="boom")
    with pytest.raises(ex.ExotelError):
        ex.ExotelTelephony().fetch_call("abc123def456")
    assert len(exo.requests) == config.EXOTEL_MAX_RETRIES
    assert exo.sleeps == sorted(exo.sleeps) and exo.sleeps[1] >= 2 * exo.sleeps[0] * 0.9
    assert str(exo.requests[0].url).endswith(f"/v1/Accounts/{SID}/Calls/abc123def456.json")


def test_fetch_call_recovers_after_a_timeout(exo):
    n = []

    def handler(request):
        n.append(1)
        if len(n) == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={"Call": {"Sid": "abc123def456", "Status": "completed", "Duration": "42"}})

    exo.handler = handler
    assert ex.ExotelTelephony().fetch_call("abc123def456")["Status"] == "completed"


def test_list_exophones_reads_the_v2_beta_api(exo):
    exo.handler = lambda r: httpx.Response(200, json={"incoming_phone_numbers": [
        {"sid": "011X1", "phone_number": "+918047112233", "capabilities": {"voice": True}}]})
    nums = ex.ExotelTelephony().list_exophones()
    assert nums == ["+918047112233"]
    assert str(exo.requests[0].url) == f"https://api.in.exotel.com/v2_beta/Accounts/{SID}/IncomingPhoneNumbers"


def test_call_tokens_are_per_call_and_per_purpose():
    a, b = ex.call_token("a" * 32, "status"), ex.call_token("b" * 32, "status")
    assert a != b and ex.call_token("a" * 32, "media") != a
    assert ex.verify_call_token("a" * 32, "status", a) and not ex.verify_call_token("a" * 32, "status", b)
    assert not ex.verify_call_token("a" * 32, "status", None)


# ---------------------------------------------------------------- outbound lifecycle + status callbacks
def test_outbound_call_is_placed_and_billed_once_on_the_terminal_callback(client, auth, employee, exo):
    ws = ws_id_of(client, auth)
    before = balance(ws)
    c = place_outbound(client, auth, employee, exo)
    assert c.status == "ringing" and c.provider == "exotel"
    assert form(exo.requests[-1])["From"] == ["+919876543210"]
    assert balance(ws) == before  # nothing is charged until Exotel reports the call's duration

    r = client.post(status_url(c.id), json={"CallSid": c.provider_call_id, "Status": "in-progress",
                                            "EventType": "answered"})
    assert r.status_code == 200 and call_row(c.id).status == "in_progress"

    terminal = {"CallSid": c.provider_call_id, "Status": "completed", "EventType": "terminal",
                "ConversationDuration": 60, "Direction": "outbound-api", "CustomField": c.id}
    assert client.post(status_url(c.id), json=terminal).status_code == 200
    done = call_row(c.id)
    assert done.status == "completed" and done.duration_s == 60 and done.cost_paise == 500
    assert balance(ws) == before - 500

    dup = client.post(status_url(c.id), json=terminal)  # Exotel retries / duplicate deliveries
    assert dup.status_code == 200 and dup.json()["duplicate"] is True
    assert balance(ws) == before - 500
    with SessionLocal() as db:
        assert db.query(Transaction).filter_by(ref_id=c.id, kind="call").count() == 1


def test_busy_and_no_answer_map_to_network_outcomes_without_charge(client, auth, employee, exo):
    ws = ws_id_of(client, auth)
    before = balance(ws)
    c = place_outbound(client, auth, employee, exo)
    r = client.post(status_url(c.id), data={"CallSid": c.provider_call_id, "Status": "busy",
                                            "ConversationDuration": "0"})  # form-encoded (Exotel's default)
    assert r.status_code == 200
    done = call_row(c.id)
    assert (done.status, done.outcome, done.ended_by, done.cost_paise) == ("completed", "busy", "network", 0)
    assert balance(ws) == before


def test_status_callback_rejects_untrusted_input(client, auth, employee, exo):
    c = place_outbound(client, auth, employee, exo)
    good = {"CallSid": c.provider_call_id, "Status": "completed", "ConversationDuration": 5}
    assert client.post(f"/v1/telephony/exotel/status/{c.id}?t=forged", json=good).status_code == 403
    assert client.post(f"/v1/telephony/exotel/status/{c.id}", json=good).status_code == 403
    other = "0" * 32
    assert client.post(status_url(other), json=good).status_code == 404
    assert client.post(status_url(c.id), json={**good, "CallSid": "someoneelse0000000000"}).status_code == 409
    assert client.post(status_url(c.id), json={**good, "CallSid": "bad sid!"}).status_code == 422
    assert client.post(status_url(c.id), json={**good, "Status": "exploded"}).status_code == 422
    assert client.post(status_url(c.id), json={**good, "ConversationDuration": -4}).status_code == 422
    assert client.post(status_url(c.id), json={**good, "ConversationDuration": 10 ** 9}).status_code == 422
    assert client.post(status_url(c.id), content=b"x" * 70_000,
                       headers={"content-type": "application/json"}).status_code == 413
    assert call_row(c.id).status == "ringing"  # none of that touched the call


def test_ip_allowlist_applies_to_webhooks_when_configured(monkeypatch, client, auth, employee, exo):
    c = place_outbound(client, auth, employee, exo)
    monkeypatch.setattr(config, "EXOTEL_ALLOWED_IPS", "203.0.113.0/24")
    body = {"CallSid": c.provider_call_id, "Status": "completed", "ConversationDuration": 1}
    assert client.post(status_url(c.id), json=body).status_code == 403  # TestClient's peer is "testclient"


def test_dial_errors_end_the_call_cleanly_without_charge(client, auth, employee, exo):
    ws = ws_id_of(client, auth)
    before = balance(ws)
    exo.handler = lambda r: httpx.Response(400, json={"RestException": {"Status": 400, "Message": "bad To"}})
    r = client.post(f"/v1/employees/{employee['id']}/outbound-test-call", headers=auth,
                    json={"to_number": "9876543211"})
    cid = r.json()["call_id"]
    done = wait_for(lambda: (c := call_row(cid)).status == "completed" and c)
    assert done.outcome == "failed" and done.error.startswith("dial_error") and "bad To" in done.error
    assert done.cost_paise == 0 and balance(ws) == before


def test_misconfigured_exotel_fails_the_call_and_says_why(monkeypatch, client, auth, employee, exo):
    monkeypatch.setattr(config, "EXOTEL_SID", "")
    r = client.post(f"/v1/employees/{employee['id']}/outbound-test-call", headers=auth,
                    json={"to_number": "9876543212"})
    cid = r.json()["call_id"]
    done = wait_for(lambda: (c := call_row(cid)).status == "failed" and c)
    assert done.error == "telephony_misconfigured"
    assert exo.requests == []


def test_recover_leaves_live_exotel_calls_to_their_callbacks(client, auth, employee, exo):
    from app.runner import recover
    c = place_outbound(client, auth, employee, exo)
    recover()
    assert call_row(c.id).status == "ringing"


def test_reconcile_finalizes_calls_whose_callback_never_came(monkeypatch, client, auth, employee, exo):
    from app import live_calls
    c = place_outbound(client, auth, employee, exo)
    with SessionLocal() as db:
        row = db.get(Call, c.id)
        row.started_at = utcnow() - timedelta(hours=3)
        db.commit()
    exo.handler = lambda r: httpx.Response(200, json={"Call": {"Sid": c.provider_call_id, "Status": "completed",
                                                               "Duration": "30"}})
    assert live_calls.reconcile_stale() >= 1
    done = call_row(c.id)
    assert done.status == "completed" and done.duration_s == 30 and done.cost_paise == 250


# ---------------------------------------------------------------- inbound routing
def bind_number(ws_id: str, emp_id: str, number: str) -> None:
    with SessionLocal() as db:
        n = PhoneNumber(workspace_id=ws_id, number=number, label="ExoPhone", kind="exophone", monthly_fee=0)
        db.add(n)
        db.flush()
        n.assigned_employee_id = emp_id
        db.get(Employee, emp_id).number_id = n.id
        db.commit()


def inbound(client, **params):
    q = {"t": INBOUND_TOKEN, **params}
    return client.get("/v1/telephony/exotel/voicebot", params=q)


def unique_number() -> str:
    return "+9180" + str(uuid.uuid4().int)[:8]


def test_inbound_call_routes_to_the_employee_bound_to_the_exophone(client, auth, employee, exo):
    ws = ws_id_of(client, auth)
    num = unique_number()
    bind_number(ws, employee["id"], num)
    sid = "in" + uuid.uuid4().hex
    r = inbound(client, CallSid=sid, CallFrom="09876543210", CallTo="0" + num[3:], Direction="incoming")
    assert r.status_code == 200, r.text
    url = urlsplit(r.json()["url"])
    assert url.scheme == "wss" and url.netloc == "vd.example.com"
    cid = url.path.rsplit("/", 1)[1]
    assert parse_qs(url.query)["t"] == [ex.call_token(cid, "media")]
    c = call_row(cid)
    assert (c.direction, c.source, c.employee_id, c.from_number, c.to_number, c.provider_call_id, c.provider) == (
        "inbound", "inbound", employee["id"], "+919876543210", num, sid, "exotel")
    again = inbound(client, CallSid=sid, CallFrom="09876543210", CallTo="0" + num[3:])
    assert again.json()["url"] == r.json()["url"]  # Exotel retried the GET: same call, not a second one
    with SessionLocal() as db:
        assert db.query(Call).filter_by(provider_call_id=sid).count() == 1


def test_inbound_resolver_requires_its_token_and_a_bound_number(monkeypatch, client, exo):
    sid = "in" + uuid.uuid4().hex
    assert client.get("/v1/telephony/exotel/voicebot",
                      params={"t": "nope", "CallSid": sid, "CallTo": "08099999999"}).status_code == 403
    assert inbound(client, CallSid=sid, CallFrom="09876543210", CallTo="08011112222").status_code == 404
    assert inbound(client, CallSid="bad sid", CallTo="08011112222").status_code == 422
    monkeypatch.setattr(config, "EXOTEL_INBOUND_TOKEN", "")
    assert inbound(client, CallSid=sid, CallTo="08011112222").status_code == 503


def test_flow_mode_outbound_resolves_by_custom_field(monkeypatch, client, auth, employee, exo):
    monkeypatch.setattr(config, "EXOTEL_APP_ID", "556677")
    c = place_outbound(client, auth, employee, exo)
    r = inbound(client, CallSid=c.provider_call_id, CallFrom="09876543210", CallTo=CALLER_ID, CustomField=c.id)
    assert r.status_code == 200
    assert urlsplit(r.json()["url"]).path == f"/v1/telephony/exotel/media/{c.id}"


def test_telephony_status_reports_provider_without_secrets(client, auth, exo):
    s = client.get("/v1/telephony/status", headers=auth).json()
    assert s["provider"] == "exotel" and s["configured"] is True and s["missing_env"] == []
    assert INBOUND_TOKEN not in json.dumps(s) and "tok-1" not in json.dumps(s)
    assert s["inbound_url"].startswith(f"{BASE}/v1/telephony/exotel/voicebot")
    assert client.get("/v1/telephony/status").status_code == 401


# ---------------------------------------------------------------- media stream bridge
def tone(ms: int, rate: int = 8000, amp: int = 8000) -> bytes:
    n = rate * ms // 1000
    return struct.pack(f"<{n}h", *(int(amp * math.sin(2 * math.pi * 440 * i / rate)) for i in range(n)))


def silence(ms: int, rate: int = 8000) -> bytes:
    return b"\x00\x00" * (rate * ms // 1000)


class FakeSTT:
    name = "fake-stt"

    def __init__(self):
        self.clips = []

    def transcribe(self, audio_bytes, language, reference_text=""):
        self.clips.append(audio_bytes)
        return "हाँ, मुझे इसमें रुचि है"


class FakeLLM:
    name = "fake-llm"

    def chat(self, system, messages, language, hint=None):
        return "बहुत बढ़िया, मैं आपको डिटेल्स भेजता हूँ।"


class FakeTTS:
    name = "fake-tts"

    def synthesize(self, text, language, voice=None):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
            w.writeframes(tone(250))
        return buf.getvalue()


@pytest.fixture
def fake_engine(monkeypatch):
    stt = FakeSTT()
    eng = VoiceEngine(stt=FailoverChain("stt", [stt], 2), llm=FailoverChain("llm", [FakeLLM()], 2),
                      tts_factory=lambda tier, voice=None: FailoverChain("tts", [FakeTTS()], 2))
    monkeypatch.setattr(media_bridge, "engine_factory", lambda: eng)
    return SimpleNamespace(engine=eng, stt=stt)


def media(stream_sid: str, pcm: bytes, chunk: int = 3200):
    for i in range(0, len(pcm), chunk):
        yield {"event": "media", "stream_sid": stream_sid,
               "media": {"chunk": i // chunk, "timestamp": str(i // 16), "payload": base64.b64encode(pcm[i:i + chunk]).decode()}}


def recv_until(ws, pred, limit=200):
    seen = []
    for _ in range(limit):
        m = ws.receive_json()
        seen.append(m)
        if pred(m):
            return seen
    raise AssertionError(f"no matching frame in {seen[-5:]}")


def drain_until_closed(ws, limit=500):
    for _ in range(limit):
        try:
            ws.receive_json()
        except WebSocketDisconnect:
            return
    raise AssertionError("socket never closed")


def start_inbound_call(client, auth, employee, exo):
    ws_id = ws_id_of(client, auth)
    num = unique_number()
    bind_number(ws_id, employee["id"], num)
    sid = "in" + uuid.uuid4().hex
    url = urlsplit(inbound(client, CallSid=sid, CallFrom="09876543210", CallTo="0" + num[3:]).json()["url"])
    return sid, f"{url.path}?{url.query}", url.path.rsplit("/", 1)[1], ws_id


def start_frames(sid, stream_sid="MZstream1", encoding="raw"):
    return [{"event": "connected"},
            {"event": "start", "sequence_number": 1, "stream_sid": stream_sid,
             "start": {"stream_sid": stream_sid, "call_sid": sid, "account_sid": SID, "from": "+919876543210",
                       "to": "+918047112233", "custom_parameters": {},
                       "media_format": {"encoding": encoding, "sample_rate": "8000", "bit_rate": "128"}}}]


def test_media_stream_runs_a_turn_through_stt_llm_tts(client, auth, employee, exo, fake_engine):
    sid, path, cid, ws_id = start_inbound_call(client, auth, employee, exo)
    with client.websocket_connect(path) as ws:
        for f in start_frames(sid):
            ws.send_json(f)
        greet = recv_until(ws, lambda m: m["event"] == "mark")
        frames = [m for m in greet if m["event"] == "media"]
        assert frames and all(m["stream_sid"] == "MZstream1" for m in frames)
        for m in frames:
            raw = base64.b64decode(m["media"]["payload"])
            assert len(raw) % 320 == 0 and 3200 <= len(raw) <= 100_000
        ws.send_json({"event": "mark", "stream_sid": "MZstream1", "mark": greet[-1]["mark"]})  # greeting played

        for f in media("MZstream1", tone(600) + silence(1000)):
            ws.send_json(f)
        reply = recv_until(ws, lambda m: m["event"] == "mark")
        assert any(m["event"] == "media" for m in reply)
        ws.send_json({"event": "stop", "stream_sid": "MZstream1",
                      "stop": {"call_sid": sid, "account_sid": SID, "reason": "callended"}})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()

    assert len(fake_engine.stt.clips) == 1 and fake_engine.stt.clips[0][:4] == b"RIFF"
    c = wait_for(lambda: (r := call_row(cid)).transcript and len(r.transcript) >= 3 and r)
    roles = [t["role"] for t in c.transcript]
    assert roles[:3] == ["assistant", "user", "assistant"]
    assert c.transcript[1]["content"] == "हाँ, मुझे इसमें रुचि है"
    assert all("latency_ms" in t for t in c.transcript)
    stages = {(t["stage"], t["provider"]) for t in c.provider_trace}
    assert {("stt", "fake-stt"), ("llm", "fake-llm"), ("tts", "fake-tts")} <= stages
    assert c.ended_by == "caller" and c.outcome == "interested"

    before = balance(ws_id)
    r = client.post(status_url(cid), json={"CallSid": sid, "Status": "completed", "ConversationDuration": 12})
    assert r.status_code == 200
    done = wait_for(lambda: (d := call_row(cid)).status == "completed" and d)
    assert done.duration_s == 12 and done.cost_paise == 100
    assert balance(ws_id) == before - 100


def test_caller_speech_while_the_bot_talks_sends_clear(client, auth, employee, exo, fake_engine):
    sid, path, cid, _ = start_inbound_call(client, auth, employee, exo)
    with client.websocket_connect(path) as ws:
        for f in start_frames(sid, "MZbarge"):
            ws.send_json(f)
        recv_until(ws, lambda m: m["event"] == "mark")  # greeting queued at Exotel, no mark echoed yet => playing
        for f in media("MZbarge", tone(400)):
            ws.send_json(f)
        msgs = recv_until(ws, lambda m: m["event"] == "clear")
        assert msgs[-1] == {"event": "clear", "stream_sid": "MZbarge"}
        ws.send_json({"event": "stop", "stream_sid": "MZbarge", "stop": {"call_sid": sid, "reason": "callended"}})
        drain_until_closed(ws)
    c = wait_for(lambda: (r := call_row(cid)).transcript and r)
    assert c.transcript[0].get("interrupted") is True


def test_media_stream_accepts_mulaw_frames(client, auth, employee, exo, fake_engine):
    sid, path, cid, _ = start_inbound_call(client, auth, employee, exo)
    with client.websocket_connect(path) as ws:
        for f in start_frames(sid, "MZulaw", encoding="audio/x-mulaw"):
            ws.send_json(f)
        greet = recv_until(ws, lambda m: m["event"] == "mark")
        ws.send_json({"event": "mark", "stream_sid": "MZulaw", "mark": greet[-1]["mark"]})
        speech = audio.ulaw_encode(tone(600) + silence(1000))
        for f in media("MZulaw", speech, chunk=1600):
            ws.send_json(f)
        reply = recv_until(ws, lambda m: m["event"] == "mark")
        # replies go back in the stream's own encoding: 1 byte per sample, 100 ms = 800 bytes minimum per frame
        assert all(len(base64.b64decode(m["media"]["payload"])) % 160 == 0 for m in reply if m["event"] == "media")
        ws.send_json({"event": "stop", "stream_sid": "MZulaw", "stop": {"call_sid": sid, "reason": "callended"}})
        drain_until_closed(ws)
    assert len(fake_engine.stt.clips) == 1


def test_media_socket_rejects_a_bad_token(client, auth, employee, exo):
    sid, path, cid, _ = start_inbound_call(client, auth, employee, exo)
    with client.websocket_connect(f"/v1/telephony/exotel/media/{cid}?t=forged") as ws:
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
    assert e.value.code == 4401


def test_media_socket_rejects_a_mismatched_call_sid(client, auth, employee, exo, fake_engine):
    sid, path, cid, _ = start_inbound_call(client, auth, employee, exo)
    with client.websocket_connect(path) as ws:
        ws.send_json({"event": "connected"})
        ws.send_json(start_frames("someoneelse000000000")[1])
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
    assert e.value.code == 4403


def test_failing_providers_degrade_and_are_traced(monkeypatch, client, auth, employee, exo):
    class Boom:
        name = "boom"

        def synthesize(self, *a, **k):
            raise RuntimeError("tts exploded")

    monkeypatch.setattr(config, "VOICE_SIMULATOR_FALLBACK", False)
    eng = VoiceEngine(stt=FailoverChain("stt", [FakeSTT()], 2), llm=FailoverChain("llm", [FakeLLM()], 2),
                      tts_factory=lambda tier, voice=None: FailoverChain("tts", [Boom()], 2))
    monkeypatch.setattr(media_bridge, "engine_factory", lambda: eng)
    sid, path, cid, _ = start_inbound_call(client, auth, employee, exo)
    with client.websocket_connect(path) as ws:
        for f in start_frames(sid, "MZerr"):
            ws.send_json(f)
        recv_until(ws, lambda m: m["event"] == "mark")  # greeting degraded to the simulator; the call goes on
        ws.send_json({"event": "stop", "stream_sid": "MZerr", "stop": {"call_sid": sid, "reason": "callended"}})
        drain_until_closed(ws)
    c = wait_for(lambda: (r := call_row(cid)).provider_trace and r)
    tts = [t for t in c.provider_trace if t["stage"] == "tts"]
    assert tts and tts[0]["provider"] == "simulator(degraded)" and "tts exploded" in tts[0]["failed"][0]["error"]


def test_unexpected_bridge_errors_close_the_stream_and_are_recorded(monkeypatch, client, auth, employee, exo):
    def broken_tts(tier, voice=None):
        raise RuntimeError("tts factory exploded")

    eng = VoiceEngine(stt=FailoverChain("stt", [FakeSTT()], 2), llm=FailoverChain("llm", [FakeLLM()], 2),
                      tts_factory=broken_tts)
    monkeypatch.setattr(media_bridge, "engine_factory", lambda: eng)
    sid, path, cid, _ = start_inbound_call(client, auth, employee, exo)
    with client.websocket_connect(path) as ws:
        for f in start_frames(sid, "MZcrash"):
            ws.send_json(f)
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
    assert e.value.code == 1011  # closing the socket makes Exotel end the Voicebot leg
    c = wait_for(lambda: (r := call_row(cid)).error and r)
    assert "tts factory exploded" in c.error


def test_malformed_frames_are_ignored(client, auth, employee, exo, fake_engine):
    sid, path, cid, _ = start_inbound_call(client, auth, employee, exo)
    with client.websocket_connect(path) as ws:
        ws.send_text("not json")
        ws.send_json(["not", "an", "object"])
        for f in start_frames(sid, "MZjunk"):
            ws.send_json(f)
        ws.send_json({"event": "media", "stream_sid": "MZjunk", "media": {"payload": "%%%not-base64%%%"}})
        recv_until(ws, lambda m: m["event"] == "mark")
        ws.send_json({"event": "stop", "stream_sid": "MZjunk", "stop": {"call_sid": sid, "reason": "callended"}})
        drain_until_closed(ws)


# ---------------------------------------------------------------- audio helpers
def test_audio_helpers_round_trip_and_chunk_to_exotel_sizes():
    pcm = tone(100)
    back = audio.ulaw_decode(audio.ulaw_encode(pcm))
    assert len(back) == len(pcm)
    assert max(abs(a - b) for a, b in zip(struct.unpack(f"<{len(pcm)//2}h", pcm),
                                          struct.unpack(f"<{len(back)//2}h", back))) < 600
    assert len(audio.resample(pcm, 8000, 16000)) == 2 * len(pcm)
    assert len(audio.resample(pcm, 16000, 8000)) == len(pcm) // 2
    wav = audio.pcm_to_wav(pcm, 8000)
    assert audio.wav_to_pcm(wav) == (pcm, 8000)
    chunks = list(audio.exotel_frames(b"\x01\x00" * 2500, frame_bytes=3200, align=320))
    assert [len(c) for c in chunks] == [3200, 3200]  # 5000 bytes -> last chunk padded to the 3.2 KB minimum
    assert audio.rms(silence(20)) == 0 and audio.rms(tone(20)) > 3000


# ---------------------------------------------------------------- operator binding script
def test_bind_exophone_checks_the_account_and_routes_inbound(client, auth, employee, exo):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    from bind_exophone import bind
    ws = ws_id_of(client, auth)
    num = unique_number()
    exo.handler = lambda r: httpx.Response(200, json={"incoming_phone_numbers": [{"phone_number": num}]})
    with pytest.raises(SystemExit):
        bind(ws, "08000000001", employee["id"])  # not one of the account's ExoPhones
    out = bind(ws, "0" + num[3:], employee["id"])
    assert out["number"] == num and out["employee_id"] == employee["id"]
    other = signup(client)
    with pytest.raises(SystemExit):
        bind(ws_id_of(client, {"Authorization": f"Bearer {other['access_token']}"}), num)  # bound elsewhere
    r = inbound(client, CallSid="in" + uuid.uuid4().hex, CallFrom="09876543210", CallTo="0" + num[3:])
    assert r.status_code == 200
