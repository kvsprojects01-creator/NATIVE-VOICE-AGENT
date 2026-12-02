"""Telephony provider layer. SimulatorTelephony is the default; Twilio/Plivo are stubs."""
import hashlib
import os
import random
import uuid
from dataclasses import dataclass

from ..config import TELEPHONY_PROVIDER


@dataclass
class DialResult:
    status: str  # answered|no_answer|busy|failed
    provider_call_id: str
    ring_s: int = 0


class Telephony:
    name = "base"

    def dial(self, to: str, from_: str, attempt: int = 1) -> DialResult:
        raise NotImplementedError

    def hangup(self, provider_call_id: str) -> None:
        raise NotImplementedError


class SimulatorTelephony(Telephony):
    """Deterministic per (number, attempt): ~72% answered, 18% no answer, 10% busy."""
    name = "simulator"

    def dial(self, to: str, from_: str, attempt: int = 1) -> DialResult:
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
            raise RuntimeError(f"{self.name} telephony needs env: {', '.join(missing)}")

    def dial(self, to, from_, attempt=1):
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


_PROVIDERS = {"simulator": SimulatorTelephony, "twilio": TwilioTelephony, "plivo": PlivoTelephony}


def get_telephony() -> Telephony:
    return _PROVIDERS.get(TELEPHONY_PROVIDER, SimulatorTelephony)()
