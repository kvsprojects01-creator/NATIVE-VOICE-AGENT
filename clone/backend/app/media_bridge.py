"""Bridge between a telephony media WebSocket (Exotel Voicebot / Connect Voice AI) and the STT -> LLM -> TTS chains.

Protocol (https://developer.exotel.com/docs/agentstream/stream-voicebot-applet, .../websocket-protocol):
  Exotel -> us : connected | start{stream_sid, call_sid, media_format} | media{payload b64} | dtmf | mark | stop
  us -> Exotel : media{stream_sid, media.payload} | mark{name} | clear (drop queued audio = barge-in)
Audio is 16-bit LE mono PCM at the stream's sample rate (8 kHz default), or mu-law when the applet is set to it.
Closing the socket ends the bot leg (Exotel then hangs up or moves to the next applet).

Turn taking: a simple energy VAD on the caller's audio finds utterances (VAD_* settings). Each utterance runs
through STT, the LLM and TTS (each a FailoverChain, so a provider error fails over and is traced); the reply is
sent in Exotel-sized frames followed by a mark. Caller speech while the bot is still talking (audio queued at
Exotel, i.e. a mark not yet echoed back, or a reply still being generated) cancels the reply and sends `clear`.
"""
import asyncio
import base64
import binascii
import json
import logging
import time

from fastapi import WebSocket, WebSocketDisconnect

from . import config
from .catalog import VOICES_BY_ID
from .db import SessionLocal
from .models import Call, Employee, Workspace
from .providers import audio
from .providers.voice_ai import PHRASES, SUMMARY, VoiceEngine, get_voice_ai, render_placeholders

log = logging.getLogger("media_bridge")

engine_factory = get_voice_ai  # tests swap in an engine with fake providers
live_sessions: dict[str, "MediaBridge"] = {}

CLOSE_UNAUTHORIZED, CLOSE_MISMATCH, CLOSE_GONE = 4401, 4403, 4404


def close_session_for_sid(call_sid: str) -> bool:
    for s in list(live_sessions.values()):
        if s.call_sid == call_sid:
            s.request_close("hangup")
            return True
    return False


