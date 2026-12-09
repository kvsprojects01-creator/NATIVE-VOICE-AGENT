"""Sarvam streaming clients over WebSocket, used by the live media bridge for lower per-turn latency.

Protocols (docs.sarvam.ai, verified Dec 2026):
  STT  wss://api.sarvam.ai/speech-to-text-realtime/ws   https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/realtime/ws
       query: language_code, model=saaras:v4, mode, sample_rate (8000|16000), encoding=linear16, endpointing=vad
       header: Api-Subscription-Key (a bad key is an HTTP 403 on the handshake)
       client -> {"event":"audio_input","audio":<b64>} ... {"event":"end"}
       server -> session.begin | vad.speech_start | transcript.partial | vad.speech_end | transcript.final{text}
                 | error{code,is_fatal,message[,status_code]} | session.end
  TTS  wss://api.sarvam.ai/text-to-speech/ws            https://docs.sarvam.ai/api-reference/text-to-speech/stream
       query: model (bulbul:v3|bulbul:v4-flash), send_completion_event=true; header: Api-Subscription-Key
       client -> {"type":"config","data":{language_code,speaker,speech_sample_rate,output_audio_codec}}
                 {"type":"text","data":{"text"}} {"type":"flush"}
       server -> {"type":"audio","data":{content_type,audio:<b64>}} ... {"type":"event","data":{"event_type":"final"}}
                 | {"type":"error","data":{message,code}}
Any failure raises StreamError; the bridge then falls back to the REST chains.
"""
import asyncio
import base64
import json
import logging
from dataclasses import dataclass
from urllib.parse import urlencode

from .. import config
from .voice_ai import LANG_CODES, valid_speaker

log = logging.getLogger("sarvam_stream")


class StreamError(RuntimeError):
    """The stream could not be opened or broke; callers fall back to the batch (REST) path."""


@dataclass
class SttEvent:
    kind: str  # speech_start | partial | speech_end | final
    text: str = ""


_STT_EVENTS = {"vad.speech_start": "speech_start", "transcript.partial": "partial", "vad.speech_end": "speech_end",
               "transcript.final": "final"}


def _ws_base() -> str:
    base = config.SARVAM_BASE_URL.rstrip("/")
    if base.startswith("https://"):
        return "wss://" + base[len("https://"):]
    if base.startswith("http://"):
        return "ws://" + base[len("http://"):]
    return base


async def _default_connect(url: str, additional_headers=None, **kw):
    from websockets.asyncio.client import connect  # imported lazily: only live calls need it
    return await connect(url, additional_headers=additional_headers,
                         open_timeout=config.SARVAM_STREAM_CONNECT_TIMEOUT_S, max_size=2 ** 22, **kw)


async def _open(connect, url: str, key: str):
    try:
        return await asyncio.wait_for(connect(url, additional_headers={"Api-Subscription-Key": key}),
                                      config.SARVAM_STREAM_CONNECT_TIMEOUT_S)
    except StreamError:
        raise
    except Exception as e:  # handshake rejected (403), DNS, timeout, ...
        raise StreamError(f"connect failed: {e.__class__.__name__}: {e}"[:300]) from e


