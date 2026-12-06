import seed


def test_seed_is_idempotent_and_demo_user_can_log_in(client):
    assert seed.seed() is True  # fresh per-session test DB
    assert seed.seed() is False  # second run is a no-op
    r = client.post("/v1/auth/login", json={"email": seed.EMAIL, "password": seed.PASSWORD})
    assert r.status_code == 200 and r.json()["access_token"]
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/v1/billing/reconciliation", headers=headers).json()["ok"] is True
