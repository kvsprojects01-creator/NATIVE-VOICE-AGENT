import time

import pytest

from app import config
from app.providers.voice_ai import AllProvidersFailed, FailoverChain, SimLLM, build_chain


class Down:
    def __init__(self, name):
        self.name = name

    def chat(self, *a, **k):
        raise ConnectionError(f"{self.name} is down")


class Slow:
    name = "slow"

    def chat(self, *a, **k):
        time.sleep(1.0)
        return "too late"


class Up:
    def __init__(self, name, reply):
        self.name, self.reply = name, reply

    def chat(self, *a, **k):
        return self.reply


ARGS = ("You are a sales agent.", [{"role": "user", "content": "hello"}], "English")


def test_primary_failure_falls_through_to_secondary():
    reply, trace = FailoverChain("llm", [Down("sarvam"), Up("openai", "Hi there")], 1).call("chat", *ARGS)
    assert reply == "Hi there"
    assert trace["provider"] == "openai"
    assert [f["provider"] for f in trace["failed"]] == ["sarvam"]
    assert "down" in trace["failed"][0]["error"]


def test_timeout_moves_on_to_next_provider():
    t0 = time.perf_counter()
    reply, trace = FailoverChain("llm", [Slow(), Up("openai", "fast")], 0.2).call("chat", *ARGS)
    assert reply == "fast" and trace["failed"][0]["error"].startswith("timeout")
    assert time.perf_counter() - t0 < 0.9  # did not wait for the slow provider


def test_all_real_providers_failing_falls_back_to_simulator(monkeypatch):
    monkeypatch.setattr(config, "VOICE_SIMULATOR_FALLBACK", True)
    pool = {"llm": {"sarvam": Down("sarvam"), "openai": Down("openai"), "simulator": SimLLM()}}
    reply, trace = build_chain("llm", ["sarvam", "openai"], available=pool).call("chat", *ARGS)
    assert trace["provider"] == "simulator" and reply
    assert [f["provider"] for f in trace["failed"]] == ["sarvam", "openai"]


def test_all_failing_with_fallback_disabled_raises(monkeypatch):
    monkeypatch.setattr(config, "VOICE_SIMULATOR_FALLBACK", False)
    pool = {"llm": {"sarvam": Down("sarvam"), "openai": Down("openai"), "simulator": SimLLM()}}
    with pytest.raises(AllProvidersFailed) as exc:
        build_chain("llm", ["sarvam", "openai"], available=pool).call("chat", *ARGS)
    assert exc.value.stage == "llm" and [a["provider"] for a in exc.value.attempts] == ["sarvam", "openai"]
