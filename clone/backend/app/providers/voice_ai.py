"""Voice AI layer: STT -> LLM -> TTS, each stage a FailoverChain of providers.

Real adapters: Sarvam (Saaras STT, Bulbul TTS, chat LLM), Cartesia (Sonic TTS), OpenAI (LLM).
A provider joins a chain only when its API key is set; the simulator closes every chain by default,
so with no keys the whole pipeline is simulated. Docs used (Dec 2026):
  Sarvam  https://docs.sarvam.ai/api-reference/speech-to-text/transcribe   POST /speech-to-text (multipart)
          https://docs.sarvam.ai/api-reference/text-to-speech/convert      POST /text-to-speech -> {audios:[b64]}
          https://docs.sarvam.ai/api-reference/chat/chat-completions-v1    POST /v1/chat/completions (sarvam-105b*)
          https://docs.sarvam.ai/api-reference/chat/chat-completions-v2    POST /v2/chat/completions (other models)
  Cartesia https://docs.cartesia.ai/api-reference/tts/bytes                POST /tts/bytes (X-API-Key, Cartesia-Version)
  OpenAI   POST /v1/audio/transcriptions (STT fallback), POST /v1/chat/completions (LLM fallback)
Streaming (WebSocket) Sarvam STT/TTS lives in sarvam_stream.py and is used by the live media bridge.
Every HTTP request goes through `_client()`, so tests swap `_transport` for an httpx.MockTransport.
"""
import base64
import hashlib
import io
import logging
import random
import re
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutTimeout
from dataclasses import dataclass, field

import httpx

from .. import config

log = logging.getLogger("voice_ai")

_transport: httpx.BaseTransport | None = None  # tests inject httpx.MockTransport; None = real network


def _client() -> httpx.Client:
    return httpx.Client(transport=_transport, timeout=config.VOICE_STAGE_TIMEOUT_S)


def _post(url: str, **kw) -> httpx.Response:
    with _client() as c:
        r = c.post(url, **kw)
    r.raise_for_status()
    return r


class EmptyReply(RuntimeError):
    """A provider answered 200 with nothing usable; raised so the FailoverChain moves on."""


# Bulbul v3 speakers (docs.sarvam.ai/api-reference/text-to-speech/convert, Dec 2026). Case-sensitive, lowercase.
BULBUL_V3_SPEAKERS = frozenset(
    "shubh aditya ritu priya neha rahul pooja rohan simran kavya amit dev ishita shreya ratan varun manan sumit "
    "roopa kabir aayan ashutosh advait anand tanya tarun sunny mani gokul vijay shruti suhani mohit kavitha rehan "
    "soham rupali".split())
# bulbul:v4-flash personas are named <name>_<language>_<style>, e.g. simran_en_customer.
_V4_PERSONA = re.compile(r"^[a-z]+_[a-z]+_[a-z_]+$")
SARVAM_V1_CHAT_MODELS = frozenset({"sarvam-105b", "sarvam-105b-conversations"})  # others are served on /v2


def valid_speaker(model: str, speaker: str | None) -> str | None:
    """The speaker if the model has it, else None (Sarvam answers 400 for a speaker of another model)."""
    if not speaker:
        return None
    if model.startswith("bulbul:v4"):
        return speaker if _V4_PERSONA.match(speaker) else None
    return speaker if speaker in BULBUL_V3_SPEAKERS else None

OUTCOMES = ["interested", "callback", "not_interested"]
LANG_CODES = {"Hindi": "hi-IN", "Telugu": "te-IN", "Tamil": "ta-IN", "Kannada": "kn-IN",
              "Malayalam": "ml-IN", "Marathi": "mr-IN", "English": "en-IN"}