class MediaBridge:
    def __init__(self, websocket: WebSocket, call_id: str):
        self.ws, self.call_id = websocket, call_id
        self.engine = engine_factory()
        self.call_sid: str | None = None
        self.stream_sid = ""
        self.rate, self.ulaw = 8000, False
        self.t0 = time.monotonic()
        self.transcript: list[dict] = []
        self.trace: list[dict] = []
        self.pending_marks: set[str] = set()
        self.speak_task: asyncio.Task | None = None
        self.send_lock = asyncio.Lock()
        self.fatal: BaseException | None = None
        self._fatal_evt = asyncio.Event()
        self._close_reason: str | None = None
        self.ended_by = "agent"
        self.deadline: float | None = None
        # VAD state
        self._carry = b""
        self._in_utt = False
        self._utt = bytearray()
        self._pending = bytearray()
        self._loud_ms = 0
        self._silence_ms = 0
        self._barged = False

    # ---------------------------------------------------------------- setup
    def _load(self) -> dict | None:
        from .services import rate_paise_per_min
        with SessionLocal() as db:
            c = db.get(Call, self.call_id)
            if c is None:
                return None
            emp = db.get(Employee, c.employee_id)
            ws = db.get(Workspace, c.workspace_id)
            contact = {**(c.pre_call or {}), "name": (c.pre_call or {}).get("name", ""),
                       "phone": c.to_number if c.direction == "outbound" else c.from_number}
            return {"status": c.status, "provider_call_id": c.provider_call_id, "tier": c.tier,
                    "biz": ws.name, "contact": contact,
                    "affordable_s": ws.balance_paise * 60 // rate_paise_per_min(c.tier),
                    "employee": {"name": emp.name, "language": emp.language, "welcome_message": emp.welcome_message,
                                 "script": emp.script, "tier": emp.tier, "voice": VOICES_BY_ID.get(emp.voice_id)}}

    def _prepare(self, info: dict) -> None:
        emp = info["employee"]
        self.lang = emp["language"] if emp["language"] in PHRASES else "English"
        fmt = {"name": info["contact"].get("name") or "", "agent": emp["name"] or "Agent", "biz": info["biz"] or "our team"}
        values = {**fmt, "agent_name": fmt["agent"], "business": fmt["biz"], "business_name": fmt["biz"],
                  **{k: v for k, v in info["contact"].items() if v is not None}}
        self.greeting = (render_placeholders(emp["welcome_message"] or "", values).strip()
                         or PHRASES[self.lang]["greet"].format(**fmt))
        self.system = render_placeholders(emp["script"] or "", values)
        self.tts = self.engine.tts_factory(emp["tier"] or "standard", emp["voice"])
        max_s = min(info["affordable_s"], config.EXOTEL_MAX_CALL_S)
        self.deadline = self.t0 + max(1, max_s)

    # ---------------------------------------------------------------- main loop
    async def run(self, token_ok: bool) -> None:
        await self.ws.accept()
        if not token_ok:
            await self.ws.close(code=CLOSE_UNAUTHORIZED, reason="unauthorized")
            return
        info = await asyncio.to_thread(self._load)
        if info is None or info["status"] not in ("queued", "ringing", "in_progress"):
            await self.ws.close(code=CLOSE_GONE, reason="call not active")
            return
        self.expected_sid = info["provider_call_id"]
        live_sessions[self.call_id] = self
        error = None
        try:
            self._prepare(info)
            await self._loop()
        except Exception as e:  # anything unexpected: end the leg cleanly and record why
            log.exception("media bridge %s crashed", self.call_id)
            error = f"{e.__class__.__name__}: {e}"
        if self.fatal is not None and error is None:
            error = f"{self.fatal.__class__.__name__}: {self.fatal}"
        await self._finish(error)

    async def _loop(self) -> None:
        fatal_wait = asyncio.ensure_future(self._fatal_evt.wait())
        try:
            while True:
                recv = asyncio.ensure_future(self.ws.receive_text())
                timeout = max(0.0, self.deadline - time.monotonic()) if self.deadline else None
                done, _ = await asyncio.wait({recv, fatal_wait}, timeout=timeout,
                                             return_when=asyncio.FIRST_COMPLETED)
                if recv not in done:
                    recv.cancel()
                    if fatal_wait in done:
                        return  # a background task failed or a hangup was requested
                    self._close_reason = "credits_exhausted"  # max call time for the balance reached
                    return
                try:
                    text = recv.result()
                except (WebSocketDisconnect, RuntimeError):
                    self._close_reason = self._close_reason or "disconnected"
                    return
                if not await self._handle_text(text):
                    return
        finally:
            fatal_wait.cancel()

    async def _handle_text(self, text: str) -> bool:
        """Returns False when the stream is over."""
        try:
            m = json.loads(text)
        except ValueError:
            log.debug("ignoring non-JSON frame")
            return True
        if not isinstance(m, dict):
            return True
        event = m.get("event")
        if event == "start":
            return await self._on_start(m)
        if event == "media":
            self._on_media(m)
        elif event == "mark":
            self.pending_marks.discard(str((m.get("mark") or {}).get("name")))
        elif event == "stop":
            reason = str((m.get("stop") or {}).get("reason") or "")
            self.ended_by = "caller" if reason == "callended" else "agent"
            self._close_reason = "stopped"
            return False
        return True  # connected, dtmf (not used yet) and unknown events are ignored

    async def _on_start(self, m: dict) -> bool:
        start = m.get("start") if isinstance(m.get("start"), dict) else {}
        sid = str(start.get("call_sid") or "")
        if self.expected_sid and sid != self.expected_sid:
            log.warning("call %s: stream for CallSid %s rejected", self.call_id, sid[:64])
            self._close_reason = "mismatch"
            await self.ws.close(code=CLOSE_MISMATCH, reason="call mismatch")
            return False
        self.call_sid = sid or self.expected_sid
        self.stream_sid = str(m.get("stream_sid") or start.get("stream_sid") or "")[:64]
        fmt = start.get("media_format") if isinstance(start.get("media_format"), dict) else {}
        enc = str(fmt.get("encoding") or "").lower()
        self.ulaw = any(k in enc for k in ("ulaw", "mulaw", "pcmu"))
        try:
            rate = int(fmt.get("sample_rate") or 8000)
        except (TypeError, ValueError):
            rate = 8000
        self.rate = rate if rate in (8000, 16000, 24000) else 8000
        await asyncio.to_thread(self._mark_in_progress)
        self._speak_soon(self.greeting, [])
        return True

    def _mark_in_progress(self) -> None:
        from .services import _emit_call
        with SessionLocal() as db:
            c = db.get(Call, self.call_id)
            if c.status in ("queued", "ringing"):
                c.status = "in_progress"
                if not c.provider_call_id and self.call_sid:
                    c.provider_call_id = self.call_sid
                db.commit()
                _emit_call(c)

    # ---------------------------------------------------------------- caller audio + VAD
    def _on_media(self, m: dict) -> None:
        try:
            raw = base64.b64decode(str((m.get("media") or {}).get("payload") or ""), validate=True)
        except (binascii.Error, ValueError):
            return
        pcm = audio.ulaw_decode(raw) if self.ulaw else raw
        data = self._carry + pcm
        step = self.rate * 2 * 20 // 1000  # 20 ms frames
        n = len(data) - len(data) % step
        self._carry = data[n:]
        for i in range(0, n, step):
            self._vad_frame(data[i:i + step])

    def _bot_speaking(self) -> bool:
        return bool(self.pending_marks) or (self.speak_task is not None and not self.speak_task.done())

    def _vad_frame(self, frame: bytes) -> None:
        loud = audio.rms(frame) >= config.VAD_RMS_THRESHOLD
        if not self._in_utt:
            if not loud:
                self._pending.clear()
                self._loud_ms = 0
                return
            self._pending += frame
            self._loud_ms += 20
            if self._loud_ms >= config.BARGE_IN_MS and not self._barged and self._bot_speaking():
                self._barge_in()
            if self._loud_ms >= config.VAD_MIN_SPEECH_MS:
                self._in_utt, self._utt, self._silence_ms = True, bytearray(self._pending), 0
                self._pending.clear()
            return
        self._utt += frame
        self._silence_ms = 0 if loud else self._silence_ms + 20
        if self._silence_ms >= config.VAD_END_SILENCE_MS or len(self._utt) >= self.rate * 2 * config.VAD_MAX_UTTERANCE_S:
            pcm = bytes(self._utt)
            self._in_utt, self._utt, self._loud_ms, self._barged = False, bytearray(), 0, False
            self._speak_soon(None, [], utterance=pcm)

    def _barge_in(self) -> None:
        self._barged = True
        if self.speak_task and not self.speak_task.done():
            self.speak_task.cancel()
        self.pending_marks.clear()
        for t in reversed(self.transcript):
            if t["role"] == "assistant":
                t["interrupted"] = True
                break
        asyncio.ensure_future(self._send({"event": "clear", "stream_sid": self.stream_sid}))

    # ---------------------------------------------------------------- bot turns
    def _speak_soon(self, text: str | None, stages: list, utterance: bytes | None = None) -> None:
        if self.speak_task and not self.speak_task.done():
            self.speak_task.cancel()  # newer caller speech supersedes a reply still being generated
        self.speak_task = asyncio.ensure_future(self._turn(text, stages, utterance))
        self.speak_task.add_done_callback(self._task_done)

    def _task_done(self, t: asyncio.Task) -> None:
        if t.cancelled() or t.exception() is None:
            return
        self.fatal = t.exception()
        self._fatal_evt.set()

    def request_close(self, reason: str) -> None:
        self._close_reason = reason
        self._fatal_evt.set()

    async def _stage(self, chain, method, *args, **kw):
        return await asyncio.to_thread(VoiceEngine._stage, chain, method, *args, **kw)

    def _add(self, role: str, text: str, stages: list) -> dict:
        turn = len(self.transcript)
        for s in stages:
            self.trace.append({"turn": turn, **s})
        entry = {"role": role, "content": text, "t": round(time.monotonic() - self.t0, 1),
                 "latency_ms": sum(s["latency_ms"] for s in stages),
                 "providers": {s["stage"]: s["provider"] for s in stages}}
        self.transcript.append(entry)
        return entry

    async def _turn(self, text: str | None, stages: list, utterance: bytes | None) -> None:
        t_heard = time.monotonic()
        if utterance is not None:
            heard, tr = await self._stage(self.engine.stt, "transcribe", audio.pcm_to_wav(utterance, self.rate),
                                          self.lang)
            heard = (heard or "").strip()
            if not heard:
                return
            self._add("user", heard, [tr])
            history = [{"role": t["role"], "content": t["content"]} for t in self.transcript]
            text, tr = await self._stage(self.engine.llm, "chat", self.system, history, self.lang)
            stages = [tr]
        speech, tr = await self._stage(self.tts, "synthesize", text, self.lang)
        entry = self._add("assistant", text, [*stages, tr])
        pcm, src_rate = audio.wav_to_pcm(speech, 8000)
        pcm = audio.resample(pcm, src_rate, self.rate)
        frame = max(3200, self.rate * 2 // 5)  # 200 ms, a multiple of 320 bytes at 8/16/24 kHz
        first = True
        for chunk in audio.exotel_frames(pcm, frame, 320):
            payload = audio.ulaw_encode(chunk) if self.ulaw else chunk
            await self._send({"event": "media", "stream_sid": self.stream_sid,
                              "media": {"payload": base64.b64encode(payload).decode()}})
            if first:
                entry["first_audio_ms"] = round((time.monotonic() - t_heard) * 1000)
                first = False
        name = f"turn-{len(self.transcript) - 1}"
        self.pending_marks.add(name)
        await self._send({"event": "mark", "stream_sid": self.stream_sid, "mark": {"name": name}})

    async def _send(self, msg: dict) -> None:
        async with self.send_lock:
            try:
                await self.ws.send_text(json.dumps(msg))
            except (WebSocketDisconnect, RuntimeError):
                pass  # socket already gone; the receive loop notices

    # ---------------------------------------------------------------- teardown
    async def _finish(self, error: str | None) -> None:
        if self.speak_task and not self.speak_task.done():
            self.speak_task.cancel()
        if self._close_reason == "mismatch":
            live_sessions.pop(self.call_id, None)
            return
        if self._close_reason == "credits_exhausted" and not error:
            error = "credits_exhausted"
        # persist before closing: once the socket is closed the handler may be torn down
        from .live_calls import end_session
        await asyncio.to_thread(self._save, error)
        await asyncio.to_thread(end_session, self.call_id)
        if self._close_reason != "disconnected":
            try:
                await self.ws.close(code=1011 if error else 1000, reason=(error or self._close_reason or "")[:120])
            except (RuntimeError, WebSocketDisconnect):
                pass

    def _save(self, error: str | None) -> None:
        from .live_calls import classify_outcome
        with SessionLocal() as db:
            c = db.get(Call, self.call_id)
            c.transcript, c.provider_trace = self.transcript, self.trace
            if c.status in ("queued", "ringing", "in_progress"):
                c.duration_s = max(c.duration_s or 0, int(time.monotonic() - self.t0))
                c.outcome = classify_outcome(self.transcript)
                c.summary = SUMMARY.get(c.outcome, "")
                c.ended_by = "system" if error else self.ended_by
            if error:
                c.error = error[:500]
            db.commit()
