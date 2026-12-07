"""Sarvam live readiness (T11): request/response shapes against the current docs, failover per stage, streaming
STT/TTS clients and their wiring into the media bridge (with batch fallback), and the opt-in live check.
All HTTP goes through httpx.MockTransport; WebSockets are fake objects. No real provider is ever called."""
import asyncio
import base64
import io
import json
import struct
import subprocess
import sys
import uuid
import wave
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app import config, media_bridge
from app.providers import sarvam_stream, voice_ai
from app.providers.voice_ai import (CartesiaTTS, FailoverChain, OpenAILLM, OpenAISTT, SarvamLLM, SarvamSTT,
                                    SarvamTTS, VoiceEngine, build_tts_chain)

BACKEND = Path(__file__).resolve().parent.parent


def wav(ms=200, rate=8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(b"\x10\x00" * (rate * ms // 1000))
    return buf.getvalue()


@pytest.fixture
def http(monkeypatch):
    state = SimpleNamespace(requests=[], routes={})

    def dispatch(request):
        state.requests.append(request)
        for prefix, fn in state.routes.items():
            if str(request.url).startswith(prefix):
                return fn(request)
        return httpx.Response(404, json={"error": "no route"})

    monkeypatch.setattr(voice_ai, "_transport", httpx.MockTransport(dispatch))
    return state


def multipart_fields(request) -> dict:
    body = request.content.decode("latin-1")
    out = {}
    for part in body.split("--" + request.headers["content-type"].split("boundary=")[1]):
        if 'name="' in part:
            name = part.split('name="')[1].split('"')[0]
            out[name] = part.split("\r\n\r\n", 1)[1].rsplit("\r\n", 1)[0]
    return out


# ---------------------------------------------------------------- REST shapes (docs.sarvam.ai, Dec 2026)
@pytest.mark.parametrize("language,code", [("Hindi", "hi-IN"), ("Telugu", "te-IN"), ("Tamil", "ta-IN"),
                                           ("Kannada", "kn-IN"), ("Malayalam", "ml-IN"), ("Marathi", "mr-IN"),
                                           ("English", "en-IN"), ("Klingon", "unknown")])
def test_stt_request_matches_the_rest_reference(http, language, code):
    http.routes["https://api.sarvam.ai/speech-to-text"] = lambda r: httpx.Response(
        200, json={"request_id": "r1", "transcript": "नमस्ते", "language_code": "hi-IN"})
    assert SarvamSTT("sk_test").transcribe(wav(), language) == "नमस्ते"
    (req,) = http.requests
    assert req.method == "POST" and req.headers["api-subscription-key"] == "sk_test"
    f = multipart_fields(req)
    assert f["model"] == "saaras:v4" and f["mode"] == "transcribe" and f["language_code"] == code
    assert 'filename="audio.wav"' in req.content.decode("latin-1")


def test_stt_rejects_empty_and_overlong_clips(http):
    with pytest.raises(ValueError):
        SarvamSTT("k").transcribe(b"", "Hindi")
    with pytest.raises(ValueError):
        SarvamSTT("k").transcribe(wav(31_000), "Hindi")
    assert http.requests == []


def test_tts_request_matches_the_rest_reference(http):
    audio = wav(100)
    http.routes["https://api.sarvam.ai/text-to-speech"] = lambda r: httpx.Response(
        200, json={"request_id": "r", "audios": [base64.b64encode(audio).decode()]})
    out = SarvamTTS("sk_test").synthesize("வணக்கம்", "Tamil", {"model": "bulbul:v3", "speaker": "kavya"})
    assert out == audio
    body = json.loads(http.requests[0].content)
    assert body == {"text": "வணக்கம்", "language_code": "ta-IN", "model": "bulbul:v3", "speaker": "kavya",
                    "speech_sample_rate": 8000, "output_audio_codec": "wav"}
    assert http.requests[0].headers["api-subscription-key"] == "sk_test"


def test_tts_drops_speakers_the_model_does_not_have(http):
    http.routes["https://api.sarvam.ai/text-to-speech"] = lambda r: httpx.Response(
        200, json={"audios": [base64.b64encode(wav(50)).decode()]})
    SarvamTTS("k").synthesize("hi", "English", {"model": "bulbul:v3", "speaker": "Kavya"})  # case-sensitive
    SarvamTTS("k").synthesize("hi", "English", {"model": "bulbul:v4-flash", "speaker": "kavya"})  # v3 name
    SarvamTTS("k").synthesize("hi", "English", {"model": "bulbul:v4-flash", "speaker": "simran_en_customer"})
    bodies = [json.loads(r.content) for r in http.requests]
    assert "speaker" not in bodies[0] and "speaker" not in bodies[1]
    assert bodies[2]["speaker"] == "simran_en_customer" and bodies[2]["model"] == "bulbul:v4-flash"


def test_tts_text_is_capped_at_2500_chars(http):
    http.routes["https://api.sarvam.ai/text-to-speech"] = lambda r: httpx.Response(
        200, json={"audios": [base64.b64encode(wav(50)).decode()]})
    SarvamTTS("k").synthesize("अ" * 3000, "Hindi")
    assert len(json.loads(http.requests[0].content)["text"]) == 2500


def test_catalog_speakers_are_valid_bulbul_v3_speakers():
    from app.catalog import SARVAM_SPEAKERS
    assert set(SARVAM_SPEAKERS.values()) <= voice_ai.BULBUL_V3_SPEAKERS


@pytest.mark.parametrize("model,path", [("sarvam-105b-conversations", "/v1/chat/completions"),
                                        ("sarvam-105b", "/v1/chat/completions"),
                                        ("gemma4", "/v2/chat/completions")])
def test_llm_uses_the_documented_endpoint_per_model(http, model, path):
    http.routes["https://api.sarvam.ai/v"] = lambda r: httpx.Response(
        200, json={"id": "c", "object": "chat.completion", "choices": [{"message": {"content": " हाँ जी "}}]})
    out = SarvamLLM("sk_test", model).chat("Be brief.", [{"role": "user", "content": "नमस्ते"}], "Hindi")
    assert out == "हाँ जी"
    req = http.requests[0]
    assert urlsplit(str(req.url)).path == path and req.headers["api-subscription-key"] == "sk_test"
    body = json.loads(req.content)
    assert body["model"] == model and body["messages"][0]["role"] == "system"
    assert "Hindi" in body["messages"][0]["content"] and body["messages"][-1] == {"role": "user", "content": "नमस्ते"}
    if model == "sarvam-105b":  # reasoning is on by default there and would eat the small max_tokens budget
        assert body["reasoning_effort"] is None


def test_llm_empty_answer_fails_over_to_openai(http):
    http.routes["https://api.sarvam.ai/"] = lambda r: httpx.Response(200, json={"choices": [{"message": {"content": ""}}]})
    http.routes["https://api.openai.com/v1/chat/completions"] = lambda r: httpx.Response(
        200, json={"choices": [{"message": {"content": "Sure."}}]})
    chain = FailoverChain("llm", [SarvamLLM("k", "sarvam-105b-conversations"), OpenAILLM("ok", "gpt-4o-mini")], 2)
    reply, trace = chain.call("chat", "s", [{"role": "user", "content": "hi"}], "English")
    assert reply == "Sure." and trace["provider"] == "openai" and trace["failed"][0]["provider"] == "sarvam"
    assert isinstance(trace["latency_ms"], int)


def test_openai_stt_fallback_request_shape(http):
    http.routes["https://api.openai.com/v1/audio/transcriptions"] = lambda r: httpx.Response(200, json={"text": "hello"})
    assert OpenAISTT("ok", "gpt-transcribe").transcribe(wav(), "Telugu") == "hello"
    req = http.requests[0]
    assert req.headers["authorization"] == "Bearer ok"
    f = multipart_fields(req)
    assert f["model"] == "gpt-transcribe" and f["language"] == "te"


def test_tts_chain_fails_over_sarvam_to_cartesia_with_latency(monkeypatch, http):
    monkeypatch.setattr(config, "VOICE_SIMULATOR_FALLBACK", False)
    http.routes["https://api.sarvam.ai/text-to-speech"] = lambda r: httpx.Response(503, json={"error": "busy"})
    http.routes["https://api.cartesia.ai/tts/bytes"] = lambda r: httpx.Response(200, content=wav(50))
    pool = {"tts": {"sarvam": SarvamTTS("k"), "cartesia": CartesiaTTS("c"), "simulator": voice_ai.SimTTS()}}
    monkeypatch.setattr(config, "CARTESIA_VOICE_ID", "voice-123")
    chain = build_tts_chain("standard", {"sarvam_speaker": "priya"}, available=pool)
    audio, trace = chain.call("synthesize", "नमस्ते", "Hindi")
    assert audio[:4] == b"RIFF" and trace["provider"] == "cartesia"
    assert trace["failed"][0]["provider"] == "sarvam" and "503" in trace["failed"][0]["error"]
    cart = json.loads(http.requests[-1].content)
    assert cart["output_format"] == {"container": "wav", "encoding": "pcm_s16le", "sample_rate": 8000}
    assert cart["voice"] == {"mode": "id", "id": "voice-123"} and cart["language"] == "hi"


def test_stt_chain_order_includes_openai_when_keyed(monkeypatch):
    monkeypatch.setattr(config, "SARVAM_API_KEY", "sk")
    monkeypatch.setattr(config, "OPENAI_API_KEY", "ok")
    names = [p.name for p in voice_ai.build_chain("stt", ["sarvam", "openai"]).providers]
    assert names == ["sarvam", "openai", "simulator"]


# ---------------------------------------------------------------- streaming clients (fake websockets)
class FakeWS:
    def __init__(self, incoming):
        self.sent, self.incoming, self.closed = [], list(incoming), False

    async def send(self, msg):
        self.sent.append(json.loads(msg))

    async def recv(self):
        if not self.incoming:
            await asyncio.sleep(3600)
        return self.incoming.pop(0)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self.incoming:
            raise StopAsyncIteration
        return self.incoming.pop(0)

    async def close(self):
        self.closed = True


def fake_connect(ws, seen):
    async def connect(url, additional_headers=None, **kw):
        seen.update(url=url, headers=dict(additional_headers or {}))
        return ws
    return connect


def test_streaming_stt_speaks_the_documented_protocol():
    events = [json.dumps({"event": "session.begin", "request_id": "r"}),
              json.dumps({"event": "vad.speech_start", "utterance_idx": 0}),
              json.dumps({"event": "transcript.partial", "utterance_idx": 0, "text": "नम"}),
              json.dumps({"event": "vad.speech_end", "utterance_idx": 0}),
              json.dumps({"event": "transcript.final", "utterance_idx": 0, "text": "नमस्ते"}),
              json.dumps({"event": "error", "code": "chunk_too_large", "is_fatal": False, "message": "x"})]
    ws, seen = FakeWS(events), {}

    async def go():
        stt = sarvam_stream.SarvamStreamingSTT("sk_test", "Telugu", 8000, connect=fake_connect(ws, seen))
        await stt.start()
        await stt.send(b"\x01\x00" * 160)
        out = [e async for e in stt.events()]
        await stt.close()
        return out

    out = asyncio.run(go())
    u = urlsplit(seen["url"])
    assert f"{u.scheme}://{u.netloc}{u.path}" == "wss://api.sarvam.ai/speech-to-text-realtime/ws"
    q = parse_qs(u.query)
    assert q["language_code"] == ["te-IN"] and q["sample_rate"] == ["8000"] and q["model"] == ["saaras:v4"]
    assert q["encoding"] == ["linear16"] and q["endpointing"] == ["vad"]
    assert seen["headers"]["Api-Subscription-Key"] == "sk_test"
    assert ws.sent[0] == {"event": "audio_input", "audio": base64.b64encode(b"\x01\x00" * 160).decode()}
    assert ws.sent[-1] == {"event": "end"} and ws.closed
    assert [(e.kind, e.text) for e in out] == [("speech_start", ""), ("partial", "नम"), ("speech_end", ""),
                                               ("final", "नमस्ते")]


def test_streaming_stt_raises_on_fatal_errors():
    ws, seen = FakeWS([json.dumps({"event": "error", "code": "invalid_subscription_key", "is_fatal": True,
                                   "message": "bad key", "status_code": 401})]), {}

    async def go():
        stt = sarvam_stream.SarvamStreamingSTT("bad", "Hindi", 8000, connect=fake_connect(ws, seen))
        await stt.start()
        return [e async for e in stt.events()]

    with pytest.raises(sarvam_stream.StreamError) as e:
        asyncio.run(go())
    assert "invalid_subscription_key" in str(e.value)


def test_streaming_tts_speaks_the_documented_protocol():
    pcm = b"\x02\x00" * 800
    events = [json.dumps({"type": "audio", "data": {"content_type": "audio/pcm", "audio": base64.b64encode(pcm[:800]).decode()}}),
              json.dumps({"type": "audio", "data": {"content_type": "audio/pcm", "audio": base64.b64encode(pcm[800:]).decode()}}),
              json.dumps({"type": "event", "data": {"event_type": "final"}})]
    ws, seen = FakeWS(events), {}

    async def go():
        tts = sarvam_stream.SarvamStreamingTTS("sk_test", connect=fake_connect(ws, seen))
        return [c async for c in tts.synthesize("నమస్కారం", "Telugu", {"model": "bulbul:v3", "speaker": "priya"})]

    chunks = asyncio.run(go())
    assert b"".join(chunks) == pcm
    u = urlsplit(seen["url"])
    assert f"{u.scheme}://{u.netloc}{u.path}" == "wss://api.sarvam.ai/text-to-speech/ws"
    assert parse_qs(u.query) == {"model": ["bulbul:v3"], "send_completion_event": ["true"]}
    assert seen["headers"]["Api-Subscription-Key"] == "sk_test"
    assert ws.sent[0] == {"type": "config", "data": {"language_code": "te-IN", "speaker": "priya",
                                                     "speech_sample_rate": 8000, "output_audio_codec": "linear16"}}
    assert ws.sent[1] == {"type": "text", "data": {"text": "నమస్కారం"}} and ws.sent[2] == {"type": "flush"}
    assert ws.closed


def test_streaming_tts_raises_on_error_messages():
    ws = FakeWS([json.dumps({"type": "error", "data": {"message": "bad speaker", "code": 400}})])

    async def go():
        tts = sarvam_stream.SarvamStreamingTTS("k", connect=fake_connect(ws, {}))
        return [c async for c in tts.synthesize("x", "Hindi", {})]

    with pytest.raises(sarvam_stream.StreamError):
        asyncio.run(go())


# ---------------------------------------------------------------- streaming wired into the media bridge
from test_exotel import (FakeLLM, FakeSTT, FakeTTS, INBOUND_TOKEN, drain_until_closed, exo, media,  # noqa: E402,F401
                         recv_until, silence, start_frames, start_inbound_call, tone)


class ScriptedSTTStream:
    """Stands in for SarvamStreamingSTT: emits events when enough audio arrived."""
    name = "sarvam-stream"

    def __init__(self, script):
        self.script, self.received, self.queue = script, 0, asyncio.Queue()

    async def start(self):
        return None

    async def send(self, pcm):
        self.received += len(pcm)
        while self.script and self.received >= self.script[0][0]:
            _, kind, text = self.script.pop(0)
            await self.queue.put(sarvam_stream.SttEvent(kind, text))

    async def events(self):
        while True:
            yield await self.queue.get()

    async def close(self):
        return None


class ScriptedTTSStream:
    name = "sarvam-stream"

    def __init__(self):
        self.texts = []

    async def synthesize(self, text, language, voice):
        self.texts.append(text)
        for _ in range(3):
            yield tone(100)


@pytest.fixture
def stream_engine(monkeypatch):
    stt = FakeSTT()
    eng = VoiceEngine(stt=FailoverChain("stt", [stt], 2), llm=FailoverChain("llm", [FakeLLM()], 2),
                      tts_factory=lambda tier, voice=None: FailoverChain("tts", [FakeTTS()], 2))
    monkeypatch.setattr(media_bridge, "engine_factory", lambda: eng)
    return SimpleNamespace(batch_stt=stt)


def test_bridge_uses_streaming_stt_and_tts_when_available(monkeypatch, client, auth, employee, exo, stream_engine):
    # 0.3 s of audio -> speech_start (caller talks over the greeting), 1.6 s -> final transcript
    stt_stream = ScriptedSTTStream([(4800, "speech_start", ""), (16000, "speech_end", ""),
                                    (25600, "final", "हाँ, मुझे इसमें रुचि है")])
    tts_stream = ScriptedTTSStream()
    monkeypatch.setattr(media_bridge, "stt_stream_factory", lambda lang, rate: stt_stream)
    monkeypatch.setattr(media_bridge, "tts_stream_factory", lambda tier, voice: tts_stream)
    sid, path, cid, _ = start_inbound_call(client, auth, employee, exo)
    with client.websocket_connect(path) as ws:
        for f in start_frames(sid, "MZs"):
            ws.send_json(f)
        greet = recv_until(ws, lambda m: m["event"] == "mark")
        assert sum(m["event"] == "media" for m in greet) >= 1
        for f in media("MZs", tone(1600) + silence(400)):
            ws.send_json(f)
        msgs = recv_until(ws, lambda m: m["event"] == "mark")
        assert {"event": "clear", "stream_sid": "MZs"} in msgs  # server VAD speech_start during the greeting
        ws.send_json({"event": "stop", "stream_sid": "MZs", "stop": {"call_sid": sid, "reason": "callended"}})
        drain_until_closed(ws)
    assert stream_engine.batch_stt.clips == []  # the batch STT was never needed
    assert tts_stream.texts[0] and len(tts_stream.texts) == 2  # greeting + reply both streamed
    from test_exotel import call_row
    from conftest import wait_for
    c = wait_for(lambda: (r := call_row(cid)).transcript and len(r.transcript) >= 3 and r)
    assert [t["role"] for t in c.transcript[:3]] == ["assistant", "user", "assistant"]
    assert c.transcript[1]["content"] == "हाँ, मुझे इसमें रुचि है"
    providers = {(t["stage"], t["provider"]) for t in c.provider_trace}
    assert ("stt", "sarvam-stream") in providers and ("tts", "sarvam-stream") in providers
    assert ("llm", "fake-llm") in providers
    assert all(isinstance(t["latency_ms"], int) for t in c.provider_trace)


def test_bridge_falls_back_to_batch_when_streaming_fails(monkeypatch, client, auth, employee, exo, stream_engine):
    class Broken:
        name = "sarvam-stream"

        async def start(self):
            raise sarvam_stream.StreamError("handshake 403")

        async def synthesize(self, text, language, voice):
            raise sarvam_stream.StreamError("tts socket refused")
            yield b""  # pragma: no cover

    monkeypatch.setattr(media_bridge, "stt_stream_factory", lambda lang, rate: Broken())
    monkeypatch.setattr(media_bridge, "tts_stream_factory", lambda tier, voice: Broken())
    sid, path, cid, _ = start_inbound_call(client, auth, employee, exo)
    with client.websocket_connect(path) as ws:
        for f in start_frames(sid, "MZf"):
            ws.send_json(f)
        greet = recv_until(ws, lambda m: m["event"] == "mark")
        ws.send_json({"event": "mark", "stream_sid": "MZf", "mark": greet[-1]["mark"]})
        for f in media("MZf", tone(600) + silence(1000)):
            ws.send_json(f)
        recv_until(ws, lambda m: m["event"] == "mark")
        ws.send_json({"event": "stop", "stream_sid": "MZf", "stop": {"call_sid": sid, "reason": "callended"}})
        drain_until_closed(ws)
    assert len(stream_engine.batch_stt.clips) == 1  # energy VAD + REST STT took over
    from test_exotel import call_row
    from conftest import wait_for
    c = wait_for(lambda: (r := call_row(cid)).provider_trace and len(r.transcript) >= 3 and r)
    tts = [t for t in c.provider_trace if t["stage"] == "tts"]
    assert tts[0]["provider"] == "fake-tts" and tts[0]["failed"][0]["provider"] == "sarvam-stream"
    stt = [t for t in c.provider_trace if t["stage"] == "stt"]
    assert any(f["provider"] == "sarvam-stream" for t in stt for f in t["failed"]) or \
        any(t.get("note") == "stream unavailable" for t in c.provider_trace)


def test_default_stream_factories_need_a_sarvam_key(monkeypatch):
    monkeypatch.setattr(config, "SARVAM_API_KEY", "")
    assert media_bridge.stt_stream_factory("Hindi", 8000) is None
    assert media_bridge.tts_stream_factory("standard", None) is None
    monkeypatch.setattr(config, "SARVAM_API_KEY", "sk")
    monkeypatch.setattr(config, "SARVAM_STREAMING", True)
    assert isinstance(media_bridge.stt_stream_factory("Hindi", 8000), sarvam_stream.SarvamStreamingSTT)
    assert isinstance(media_bridge.tts_stream_factory("standard", None), sarvam_stream.SarvamStreamingTTS)
    assert media_bridge.tts_stream_factory("premium", None) is None  # premium prefers Cartesia: batch chain
    monkeypatch.setattr(config, "SARVAM_STREAMING", False)
    assert media_bridge.stt_stream_factory("Hindi", 8000) is None


# ---------------------------------------------------------------- live check script (manual, opt-in)
def test_live_check_is_a_no_op_without_a_key():
    env = {"PATH": "/usr/bin:/bin", "JWT_SECRET": "x", "DATABASE_URL": "sqlite:////tmp/live-check-" + uuid.uuid4().hex}
    r = subprocess.run([sys.executable, str(BACKEND / "scripts" / "live_check.py")], env=env, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "SARVAM_API_KEY is not set" in r.stdout


def test_live_check_round_trip_with_mocked_http(http, capsys):
    sys.path.insert(0, str(BACKEND / "scripts"))
    import live_check
    http.routes["https://api.sarvam.ai/text-to-speech"] = lambda r: httpx.Response(
        200, json={"audios": [base64.b64encode(wav(300)).decode()]})
    http.routes["https://api.sarvam.ai/speech-to-text"] = lambda r: httpx.Response(200, json={"transcript": "नमस्ते"})
    http.routes["https://api.sarvam.ai/v1/chat/completions"] = lambda r: httpx.Response(
        200, json={"choices": [{"message": {"content": "नमस्ते!"}}]})
    assert live_check.run("sk_test", "Hindi") == 0
    out = capsys.readouterr().out
    for stage in ("TTS", "STT", "LLM"):
        assert stage in out
    assert "ms" in out and len(http.requests) == 3
