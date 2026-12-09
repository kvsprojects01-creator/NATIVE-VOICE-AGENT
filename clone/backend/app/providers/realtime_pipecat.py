"""Outline: live calls through a Pipecat pipeline (not wired in; live Exotel calls use app/media_bridge.py).

The batch runner in app/runner.py simulates calls turn by turn. For real-time calls the original stack
streams audio: telephony media stream -> Sarvam STT -> LLM (with tools: custom APIs, calendar) ->
Sarvam/Cartesia TTS -> back to the caller. Pipecat (https://github.com/pipecat-ai/pipecat) provides that
frame pipeline. This module shows where it plugs in and stays importable without pipecat installed.

Wiring plan:
  1. Telephony adapter (Twilio/Plivo) answers/dials and points the media stream at
     ws://<host>/v1/media/{call_id}  (a FastAPI WebSocket route, to be added).
  2. That route calls `run_live_call(websocket, call_id)` below.
  3. On end, the route writes transcript/provider_trace/duration to the Call row and calls
     services._after_call(), so billing, leads, retries and webhooks stay identical to simulated calls.

Class/module names follow pipecat's documented services; verify them against the installed version
(`pip install "pipecat-ai[sarvam,cartesia,openai]"`) before enabling.
"""
import logging

from .. import config
from .voice_ai import LANG_CODES, tts_preferences

log = logging.getLogger("pipecat")

try:  # optional dependency
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineTask
    PIPECAT_AVAILABLE = True
except ImportError:
    PIPECAT_AVAILABLE = False


def build_services(employee: dict):
    """Pick STT/LLM/TTS services in the same preference order the FailoverChain uses.
    shortcut: picks the first keyed provider per stage; per-stage failover in streaming mode would
    use pipecat's service switcher (or a custom FrameProcessor) and is not implemented here."""
    from pipecat.services.cartesia.tts import CartesiaTTSService
    from pipecat.services.openai.llm import OpenAILLMService
    from pipecat.services.sarvam.stt import SarvamSTTService
    from pipecat.services.sarvam.tts import SarvamTTSService

    lang = LANG_CODES.get(employee.get("language"), "en-IN")
    stt = SarvamSTTService(api_key=config.SARVAM_API_KEY, model="saaras:v4", language=lang)
    # Sarvam chat is OpenAI-compatible, so the OpenAI service can target it by base_url.
    llm = (OpenAILLMService(api_key=config.SARVAM_API_KEY, base_url=f"{config.SARVAM_BASE_URL}/v1",
                            model=config.SARVAM_LLM_MODEL) if config.SARVAM_API_KEY
           else OpenAILLMService(api_key=config.OPENAI_API_KEY, model=config.OPENAI_MODEL))
    tts = None
    for pref in tts_preferences(employee.get("tier", "standard"), employee.get("voice")):
        if pref["provider"] == "cartesia" and config.CARTESIA_API_KEY and pref.get("voice_id"):
            tts = CartesiaTTSService(api_key=config.CARTESIA_API_KEY, voice_id=pref["voice_id"])
            break
        if pref["provider"] == "sarvam" and config.SARVAM_API_KEY:
            tts = SarvamTTSService(api_key=config.SARVAM_API_KEY, model=pref.get("model", "bulbul:v3"),
                                   voice_id=pref.get("speaker"))
            break
    if tts is None:
        raise RuntimeError("no TTS provider keyed for live calls")
    return stt, llm, tts


async def run_live_call(transport, employee: dict, system_prompt: str) -> None:
    """transport: a pipecat transport bound to the telephony media WebSocket
    (e.g. FastAPIWebsocketTransport with the Twilio/Plivo frame serializer)."""
    if not PIPECAT_AVAILABLE:
        raise RuntimeError("pipecat is not installed; live calls are disabled (simulated calls still work)")
    from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext

    stt, llm, tts = build_services(employee)
    context = OpenAILLMContext([{"role": "system", "content": system_prompt}])
    agg = llm.create_context_aggregator(context)
    pipeline = Pipeline([transport.input(), stt, agg.user(), llm, tts, transport.output(), agg.assistant()])
    await PipelineRunner().run(PipelineTask(pipeline))
