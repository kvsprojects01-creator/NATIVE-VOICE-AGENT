"""PostHog product analytics hook (onboarding funnel). No-op unless POSTHOG_KEY is set; never blocks a request."""
import logging
import threading

import httpx

from . import config

log = logging.getLogger("analytics")


def _send(payload: dict) -> None:
    try:
        httpx.post(f"{config.POSTHOG_HOST}/capture/", json=payload, timeout=5)
    except httpx.HTTPError as e:
        log.debug("posthog capture failed: %s", e)


def capture(distinct_id: str, event: str, properties: dict | None = None) -> bool:
    if not config.POSTHOG_KEY:
        return False
    payload = {"api_key": config.POSTHOG_KEY, "event": event, "distinct_id": distinct_id,
               "properties": properties or {}}
    threading.Thread(target=_send, args=(payload,), daemon=True).start()
    return True