# Short native-script phrase bank per language: greet, ack, close and caller replies per outcome.
PHRASES = {
    "Hindi": {
        "greet": "नमस्ते {name} जी, मैं {agent} बोल रहा हूँ {biz} से।",
        "ask": "क्या आपके पास दो मिनट हैं?", "ack": "जी, बिल्कुल समझ गया।",
        "close": "धन्यवाद, आपका दिन शुभ हो!", "hello": "हाँ, बोलिए।",
        "interested": "हाँ, मुझे इसमें रुचि है, और बताइए।", "callback": "अभी व्यस्त हूँ, कल शाम को कॉल करिए।",
        "not_interested": "नहीं, मुझे ज़रूरत नहीं है।",
    },
    "Telugu": {
        "greet": "నమస్కారం {name} గారు, నేను {biz} నుండి {agent} మాట్లాడుతున్నాను.",
        "ask": "మీకు రెండు నిమిషాలు ఉన్నాయా?", "ack": "సరే, అర్థమైంది.",
        "close": "ధన్యవాదాలు, మంచి రోజు!", "hello": "హా, చెప్పండి.",
        "interested": "అవును, నాకు ఆసక్తి ఉంది, ఇంకా చెప్పండి.", "callback": "ఇప్పుడు బిజీగా ఉన్నాను, రేపు సాయంత్రం కాల్ చేయండి.",
        "not_interested": "వద్దు, నాకు అవసరం లేదు.",
    },
    "Tamil": {
        "greet": "வணக்கம் {name}, நான் {biz} இலிருந்து {agent} பேசுகிறேன்.",
        "ask": "உங்களுக்கு இரண்டு நிமிடம் இருக்கிறதா?", "ack": "சரி, புரிந்தது.",
        "close": "நன்றி, நல்ல நாள்!", "hello": "ஆமாம், சொல்லுங்கள்.",
        "interested": "ஆமாம், எனக்கு ஆர்வம் உள்ளது, மேலும் சொல்லுங்கள்.", "callback": "இப்போது பிஸியாக இருக்கிறேன், நாளை மாலை அழையுங்கள்.",
        "not_interested": "வேண்டாம், எனக்கு தேவையில்லை.",
    },
    "Kannada": {
        "greet": "ನಮಸ್ಕಾರ {name}, ನಾನು {biz} ಇಂದ {agent} ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ.",
        "ask": "ನಿಮಗೆ ಎರಡು ನಿಮಿಷ ಇದೆಯೇ?", "ack": "ಸರಿ, ಅರ್ಥವಾಯಿತು.",
        "close": "ಧನ್ಯವಾದಗಳು, ಶುಭ ದಿನ!", "hello": "ಹೌದು, ಹೇಳಿ.",
        "interested": "ಹೌದು, ನನಗೆ ಆಸಕ್ತಿ ಇದೆ, ಇನ್ನಷ್ಟು ಹೇಳಿ.", "callback": "ಈಗ ಬ್ಯುಸಿ ಇದ್ದೇನೆ, ನಾಳೆ ಸಂಜೆ ಕರೆ ಮಾಡಿ.",
        "not_interested": "ಬೇಡ, ನನಗೆ ಅಗತ್ಯವಿಲ್ಲ.",
    },
    "Malayalam": {
        "greet": "നമസ്കാരം {name}, ഞാൻ {biz} ൽ നിന്ന് {agent} ആണ് സംസാരിക്കുന്നത്.",
        "ask": "നിങ്ങൾക്ക് രണ്ട് മിനിറ്റ് ഉണ്ടോ?", "ack": "ശരി, മനസ്സിലായി.",
        "close": "നന്ദി, നല്ല ദിവസം!", "hello": "അതെ, പറയൂ.",
        "interested": "അതെ, എനിക്ക് താല്പര്യമുണ്ട്, കൂടുതൽ പറയൂ.", "callback": "ഇപ്പോൾ തിരക്കിലാണ്, നാളെ വൈകുന്നേരം വിളിക്കൂ.",
        "not_interested": "വേണ്ട, എനിക്ക് ആവശ്യമില്ല.",
    },
    "Marathi": {
        "greet": "नमस्कार {name}, मी {biz} मधून {agent} बोलतोय.",
        "ask": "तुमच्याकडे दोन मिनिटे आहेत का?", "ack": "हो, समजलं.",
        "close": "धन्यवाद, तुमचा दिवस छान जावो!", "hello": "हो, बोला.",
        "interested": "हो, मला यात रस आहे, अजून सांगा.", "callback": "आता व्यस्त आहे, उद्या संध्याकाळी फोन करा.",
        "not_interested": "नको, मला गरज नाही.",
    },
    "English": {
        "greet": "Hello {name}, this is {agent} calling from {biz}.",
        "ask": "Do you have two minutes?", "ack": "Sure, understood.",
        "close": "Thank you, have a great day!", "hello": "Yes, go ahead.",
        "interested": "Yes, I'm interested, tell me more.", "callback": "I'm busy right now, call me tomorrow evening.",
        "not_interested": "No thanks, I don't need this.",
    },
}

