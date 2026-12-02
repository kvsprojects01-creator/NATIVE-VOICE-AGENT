from conftest import signup


def test_signup_returns_tokens_and_grants_welcome_credits(client):
    s = signup(client)
    me = client.get("/v1/me", headers={"Authorization": f"Bearer {s['access_token']}"})
    assert me.status_code == 200
    assert me.json()["user"]["email"] == s["email"]
    assert me.json()["workspace"]["credits_balance"] == 50


def test_signup_rejects_duplicate_email(client):
    s = signup(client)
    r = client.post("/v1/auth/signup", json={"email": s["email"], "password": "another-pass", "name": "X",
                                             "business_name": "Y"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"


def test_login_with_correct_and_wrong_password(client):
    s = signup(client)
    ok = client.post("/v1/auth/login", json={"email": s["email"], "password": s["password"]})
    assert ok.status_code == 200 and ok.json()["access_token"]
    bad = client.post("/v1/auth/login", json={"email": s["email"], "password": "wrong-password"})
    assert bad.status_code == 401
    err = bad.json()["error"]
    assert err["message"] == "Invalid email or password" and err["request_id"] == bad.headers["X-Request-ID"]


def test_refresh_issues_new_access_token_and_rejects_access_token(client):
    s = signup(client)
    r = client.post("/v1/auth/refresh", json={"refresh_token": s["refresh_token"]})
    assert r.status_code == 200
    me = client.get("/v1/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.status_code == 200
    assert client.post("/v1/auth/refresh", json={"refresh_token": s["access_token"]}).status_code == 401


def test_protected_route_without_token_is_401_with_error_envelope(client):
    r = client.get("/v1/employees")
    assert r.status_code == 401
    assert set(r.json()["error"]) >= {"code", "message", "request_id"}


def test_validation_errors_use_the_error_envelope(client):
    r = client.post("/v1/auth/signup", json={"email": "not-an-email", "password": "x"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


def test_owner_can_rename_workspace(client):
    h = {"Authorization": f"Bearer {signup(client)['access_token']}"}
    r = client.patch("/v1/me", json={"name": "Acme Realty"}, headers=h)
    assert r.status_code == 200 and r.json()["workspace"]["name"] == "Acme Realty"
    assert client.patch("/v1/me", json={"name": ""}, headers=h).status_code == 422
