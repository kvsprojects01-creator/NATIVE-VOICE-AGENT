import pytest
from starlette.websockets import WebSocketDisconnect


def test_api_key_raw_value_is_shown_once_and_works_until_revoked(client, auth):
    r = client.post("/v1/api-keys", json={"name": "CRM sync"}, headers=auth)
    assert r.status_code == 201
    raw = r.json()["key"]
    listed = client.get("/v1/developer/keys", headers=auth).json()
    assert len(listed) == 1 and "key" not in listed[0] and "key_hash" not in listed[0]
    assert raw.startswith(listed[0]["key_prefix"])

    as_key = {"Authorization": f"Bearer {raw}"}
    assert client.get("/v1/employees", headers=as_key).status_code == 200
    assert client.post("/v1/api-keys", json={"name": "escalate"}, headers=as_key).status_code == 403

    assert client.delete(f"/v1/api-keys/{listed[0]['id']}", headers=auth).status_code == 204
    assert client.get("/v1/employees", headers=as_key).status_code == 401


def test_websocket_rejects_bad_token_with_4401(client):
    with client.websocket_connect("/v1/ws?token=garbage") as ws:
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
    assert exc.value.code == 4401


def test_websocket_streams_workspace_events(client, auth):
    token = auth["Authorization"][7:]
    with client.websocket_connect(f"/v1/ws?token={token}") as ws:
        assert ws.receive_json()["type"] == "hello"
        client.post("/v1/wallet/topup/verify", headers=auth, json={
            "order_id": client.post("/v1/billing/orders", json={"amount_inr": 100}, headers=auth).json()["order_id"]})
        msg = ws.receive_json()
    assert msg["type"] == "credits.updated" and msg["data"]["credits_balance"] == 150


def test_scheduled_call_can_be_cancelled_but_not_twice(client, auth, employee):
    # an instant lead is scheduled INSTANT_DELAY_S (1h in tests) ahead, so the runner won't race the cancel
    hook = client.post(f"/v1/employees/{employee['id']}/lead-webhook", headers=auth).json()
    lead = client.post(f"/lead-intake/{hook['slug']}", headers={"X-Lead-Secret": hook["secret"]},
                       json={"phone": "9876500001"}).json()
    sid = lead["scheduled_call_id"]
    assert client.post(f"/v1/scheduled-calls/{sid}/cancel", headers=auth).json()["status"] == "cancelled"
    assert client.post(f"/v1/scheduled-calls/{sid}/cancel", headers=auth).status_code == 409
    assert client.post(f"/v1/scheduled-calls/{sid}/retry", headers=auth).json()["status"] == "pending"
    # retry re-queues it to run now, so the runner (50 ms tick in tests) may already have picked it up
    status = {s["id"]: s["status"] for s in client.get("/v1/scheduled-calls", headers=auth).json()}[sid]
    assert status != "cancelled"


def test_voices_and_inbound_lists(client, auth):
    voices = client.get("/v1/voices", headers=auth).json()
    assert len(voices) == 10 and {"standard", "premium"} == {v["tier"] for v in voices}
    assert client.get("/v1/inbound/messages?status=open", headers=auth).json() == []
    assert client.get("/v1/inbound/missed", headers=auth).json() == []
