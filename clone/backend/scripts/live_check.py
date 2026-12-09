"""Manual, opt-in Sarvam live check: TTS -> STT -> LLM round trip against the real API, printing per-stage latency.

    cd clone/backend
    SARVAM_API_KEY=sk_... .venv/bin/python scripts/live_check.py [--language Hindi] [--stream]

It spends a few paise of Sarvam credit (one short TTS, one STT clip, one chat turn; --stream adds one realtime STT
session and one TTS socket). Without SARVAM_API_KEY it prints a note and exits 0. It refuses to run when CI is set,
so it never runs in GitHub Actions; pytest only exercises it with mocked HTTP.
Exit code: 0 ok / skipped, 1 a stage failed.
"""
import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config  # noqa: E402
from app.providers import audio  # noqa: E402
from app.providers.voice_ai import LANG_CODES, PHRASES, SarvamLLM, SarvamSTT, SarvamTTS  # noqa: E402


def _ms(t0: float) -> int:
    return round((time.perf_counter() - t0) * 1000)


def run(key: str, language: str = "Hindi") -> int:
    """REST round trip: synthesize a phrase, transcribe that audio, then one chat turn on the transcript."""
    phrase = PHRASES.get(language, PHRASES["English"])["interested"]
    speaker = "priya"
    try:
        t0 = time.perf_counter()
        wav = SarvamTTS(key).synthesize(phrase, language, {"model": "bulbul:v3", "speaker": speaker})
        pcm, rate = audio.wav_to_pcm(wav, 8000)
        print(f"TTS  bulbul:v3/{speaker}  {_ms(t0):>5} ms  {len(pcm) / (2 * rate):.2f}s of audio @ {rate} Hz")

        t0 = time.perf_counter()
        heard = SarvamSTT(key).transcribe(wav, language)
        print(f"STT  saaras:v4            {_ms(t0):>5} ms  {heard!r}")

        t0 = time.perf_counter()
        reply = SarvamLLM(key, config.SARVAM_LLM_MODEL).chat(
            "You are a polite sales agent for a real-estate company.", [{"role": "user", "content": heard}], language)
        print(f"LLM  {config.SARVAM_LLM_MODEL:<20} {_ms(t0):>5} ms  {reply!r}")
    except Exception as e:
        print(f"FAILED: {e.__class__.__name__}: {e}")
        return 1
    print(f"OK   expected {phrase!r}")
    return 0


async def run_stream(key: str, language: str = "Hindi") -> int:
    """Streaming round trip: Bulbul over the TTS socket, then the PCM into the realtime STT socket."""
    from app.providers.sarvam_stream import SarvamStreamingSTT, SarvamStreamingTTS
    phrase = PHRASES.get(language, PHRASES["English"])["interested"]
    try:
        t0, first, pcm = time.perf_counter(), None, b""
        async for chunk in SarvamStreamingTTS(key).synthesize(phrase, language, {"model": "bulbul:v3", "speaker": "priya"}):
            first = first if first is not None else _ms(t0)
            pcm += chunk
        print(f"TTS-ws  first audio {first} ms, total {_ms(t0)} ms, {len(pcm) / 16000:.2f}s @ 8 kHz")

        stt = SarvamStreamingSTT(key, language, 8000)
        t0 = time.perf_counter()
        await stt.start()
        print(f"STT-ws  connected in {_ms(t0)} ms")
        for i in range(0, len(pcm), 3200):  # 200 ms chunks in real time-ish
            await stt.send(pcm[i:i + 3200])
            await asyncio.sleep(0.05)
        await stt.send(b"\x00\x00" * 8000 * 2)  # 2 s silence so the server VAD ends the utterance
        t_end = time.perf_counter()
        final = None

        async def read():
            nonlocal final
            async for ev in stt.events():
                print(f"STT-ws  {ev.kind:<12} +{_ms(t_end)} ms {ev.text!r}")
                if ev.kind == "final":
                    final = ev.text
                    return

        await asyncio.wait_for(read(), 15)
        await stt.close()
    except Exception as e:
        print(f"FAILED: {e.__class__.__name__}: {e}")
        return 1
    print(f"OK   streamed transcript {final!r}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--language", default="Hindi", choices=sorted(LANG_CODES))
    ap.add_argument("--stream", action="store_true", help="also check the realtime STT and TTS WebSockets")
    args = ap.parse_args()
    key = os.environ.get("SARVAM_API_KEY", "")
    if not key:
        print("SARVAM_API_KEY is not set: skipping the live check (nothing was called).")
        return 0
    if os.environ.get("CI"):
        print("CI is set: the live check never runs in CI (it calls the paid API). Skipping.")
        return 0
    code = run(key, args.language)
    if args.stream and code == 0:
        code = asyncio.run(run_stream(key, args.language))
    return code


if __name__ == "__main__":
    sys.exit(main())