SUMMARY = {
    "interested": "Caller showed interest and asked for details.",
    "callback": "Caller asked to be called back later.",
    "not_interested": "Caller declined.",
}


# ================================================================ failover
class AllProvidersFailed(RuntimeError):
    def __init__(self, stage: str, attempts: list):
        super().__init__(f"all {stage} providers failed: {attempts}")
        self.stage, self.attempts = stage, attempts


_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="voice")


class FailoverChain:
    """Ordered providers for one stage. Each call tries them in turn; an exception or a timeout moves on.
    Returns (result, trace) where trace = {stage, provider, latency_ms, failed:[{provider, error, latency_ms}]}."""

    def __init__(self, stage: str, providers: list, timeout_s: float):
        self.stage, self.providers, self.timeout_s = stage, providers, timeout_s

    def call(self, method: str, *args, **kwargs):
        failed = []
        for p in self.providers:
            t0 = time.perf_counter()
            fut = _pool.submit(getattr(p, method), *args, **kwargs)
            try:
                result = fut.result(timeout=self.timeout_s)
            except FutTimeout:
                fut.cancel()  # a stuck HTTP call still finishes in its thread; its own timeout bounds it
                err = f"timeout after {self.timeout_s}s"
            except Exception as e:
                err = f"{e.__class__.__name__}: {e}"[:300]
            else:
                ms = round((time.perf_counter() - t0) * 1000)
                return result, {"stage": self.stage, "provider": p.name, "latency_ms": ms, "failed": failed}
            failed.append({"provider": p.name, "error": err, "latency_ms": round((time.perf_counter() - t0) * 1000)})
            log.warning("%s provider %s failed: %s", self.stage, p.name, err)
        raise AllProvidersFailed(self.stage, failed)


# ================================================================ simulator providers
def silent_wav(seconds: float, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds))
    return buf.getvalue()


def validate_clip(audio: bytes | None, max_s: float = 30.0) -> None:
    """Reject input Sarvam's REST STT would mangle: empty audio, or WAV longer than its 30 s limit
    (longer audio must be chunked or sent to the batch API)."""
    if not audio:
        raise ValueError("no audio to transcribe")
    if audio[:4] == b"RIFF":
        with wave.open(io.BytesIO(audio)) as w:
            if w.getnframes() / w.getframerate() > max_s:
                raise ValueError(f"clip longer than {max_s}s; chunk it first")


def _script_lines(script: str, limit: int = 3) -> list[str]:
    lines = [ln.strip(" -*#\t") for ln in re.split(r"[\n.?!।]+", script or "") if len(ln.strip()) > 12]
    return lines[:limit]


_PLACEHOLDER = re.compile(r"\{\{\s*([^{}\s][^{}]*?)\s*\}\}")


def render_placeholders(text: str, values: dict) -> str:
    """Fill {{key}} from values (case-insensitive key lookup only; nothing is evaluated).
    Unknown keys and empty values render as ''; `{{}}` is not a placeholder and is left as typed."""
    if not text or "{{" not in text:
        return text or ""
    lookup = {str(k).strip().lower(): v for k, v in (values or {}).items()}

    def sub(m: re.Match) -> str:
        v = lookup.get(m.group(1).strip().lower())
        return "" if v is None else str(v)

    return _PLACEHOLDER.sub(sub, text)


