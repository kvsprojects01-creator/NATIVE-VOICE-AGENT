import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def _jwt_secret() -> str:
    if os.environ.get("JWT_SECRET"):
        return os.environ["JWT_SECRET"]
    # Dev fallback: a random secret persisted next to the db so tokens survive restarts.
    path = BASE_DIR / ".jwt_secret"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(48))
        path.chmod(0o600)
    return path.read_text().strip()


def _database_url(raw: str) -> str:
    """postgres:// and postgresql:// (as hosting providers hand them out) use the psycopg 3 driver."""
    for prefix in ("postgres://", "postgresql://"):
        if raw.startswith(prefix):
            return "postgresql+psycopg://" + raw[len(prefix):]
    return raw


DATABASE_URL = _database_url(os.environ.get("DATABASE_URL", f"sqlite:///{BASE_DIR / 'app.db'}"))
JWT_SECRET = _jwt_secret()
ACCESS_TTL_S = int(os.environ.get("ACCESS_TTL_S", 3600))
REFRESH_TTL_S = int(os.environ.get("REFRESH_TTL_S", 30 * 86400))
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000")


def parse_origins(raw: str) -> list[str]:
    """CORS_ORIGINS: comma-separated scheme://host[:port]. Credentials are allowed, so a wildcard is refused."""
    out = []
    for item in (o.strip().rstrip("/") for o in raw.split(",")):
        if not item:
            continue
        parts = urlsplit(item)
        if "*" in item or parts.scheme not in ("http", "https") or not parts.netloc or parts.path:
            raise ValueError(f"CORS_ORIGINS entry {item!r} must be an explicit scheme://host[:port] (no wildcard)")
        out.append(item)
    if not out:
        raise ValueError("CORS_ORIGINS must list at least one origin")
    return out


CORS_ORIGINS = parse_origins(os.environ.get("CORS_ORIGINS", "http://localhost:5173"))

# Shared state for multi-worker deployments: rate limits / login throttle in Redis when set (else per process).
REDIS_URL = os.environ.get("REDIS_URL", "")

# ---- browser sessions (T13): refresh token in an HttpOnly cookie, access token in the page's memory only.
REFRESH_COOKIE = "vd_refresh"
REFRESH_COOKIE_PATH = "/v1/auth"  # sent only to refresh/logout(-all), never to the rest of the API
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "1") == "1"  # set 0 only for plain-http dev on a non-localhost host
CLIENT_HEADER = "X-VD-Client"  # "web" = browser UI: cookie transport + CSRF checks (custom header forces preflight)
SESSION_MAX_AGE_S = int(os.environ.get("SESSION_MAX_AGE_S", 30 * 86400))  # absolute cap from the original sign-in

# Business rules observed on the marketing site (1 credit = ₹1).
FREE_CREDITS = 50
RATE_PER_MIN = {"standard": 5.0, "premium": 6.8}
NUMBER_PRICE_INR = 649
CHANNEL_PRICE_INR = 499  # shortcut: per extra concurrent channel / month, value not observed
GST_RATE_PCT = 18
LANGUAGES = ["Hindi", "Telugu", "Tamil", "Kannada", "Malayalam", "Marathi", "English"]

# Simulation knobs: real seconds per simulated call second, and worker tick.
SIM_TIME_SCALE = _env_float("SIM_TIME_SCALE", 0.05)
RUNNER_TICK_S = _env_float("RUNNER_TICK_S", 1.0)
INSTANT_DELAY_S = _env_float("INSTANT_DELAY_S", 5.0)
RUNNER_ENABLED = os.environ.get("RUNNER_ENABLED", "1") == "1"

RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "rzp_test_simulated")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
OPENAI_STT_MODEL = os.environ.get("OPENAI_STT_MODEL", "gpt-transcribe")
TELEPHONY_PROVIDER = os.environ.get("TELEPHONY_PROVIDER", "simulator")  # simulator | exotel (twilio/plivo: stubs)

# ---- voice pipeline (Sarvam / Cartesia / OpenAI); a provider is used only when its key is set
import json as _json  # noqa: E402

