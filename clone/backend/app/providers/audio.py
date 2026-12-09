"""Small pure-Python audio helpers for the telephony media stream (no numpy, no audioop: it is gone in 3.13).

Exotel's Voicebot stream carries base64 frames of 16-bit little-endian mono PCM ("raw"/slin, 8 kHz by default) or,
when the applet is configured for it, G.711 mu-law. Outbound frames must be at least 3.2 KB (100 ms), at most
100 KB and a multiple of 320 bytes:
  https://developer.exotel.com/docs/agentstream/stream-voicebot-applet
  https://developer.exotel.com/docs/agentstream/stream-voicebot-extension  (MediaFormat: mulaw / L16 8k / L16 16k)
"""
import io
import math
import sys
import wave
from array import array

_BIG_ENDIAN = sys.byteorder == "big"


def _samples(pcm: bytes) -> array:
    a = array("h")
    a.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    if _BIG_ENDIAN:
        a.byteswap()
    return a


def _bytes(a: array) -> bytes:
    if _BIG_ENDIAN:
        a = array("h", a)
        a.byteswap()
    return a.tobytes()


# ---------------------------------------------------------------- G.711 mu-law
_BIAS, _CLIP = 0x84, 32635


def _ulaw_byte(s: int) -> int:
    sign = 0x80 if s < 0 else 0
    s = min(abs(s), _CLIP) + _BIAS
    exp, mask = 7, 0x4000
    while exp > 0 and not s & mask:
        exp, mask = exp - 1, mask >> 1
    mant = (s >> (exp + 3)) & 0x0F
    return ~(sign | (exp << 4) | mant) & 0xFF


def _ulaw_sample(b: int) -> int:
    b = ~b & 0xFF
    t = (((b & 0x0F) << 3) + _BIAS) << ((b & 0x70) >> 4)
    return (_BIAS - t) if b & 0x80 else (t - _BIAS)


_ULAW_DECODE = array("h", (_ulaw_sample(i) for i in range(256)))
_ULAW_ENCODE = bytes(_ulaw_byte(s) for s in range(-32768, 32768))


def ulaw_decode(data: bytes) -> bytes:
    return _bytes(array("h", (_ULAW_DECODE[b] for b in data)))


def ulaw_encode(pcm: bytes) -> bytes:
    return bytes(_ULAW_ENCODE[s + 32768] for s in _samples(pcm))


# ---------------------------------------------------------------- PCM utilities
def resample(pcm: bytes, src: int, dst: int) -> bytes:
    """Linear-interpolation resampler, good enough for speech between 8/16/22.05/24 kHz."""
    if src == dst or not pcm:
        return pcm
    a = _samples(pcm)
    n_out = max(1, len(a) * dst // src)
    step = (len(a) - 1) / max(1, n_out - 1) if n_out > 1 else 0
    out = array("h", bytes(2 * n_out))
    last = len(a) - 1
    for i in range(n_out):
        x = i * step
        j = int(x)
        frac = x - j
        v = a[j] if j >= last else a[j] + (a[j + 1] - a[j]) * frac
        out[i] = int(v)
    return _bytes(out)


def rms(pcm: bytes) -> float:
    a = _samples(pcm)
    if not a:
        return 0.0
    return math.sqrt(sum(s * s for s in a) / len(a))


def pcm_to_wav(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def wav_to_pcm(data: bytes, default_rate: int = 8000) -> tuple[bytes, int]:
    """WAV (16-bit, mono or stereo) -> (mono PCM16 LE, rate). Bytes without a RIFF header are taken as raw PCM16."""
    if data[:4] != b"RIFF":
        return data, default_rate
    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"unsupported WAV sample width {w.getsampwidth()}")
        rate, ch, frames = w.getframerate(), w.getnchannels(), w.readframes(w.getnframes())
    if ch == 2:
        s = _samples(frames)
        frames = _bytes(array("h", ((s[i] + s[i + 1]) // 2 for i in range(0, len(s) - 1, 2))))
    return frames, rate


def exotel_frames(data: bytes, frame_bytes: int = 3200, align: int = 320):
    """Split outbound audio into Exotel-sized frames: each a multiple of `align`, the last padded with silence to
    the frame minimum (100 ms). Silence is 0x00 for PCM; callers sending mu-law pad before encoding."""
    for i in range(0, len(data), frame_bytes):
        chunk = data[i:i + frame_bytes]
        if len(chunk) < frame_bytes:
            chunk += b"\x00" * (frame_bytes - len(chunk))
        elif len(chunk) % align:
            chunk += b"\x00" * (align - len(chunk) % align)
        yield chunk