class SimSTT:
    name = "simulator"

    def transcribe(self, audio: bytes | None, language: str, reference_text: str = "") -> str:
        return reference_text  # simulated calls carry the caller's line as text


class SimLLM:
    name = "simulator"

    def chat(self, system: str, messages: list[dict], language: str, hint: str | None = None) -> str:
        if hint:
            return hint
        p = PHRASES.get(language, PHRASES["English"])
        if not any(m.get("role") == "user" for m in messages):
            return p["ask"]
        lines = _script_lines(system, 6)
        turn = sum(1 for m in messages if m.get("role") == "assistant")
        return f"{p['ack']} {lines[turn % len(lines)] if lines else p['ask']}"


class SimTTS:
    name = "simulator"

    def synthesize(self, text: str, language: str, voice: dict | None = None) -> bytes:
        return silent_wav(min(len(text) / 14, 10))


# ================================================================ real adapters
class SarvamSTT:
    """Saaras v4 via POST /speech-to-text (multipart, <=30s clips)."""
    name = "sarvam"

    def __init__(self, key: str, model: str = "saaras:v4"):
        self.key, self.model = key, model

    def transcribe(self, audio, language, reference_text=""):
        validate_clip(audio)
        r = _post(f"{config.SARVAM_BASE_URL}/speech-to-text", headers={"api-subscription-key": self.key},
                  files={"file": ("audio.wav", audio, "audio/wav")},
                  data={"model": self.model, "language_code": LANG_CODES.get(language, "unknown"),
                        "mode": "transcribe"})
        return r.json()["transcript"]


class SarvamTTS:
    """Bulbul via POST /text-to-speech (WAV at 8 kHz, the telephony rate); returns the first base64 audio."""
    name = "sarvam"

    def __init__(self, key: str):
        self.key = key

    def synthesize(self, text, language, voice=None):
        voice = voice or {}
        model = voice.get("model") or "bulbul:v3"
        body = {"text": text[:2500], "language_code": LANG_CODES.get(language, "en-IN"), "model": model,
                "speech_sample_rate": 8000, "output_audio_codec": "wav"}
        speaker = valid_speaker(model, voice.get("speaker"))
        if speaker:
            body["speaker"] = speaker
        elif voice.get("speaker"):
            log.warning("dropping speaker %r: not a %s speaker (model default used)", voice["speaker"], model)
        r = _post(f"{config.SARVAM_BASE_URL}/text-to-speech", headers={"api-subscription-key": self.key}, json=body)
        audios = r.json().get("audios") or []
        if not audios or not audios[0]:
            raise EmptyReply("sarvam tts returned no audio")
        return base64.b64decode(audios[0])


def _reply_text(data: dict, provider: str) -> str:
    try:
        text = (data["choices"][0]["message"].get("content") or "").strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        text = ""
    if not text:
        raise EmptyReply(f"{provider} returned an empty reply")
    return text


class SarvamLLM:
    """Sarvam chat completions (OpenAI-shaped). sarvam-105b(-conversations) are served on /v1, every other model
    (gemma4, glm5.3, ...) on /v2. Reasoning is switched off on sarvam-105b (it is on by default there and would eat
    the small max_tokens budget of a spoken reply); -conversations never reasons."""
    name = "sarvam"

    def __init__(self, key: str, model: str):
        self.key, self.model = key, model

    def chat(self, system, messages, language, hint=None):
        path = "/v1/chat/completions" if self.model in SARVAM_V1_CHAT_MODELS else "/v2/chat/completions"
        body = {"model": self.model, "max_tokens": 200, "messages": _llm_messages(system, messages, language)}
        if self.model == "sarvam-105b":
            body["reasoning_effort"] = None
        r = _post(f"{config.SARVAM_BASE_URL}{path}", headers={"api-subscription-key": self.key}, json=body)
        return _reply_text(r.json(), "sarvam")


