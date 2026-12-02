import hashlib
import hmac

from app import config


def _balance(client, auth):
    return client.get("/v1/billing", headers=auth).json()["credits_balance"]


def test_topup_order_is_idempotent_per_key_and_verify_credits_once(client, auth):
    key = {"Idempotency-Key": "topup-abc-1", **auth}
    first = client.post("/v1/billing/orders", json={"amount_inr": 500}, headers=key)
    assert first.status_code == 201
    order = first.json()
    assert order["total_inr"] == 590 and order["credits"] == 500  # ₹500 + 18% GST
    assert client.post("/v1/billing/orders", json={"amount_inr": 500}, headers=key).json()["order_id"] == order["order_id"]

    v1 = client.post("/v1/wallet/topup/verify", json={"order_id": order["order_id"]}, headers=auth)
    assert v1.status_code == 200 and v1.json()["credits_balance"] == 550
    v2 = client.post(f"/v1/billing/orders/{order['order_id']}/confirm", json={}, headers=auth)  # replay
    assert v2.status_code == 200 and v2.json()["credits_balance"] == 550

    rec = client.get("/v1/billing/reconciliation", headers=auth).json()
    assert rec == {**rec, "ok": True, "balance_inr": 550, "ledger_inr": 550, "drift_inr": 0, "paid_orders": 1,
                   "paid_orders_without_credit": []}


def test_order_amount_is_validated(client, auth):
    assert client.post("/v1/billing/orders", json={"amount_inr": 5}, headers=auth).status_code == 422


def test_verify_checks_razorpay_signature_when_secret_configured(client, auth, monkeypatch):
    monkeypatch.setattr(config, "RAZORPAY_KEY_SECRET", "rzp_test_secret")
    order = client.post("/v1/billing/orders", json={"amount_inr": 100}, headers=auth).json()
    bad = client.post("/v1/wallet/topup/verify", headers=auth, json={
        "razorpay_order_id": order["order_id"], "razorpay_payment_id": "pay_1", "razorpay_signature": "forged"})
    assert bad.status_code == 400 and _balance(client, auth) == 50

    sig = hmac.new(b"rzp_test_secret", f"{order['order_id']}|pay_1".encode(), hashlib.sha256).hexdigest()
    good = client.post("/v1/wallet/topup/verify", headers=auth, json={
        "razorpay_order_id": order["order_id"], "razorpay_payment_id": "pay_1", "razorpay_signature": sig})
    assert good.status_code == 200 and good.json()["credits_balance"] == 150


def test_cannot_verify_another_workspaces_order(client, auth):
    from conftest import signup
    other = {"Authorization": f"Bearer {signup(client)['access_token']}"}
    order = client.post("/v1/billing/orders", json={"amount_inr": 100}, headers=other).json()
    assert client.post("/v1/wallet/topup/verify", json={"order_id": order["order_id"]}, headers=auth).status_code == 404


def test_statement_by_date_range_balances(client, auth):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()  # statement dates are IST
    s = client.get(f"/v1/billing/statement?from={today}&to={today}", headers=auth).json()
    assert s["opening_balance_inr"] == 0 and s["closing_balance_inr"] == 50 and s["topup_inr"] == 50
    assert client.get("/v1/billing/statement?from=garbage", headers=auth).status_code == 422
