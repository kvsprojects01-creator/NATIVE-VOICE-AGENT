"""Telephony provider layer. SimulatorTelephony is the default (and what tests use); ExotelTelephony places real
Indian calls (app/providers/exotel.py); Twilio/Plivo are stubs.

A provider with `realtime = True` only *starts* a call in dial(): the conversation then runs over a media stream
and the outcome arrives by webhook, so the runner hands those calls to app/live_calls.py."""
import hashlib
import os
import random
import uuid
from dataclasses import dataclass

from .. import config


class TelephonyConfigError(RuntimeError):
    """The selected provider is missing configuration (env vars). Calls fail fast instead of being simulated."""


@dataclass
class DialResult:
    status: str  # answered|no_answer|busy|failed (simulated) | initiated (realtime providers)
    provider_call_id: str
    ring_s: int = 0


class Telephony:
    name = "base"
    realtime = False

    def dial(self, to: str, from_: str, attempt: int = 1, **kw) -> DialResult:
        raise NotImplementedError

    def hangup(self, provider_call_id: str) -> None:
        raise NotImplementedError


class SimulatorTelephony(Telephony):
    """Deterministic per (number, attempt): ~72% answered, 18% no answer, 10% busy."""
    name = "simulator"

    def dial(self, to: str, from_: str, attempt: int = 1, **kw) -> DialResult:
        seed = int(hashlib.sha256(f"{to}:{attempt}".encode()).hexdigest()[:8], 16)
        r = random.Random(seed).random()
        status = "answered" if r < 0.72 else "no_answer" if r < 0.90 else "busy"
        return DialResult(status, f"sim_{uuid.uuid4().hex[:16]}", ring_s=random.Random(seed).randint(3, 18))

    def hangup(self, provider_call_id: str) -> None:
        return None


class _EnvStub(Telephony):
    env_keys: tuple[str, ...] = ()

    def __init__(self):
        self.creds = {k: os.environ.get(k, "") for k in self.env_keys}
        missing = [k for k, v in self.creds.items() if not v]
        if missing:
            raise TelephonyConfigError(f"{self.name} telephony needs env: {', '.join(missing)}")

    def dial(self, to, from_, attempt=1, **kw):
        # shortcut: real adapter would create the call via REST and stream media to the voice pipeline.
        raise NotImplementedError(f"{self.name} adapter is a stub")

    def hangup(self, provider_call_id):
        raise NotImplementedError(f"{self.name} adapter is a stub")


class TwilioTelephony(_EnvStub):
    name = "twilio"
    env_keys = ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN")


class PlivoTelephony(_EnvStub):
    name = "plivo"
    env_keys = ("PLIVO_AUTH_ID", "PLIVO_AUTH_TOKEN")


def _exotel():
    from .exotel import ExotelTelephony  # lazy: exotel.py subclasses Telephony from this module
    return ExotelTelephony()


_PROVIDERS = {"simulator": SimulatorTelephony, "twilio": TwilioTelephony, "plivo": PlivoTelephony, "exotel": _exotel}


def telephony_name() -> str:
    """The configured provider's name, without instantiating it (so a misconfigured provider can't break callers
    that only need the label)."""
    name = (config.TELEPHONY_PROVIDER or "simulator").strip().lower()
    return name if name in _PROVIDERS else "simulator"


def get_telephony() -> Telephony:
    """Read at call time so the provider can be switched without a restart (and in tests). Raises
    TelephonyConfigError when the selected provider lacks its env vars."""
    return _PROVIDERS[telephony_name()]()