class OpenAILLM:
    name = "openai"

    def __init__(self, key: str, model: str):
        self.key, self.model = key, model

    def chat(self, system, messages, language, hint=None):
        r = _post("https://api.openai.com/v1/chat/completions", headers={"Authorization": f"Bearer {self.key}"},
                  json={"model": self.model, "max_tokens": 200, "messages": _llm_messages(system, messages, language)})
        return _reply_text(r.json(), "openai")


class OpenAISTT:
    """OpenAI transcription (POST /v1/audio/transcriptions, multipart) as the STT fallback."""
    name = "openai"

    def __init__(self, key: str, model: str):
        self.key, self.model = key, model

    def transcribe(self, audio, language, reference_text=""):
        validate_clip(audio)
        data = {"model": self.model}
        if language in LANG_CODES:
            data["language"] = LANG_CODES[language][:2]  # ISO-639-1
        r = _post("https://api.openai.com/v1/audio/transcriptions", headers={"Authorization": f"Bearer {self.key}"},
                  files={"file": ("audio.wav", audio, "audio/wav")}, data=data)
        return r.json()["text"]


class CartesiaTTS:
    """Sonic via POST /tts/bytes; WAV pcm_s16le @ 8 kHz (telephony rate)."""
    name = "cartesia"

    def __init__(self, key: str):
        self.key = key

    def synthesize(self, text, language, voice=None):
        voice = voice or {}
        if not voice.get("voice_id"):
            raise ValueError("cartesia needs a voice_id (set CARTESIA_VOICE_ID or TTS_TIER_PREFERENCE)")
        r = _post(f"{config.CARTESIA_BASE_URL}/tts/bytes",
                  headers={"X-API-Key": self.key, "Cartesia-Version": config.CARTESIA_VERSION},
                  json={"model_id": voice.get("model", "sonic-3"), "transcript": text,
                        "voice": {"mode": "id", "id": voice["voice_id"]},
                        "language": LANG_CODES.get(language, "en-IN")[:2],
                        "output_format": {"container": "wav", "encoding": "pcm_s16le", "sample_rate": 8000}})
        if not r.content:
            raise EmptyReply("cartesia returned no audio")
        return r.content


def _llm_messages(system, messages, language):
    return [{"role": "system", "content": f"{system}\nReply only in {language}, in one or two short spoken sentences."},
            *[{"role": m["role"], "content": m["content"]} for m in messages if m.get("role") in ("user", "assistant")]]


# ================================================================ chain building (config driven)
def _available() -> dict[str, dict[str, object]]:
    stt, llm, tts = {"simulator": SimSTT()}, {"simulator": SimLLM()}, {"simulator": SimTTS()}
    if config.SARVAM_API_KEY:
        stt["sarvam"] = SarvamSTT(config.SARVAM_API_KEY)
        llm["sarvam"] = SarvamLLM(config.SARVAM_API_KEY, config.SARVAM_LLM_MODEL)
        tts["sarvam"] = SarvamTTS(config.SARVAM_API_KEY)
    if config.CARTESIA_API_KEY:
        tts["cartesia"] = CartesiaTTS(config.CARTESIA_API_KEY)
    if config.OPENAI_API_KEY:
        llm["openai"] = OpenAILLM(config.OPENAI_API_KEY, config.OPENAI_MODEL)
        stt["openai"] = OpenAISTT(config.OPENAI_API_KEY, config.OPENAI_STT_MODEL)
    return {"stt": stt, "llm": llm, "tts": tts}


def build_chain(stage: str, order: list[str], available: dict | None = None) -> FailoverChain:
    """Providers in `order` that have keys; the simulator is appended as last resort unless disabled."""
    pool = (available or _available())[stage]
    names = [n for n in order if n in pool and n != "simulator"]
    if config.VOICE_SIMULATOR_FALLBACK or not names:
        names.append("simulator")
    return FailoverChain(stage, [pool[n] for n in names], config.VOICE_STAGE_TIMEOUT_S)


