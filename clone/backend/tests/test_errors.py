import logging

from fastapi.testclient import TestClient

from app.main import app


def test_unhandled_exception_returns_500_envelope_with_request_id():
    def boom():
        raise RuntimeError("secret internals")
    app.add_api_route("/v1/__boom", boom)
    c = TestClient(app, raise_server_exceptions=False)  # no `with`: don't start a second lifespan/runner
    r = c.get("/v1/__boom", headers={"X-Request-ID": "trace-123"})
    assert r.status_code == 500
    assert r.json() == {"error": {"code": "internal_error", "message": "Internal server error", "request_id": "trace-123"}}


def test_unknown_route_uses_envelope_and_generates_request_id(client):
    r = client.get("/v1/does-not-exist", headers={"X-Request-ID": "bad id with spaces"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert r.headers["X-Request-ID"] != "bad id with spaces" and r.json()["error"]["request_id"] == r.headers["X-Request-ID"]


def test_websocket_tokens_are_redacted_from_server_logs(caplog):
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        logging.getLogger("uvicorn.error").info('%s - "WebSocket %s" [accepted]', "127.0.0.1:1", "/v1/ws?token=eyJ.secret.sig")
    assert "eyJ.secret.sig" not in caplog.text and "token=[redacted]" in caplog.text


def test_event_publish_after_shutdown_is_dropped_not_raised():
    import asyncio
    from app.events import Hub
    hub, loop = Hub(), asyncio.new_event_loop()
    hub.loop, hub.sockets["ws1"] = loop, {object()}
    loop.close()
    hub.publish("ws1", "credits.updated", {"credits_balance": 1})  # must not raise
