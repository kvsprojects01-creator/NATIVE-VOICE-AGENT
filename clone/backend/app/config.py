import os
import secrets
from pathlib import Path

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


DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{BASE_DIR / 'app.db'}")
JWT_SECRET = _jwt_secret()
ACCESS_TTL_S = int(os.environ.get("ACCESS_TTL_S", 3600))
REFRESH_TTL_S = int(os.environ.get("REFRESH_TTL_S", 30 * 86400))
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000")
CORS_ORIGINS = os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",")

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
TELEPHONY_PROVIDER = os.environ.get("TELEPHONY_PROVIDER", "simulator")

# ---- voice pipeline (Sarvam / Cartesia / OpenAI); a provider is used only when its key is set
import json as _json  # noqa: E402

SARVAM_API_KEY = os.environ.get("SARVAM_API_KEY", "")
SARVAM_BASE_URL = os.environ.get("SARVAM_BASE_URL", "https://api.sarvam.ai")
SARVAM_LLM_MODEL = os.environ.get("SARVAM_LLM_MODEL", "sarvam-105b-conversations")
CARTESIA_API_KEY = os.environ.get("CARTESIA_API_KEY", "")
CARTESIA_BASE_URL = os.environ.get("CARTESIA_BASE_URL", "https://api.cartesia.ai")
CARTESIA_VERSION = os.environ.get("CARTESIA_VERSION", "2025-04-16")
CARTESIA_VOICE_ID = os.environ.get("CARTESIA_VOICE_ID", "")
STT_PROVIDERS = os.environ.get("STT_PROVIDERS", "sarvam").split(",")
LLM_PROVIDERS = os.environ.get("LLM_PROVIDERS", "sarvam,openai").split(",")
VOICE_STAGE_TIMEOUT_S = _env_float("VOICE_STAGE_TIMEOUT_S", 8.0)
VOICE_SIMULATOR_FALLBACK = os.environ.get("VOICE_SIMULATOR_FALLBACK", "1") == "1"
# Employee tier -> ordered TTS preference. Override with a JSON env of the same shape.
TTS_TIER_PREFERENCE = _json.loads(os.environ.get("TTS_TIER_PREFERENCE", "null")) or {
    "standard": [{"provider": "sarvam", "model": "bulbul:v3"}, {"provider": "cartesia", "model": "sonic-3"}],
    "premium": [{"provider": "cartesia", "model": "sonic-3"}, {"provider": "sarvam", "model": "bulbul:v3"}],
}

POSTHOG_KEY = os.environ.get("POSTHOG_KEY", "")
POSTHOG_HOST = os.environ.get("POSTHOG_HOST", "https://us.i.posthog.com")
RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