def tts_preferences(tier: str, voice: dict | None = None) -> list[dict]:
    """Tier -> ordered [{provider, model, voice_id|speaker}] from config; the employee's catalog voice
    contributes its Sarvam speaker."""
    prefs = config.TTS_TIER_PREFERENCE.get(tier) or config.TTS_TIER_PREFERENCE["standard"]
    out = []
    for p in prefs:
        p = dict(p)
        if p["provider"] == "sarvam" and voice and voice.get("sarvam_speaker") and not p.get("speaker"):
            p["speaker"] = voice["sarvam_speaker"]
        if p["provider"] == "cartesia" and not p.get("voice_id"):
            p["voice_id"] = config.CARTESIA_VOICE_ID
        out.append(p)
    return out


class _TierTTS:
    """Adapts a provider so each chain entry carries its own voice preference."""

    def __init__(self, provider, pref: dict):
        self.provider, self.pref, self.name = provider, pref, provider.name

    def synthesize(self, text, language, voice=None):
        return self.provider.synthesize(text, language, self.pref)


def build_tts_chain(tier: str, voice: dict | None = None, available: dict | None = None) -> FailoverChain:
    pool = (available or _available())["tts"]
    entries = [_TierTTS(pool[p["provider"]], p) for p in tts_preferences(tier, voice)
               if p["provider"] in pool and p["provider"] != "simulator"]
    if config.VOICE_SIMULATOR_FALLBACK or not entries:
        entries.append(pool["simulator"])
    return FailoverChain("tts", entries, config.VOICE_STAGE_TIMEOUT_S)


# ================================================================ conversation engine
@dataclass
class Conversation:
    outcome: str
    duration_s: int
    transcript: list = field(default_factory=list)  # [{role, content, t, latency_ms, providers}]
    captured: dict = field(default_factory=dict)
    summary: str = ""
    sentiment: str = "neutral"
    ended_by: str = "agent"
    provider_trace: list = field(default_factory=list)  # [{turn, stage, provider, latency_ms, failed}]


def _capture_value(var: dict, contact_name: str, outcome: str, rnd: random.Random):
    key = (var.get("key") or "").lower()
    vtype = var.get("value_type") or "text"
    if vtype == "choice" and var.get("choices"):
        return rnd.choice(var["choices"])
    if vtype == "boolean" or key.startswith(("is_", "has_", "wants_")):
        return outcome == "interested"
    if vtype == "number" or any(k in key for k in ("budget", "count", "age", "amount")):
        return rnd.choice([2, 5, 10, 25, 50]) * 1000 if "budget" in key or "amount" in key else rnd.randint(1, 40)
    if "name" in key:
        return contact_name or "Caller"
    if "email" in key:
        return f"{(contact_name or 'caller').split()[0].lower()}@example.com"
    if "city" in key or "location" in key:
        return rnd.choice(["Hyderabad", "Bengaluru", "Chennai", "Pune", "Mumbai", "Delhi", "Kochi"])
    if "date" in key or "time" in key or "slot" in key:
        return rnd.choice(["tomorrow 11:00", "Saturday 16:00", "Monday 10:30"])
    return rnd.choice(["Yes", "Wants pricing", "Needs a demo", "Comparing options"])