class SarvamStreamingSTT:
    """One realtime STT session per call. send() PCM16 frames; iterate events() for VAD and transcripts."""
    name = "sarvam-stream"

    def __init__(self, key: str, language: str, sample_rate: int = 8000, connect=None, model: str = "saaras:v4"):
        if sample_rate not in (8000, 16000):
            raise StreamError(f"realtime STT takes 8000 or 16000 Hz, not {sample_rate}")
        self.key, self.language, self.rate, self.model = key, language, sample_rate, model
        self._connect = connect or _default_connect
        self.ws = None
        self._closing = False

    def url(self) -> str:
        q = {"language_code": LANG_CODES.get(self.language, "auto"), "model": self.model, "mode": "transcribe",
             "sample_rate": str(self.rate), "encoding": "linear16", "endpointing": "vad"}
        return f"{_ws_base()}/speech-to-text-realtime/ws?{urlencode(q)}"

    async def start(self) -> None:
        self.ws = await _open(self._connect, self.url(), self.key)

    async def send(self, pcm: bytes) -> None:
        if self.ws is None:
            raise StreamError("stream not started")
        try:
            await self.ws.send(json.dumps({"event": "audio_input", "audio": base64.b64encode(pcm).decode()}))
        except Exception as e:
            raise StreamError(f"send failed: {e.__class__.__name__}: {e}"[:300]) from e

    async def events(self):
        """Yields SttEvent until the server ends the session. Raises StreamError on a fatal error or a broken socket."""
        if self.ws is None:
            raise StreamError("stream not started")
        try:
            async for raw in self.ws:
                try:
                    m = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if not isinstance(m, dict):
                    continue
                ev = m.get("event")
                if ev in _STT_EVENTS:
                    yield SttEvent(_STT_EVENTS[ev], str(m.get("text") or ""))
                elif ev == "error":
                    msg = f"{m.get('code')}: {m.get('message')}"
                    if m.get("is_fatal"):
                        raise StreamError(msg)
                    log.warning("sarvam stt non-fatal error %s", msg)
                elif ev == "session.end":
                    return
        except StreamError:
            raise
        except Exception as e:  # ConnectionClosedError and friends
            if not self._closing:
                raise StreamError(f"stt socket broke: {e.__class__.__name__}: {e}"[:300]) from e

    async def close(self) -> None:
        self._closing = True
        if self.ws is None:
            return
        try:
            await self.ws.send(json.dumps({"event": "end"}))
        except Exception:
            pass
        try:
            await self.ws.close()
        except Exception:
            pass


class SarvamStreamingTTS:
    """Bulbul over the TTS WebSocket: synthesize() yields raw PCM16 (linear16) chunks at `sample_rate`."""
    name = "sarvam-stream"

    def __init__(self, key: str, sample_rate: int = 8000, connect=None, recv_timeout_s: float | None = None):
        self.key, self.rate = key, sample_rate
        self._connect = connect or _default_connect
        self.recv_timeout_s = recv_timeout_s or config.VOICE_STAGE_TIMEOUT_S

    async def synthesize(self, text: str, language: str, voice: dict | None = None):
        voice = voice or {}
        model = voice.get("model") or "bulbul:v3"
        default = "shubh" if model == "bulbul:v3" else "shubh_enhi_ads"  # speaker is required in the config message
        speaker = valid_speaker(model, voice.get("speaker")) or default
        url = f"{_ws_base()}/text-to-speech/ws?{urlencode({'model': model, 'send_completion_event': 'true'})}"
        ws = await _open(self._connect, url, self.key)
        try:
            try:
                await ws.send(json.dumps({"type": "config", "data": {
                    "language_code": LANG_CODES.get(language, "en-IN"), "speaker": speaker,
                    "speech_sample_rate": self.rate, "output_audio_codec": "linear16"}}))
                await ws.send(json.dumps({"type": "text", "data": {"text": text[:2500]}}))
                await ws.send(json.dumps({"type": "flush"}))
            except Exception as e:
                raise StreamError(f"send failed: {e.__class__.__name__}: {e}"[:300]) from e
            while True:
                try:
                    raw = await asyncio.wait_for(ws.recv(), self.recv_timeout_s)
                except asyncio.TimeoutError as e:
                    raise StreamError(f"no audio within {self.recv_timeout_s}s") from e
                except Exception as e:
                    raise StreamError(f"tts socket broke: {e.__class__.__name__}: {e}"[:300]) from e
                try:
                    m = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                kind, data = m.get("type"), m.get("data") or {}
                if kind == "audio" and data.get("audio"):
                    yield base64.b64decode(data["audio"])
                elif kind == "event" and data.get("event_type") == "final":
                    return
                elif kind == "error":
                    raise StreamError(f"tts error {data.get('code')}: {data.get('message')}")
        finally:
            try:
                await ws.close()
            except Exception:
                pass