SARVAM_API_KEY = os.environ.get("SARVAM_API_KEY", "")
SARVAM_BASE_URL = os.environ.get("SARVAM_BASE_URL", "https://api.sarvam.ai")
SARVAM_LLM_MODEL = os.environ.get("SARVAM_LLM_MODEL", "sarvam-105b-conversations")
CARTESIA_API_KEY = os.environ.get("CARTESIA_API_KEY", "")
CARTESIA_BASE_URL = os.environ.get("CARTESIA_BASE_URL", "https://api.cartesia.ai")
CARTESIA_VERSION = os.environ.get("CARTESIA_VERSION", "2025-04-16")
CARTESIA_VOICE_ID = os.environ.get("CARTESIA_VOICE_ID", "")
STT_PROVIDERS = os.environ.get("STT_PROVIDERS", "sarvam,openai").split(",")
LLM_PROVIDERS = os.environ.get("LLM_PROVIDERS", "sarvam,openai").split(",")
VOICE_STAGE_TIMEOUT_S = _env_float("VOICE_STAGE_TIMEOUT_S", 8.0)
VOICE_SIMULATOR_FALLBACK = os.environ.get("VOICE_SIMULATOR_FALLBACK", "1") == "1"
# Live calls: stream caller audio to Sarvam's realtime STT socket and stream Bulbul audio back (lower latency than
# REST per turn). Needs SARVAM_API_KEY; any stream failure falls back to energy VAD + the REST chains for the call.
SARVAM_STREAMING = os.environ.get("SARVAM_STREAMING", "1") == "1"
SARVAM_STREAM_CONNECT_TIMEOUT_S = _env_float("SARVAM_STREAM_CONNECT_TIMEOUT_S", 5.0)
# Employee tier -> ordered TTS preference. Override with a JSON env of the same shape.
TTS_TIER_PREFERENCE = _json.loads(os.environ.get("TTS_TIER_PREFERENCE", "null")) or {
    "standard": [{"provider": "sarvam", "model": "bulbul:v3"}, {"provider": "cartesia", "model": "sonic-3"}],
    "premium": [{"provider": "cartesia", "model": "sonic-3"}, {"provider": "sarvam", "model": "bulbul:v3"}],
}

POSTHOG_KEY = os.environ.get("POSTHOG_KEY", "")
POSTHOG_HOST = os.environ.get("POSTHOG_HOST", "https://us.i.posthog.com")
RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")

# ---- Exotel telephony (TELEPHONY_PROVIDER=exotel). Every value comes from the environment; none is hard-coded.
# Docs: https://developer.exotel.com/docs/voice-api/getting-started/authentication (Basic auth, regional subdomain)
EXOTEL_SID = os.environ.get("EXOTEL_SID", "")
EXOTEL_API_KEY = os.environ.get("EXOTEL_API_KEY", "")
EXOTEL_API_TOKEN = os.environ.get("EXOTEL_API_TOKEN", "")
EXOTEL_SUBDOMAIN = os.environ.get("EXOTEL_SUBDOMAIN", "api.exotel.com")  # api.in.exotel.com for Mumbai accounts
EXOTEL_CALLER_ID = os.environ.get("EXOTEL_CALLER_ID", "")  # default ExoPhone when the employee has no bound number
EXOTEL_APP_ID = os.environ.get("EXOTEL_APP_ID", "")  # set => outbound goes through this App Bazaar flow
EXOTEL_INBOUND_TOKEN = os.environ.get("EXOTEL_INBOUND_TOKEN", "")  # shared secret in the Voicebot applet URL
EXOTEL_ALLOWED_IPS = os.environ.get("EXOTEL_ALLOWED_IPS", "")  # optional CIDR allowlist for Exotel webhooks
EXOTEL_TRUST_FORWARDED = os.environ.get("EXOTEL_TRUST_FORWARDED", "0") == "1"  # read X-Forwarded-For (behind a proxy)
EXOTEL_HTTP_TIMEOUT_S = _env_float("EXOTEL_HTTP_TIMEOUT_S", 10.0)
EXOTEL_MAX_RETRIES = int(os.environ.get("EXOTEL_MAX_RETRIES", 3))
EXOTEL_RING_TIMEOUT_S = int(os.environ.get("EXOTEL_RING_TIMEOUT_S", 30))
EXOTEL_MAX_CALL_S = int(os.environ.get("EXOTEL_MAX_CALL_S", 1800))
EXOTEL_RECORD = os.environ.get("EXOTEL_RECORD", "0") == "1"

# ---- live media bridge (energy VAD on the caller's audio; barge-in)
VAD_RMS_THRESHOLD = _env_float("VAD_RMS_THRESHOLD", 700)
VAD_END_SILENCE_MS = int(os.environ.get("VAD_END_SILENCE_MS", 700))
VAD_MIN_SPEECH_MS = int(os.environ.get("VAD_MIN_SPEECH_MS", 250))
VAD_MAX_UTTERANCE_S = _env_float("VAD_MAX_UTTERANCE_S", 15)
BARGE_IN_MS = int(os.environ.get("BARGE_IN_MS", 200))