class VoiceEngine:
    """Runs a call's turns through the STT/LLM/TTS chains. The caller side is simulated (scripted lines,
    no audio), so STT is served by the simulator; agent turns go LLM -> TTS through real providers when keyed."""

    def __init__(self, stt: FailoverChain | None = None, llm: FailoverChain | None = None, tts_factory=None):
        self.stt = stt or build_chain("stt", config.STT_PROVIDERS)
        self.llm = llm or build_chain("llm", config.LLM_PROVIDERS)
        self.tts_factory = tts_factory or build_tts_chain

    def chat(self, system: str, messages: list[dict], language: str) -> tuple[str, dict]:
        """Sandbox text chat: one LLM turn through the chain."""
        try:
            return self.llm.call("chat", system, messages, language)
        except AllProvidersFailed as e:
            return SimLLM().chat(system, messages, language), {"stage": "llm", "provider": "simulator",
                                                               "latency_ms": 0, "failed": e.attempts}

    def converse(self, *, employee: dict, contact: dict, seed: str, business_name: str = "") -> Conversation:
        rnd = random.Random(int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16))
        lang = employee.get("language") if employee.get("language") in PHRASES else "English"
        p = PHRASES[lang]
        outcome = rnd.choices(OUTCOMES, weights=[0.4, 0.3, 0.3])[0]
        name = contact.get("name") or ""
        fmt = {"name": name, "agent": employee.get("name") or "Agent", "biz": business_name or "our team"}
        # values for {{placeholders}}: built-ins first, then every contact column (CSV extras) on top
        values = {**fmt, "agent_name": fmt["agent"], "business": fmt["biz"], "business_name": fmt["biz"],
                  **{k: v for k, v in (contact or {}).items() if v is not None}}
        welcome = render_placeholders(employee.get("welcome_message") or "", values).strip()
        plan = [("assistant", welcome or p["greet"].format(**fmt)), ("user", p["hello"])]
        for line in _script_lines(employee.get("script", "")) or [p["ask"]]:
            plan += [("assistant", render_placeholders(line, values)),
                     ("user", p["ack"] if rnd.random() < 0.5 else p["hello"])]
        plan += [("user", p[outcome]), ("assistant", p["ack"] + " " + p["close"])]

        tts = self.tts_factory(employee.get("tier", "standard"), employee.get("voice"))
        system = render_placeholders(employee.get("script") or "", values)
        t, transcript, trace = 0.0, [], []
        for i, (role, scripted) in enumerate(plan):
            stages = []
            if role == "user":
                text, tr = self._stage(self.stt, "transcribe", None, lang, reference_text=scripted)
                stages.append(tr)
            else:
                # the greeting is fixed; later agent turns are generated (scripted line is the simulator's answer)
                if i == 0 or i == len(plan) - 1:
                    text = scripted
                else:
                    text, tr = self._stage(self.llm, "chat", system,
                                           [{"role": m["role"], "content": m["content"]} for m in transcript],
                                           lang, hint=scripted)
                    stages.append(tr)
                _, tr = self._stage(tts, "synthesize", text, lang)
                stages.append(tr)
            for s in stages:
                trace.append({"turn": i, **s})
            latency = sum(s["latency_ms"] for s in stages)
            transcript.append({"role": role, "content": text, "t": round(t, 1), "latency_ms": latency,
                               "providers": {s["stage"]: s["provider"] for s in stages}})
            t += 2.5 + len(text) / 14 + rnd.random() * 2 + latency / 1000
        duration = int(t) + rnd.randint(2, 8)
        captured = {}
        if outcome != "not_interested":
            for v in employee.get("variables") or []:
                if v.get("key"):
                    captured[v["key"]] = _capture_value(v, name, outcome, rnd)
        sentiment = {"interested": "positive", "callback": "neutral", "not_interested": "negative"}[outcome]
        return Conversation(outcome, duration, transcript, captured, SUMMARY[outcome], sentiment,
                            "caller" if outcome == "not_interested" else "agent", trace)

    @staticmethod
    def _stage(chain: FailoverChain, method: str, *args, **kwargs):
        """Run one stage; if every provider (simulator fallback disabled) fails, degrade to the simulator
        and record it so the call still completes and the trace shows why."""
        try:
            return chain.call(method, *args, **kwargs)
        except AllProvidersFailed as e:
            sim = {"stt": SimSTT(), "llm": SimLLM(), "tts": SimTTS()}[chain.stage]
            return getattr(sim, method)(*args, **kwargs), {"stage": chain.stage, "provider": "simulator(degraded)",
                                                           "latency_ms": 0, "failed": e.attempts}


def get_voice_ai() -> VoiceEngine:
    return VoiceEngine()
