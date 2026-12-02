import pytest


@pytest.fixture
def hook(client, auth, employee):
    r = client.post(f"/v1/employees/{employee['id']}/lead-webhook", headers=auth)
    assert r.status_code == 201
    return r.json()


def test_valid_secret_is_accepted_and_creates_a_hot_lead(client, auth, hook):
    r = client.post(f"/lead-intake/{hook['slug']}", headers={"X-Lead-Secret": hook["secret"]},
                    json={"name": "Ravi", "phone": "98480 22338", "city": "Pune"})
    assert r.status_code == 202
    leads = client.get("/v1/leads", headers=auth).json()
    lead = next(l for l in leads if l["id"] == r.json()["lead_id"])
    assert lead["phone"] == "+919848022338" and lead["priority"] == "hot" and lead["fields"]["city"] == "Pune"
    queue = client.get("/v1/instant/queue", headers=auth).json()
    assert [q["lead_id"] for q in queue] == [lead["id"]]


def test_intake_is_also_served_under_v1(client, hook):
    r = client.post(f"/v1/lead-intake/{hook['slug']}", headers={"X-Lead-Secret": hook["secret"]},
                    json={"phone": "+919000000001"})
    assert r.status_code == 202


def test_missing_secret_is_401_and_wrong_secret_is_403(client, hook):
    url = f"/lead-intake/{hook['slug']}"
    assert client.post(url, json={"phone": "9000000002"}).status_code == 401
    r = client.post(url, headers={"X-Lead-Secret": hook["secret"] + "x"}, json={"phone": "9000000002"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "forbidden"


def test_rotated_secret_invalidates_the_old_one(client, auth, employee, hook):
    new = client.post(f"/v1/employees/{employee['id']}/lead-webhook/rotate-secret", headers=auth).json()["secret"]
    url = f"/lead-intake/{hook['slug']}"
    assert client.post(url, headers={"X-Lead-Secret": hook["secret"]}, json={"phone": "9000000003"}).status_code == 403
    assert client.post(url, headers={"X-Lead-Secret": new}, json={"phone": "9000000003"}).status_code == 202


def test_bad_phone_is_422_and_unknown_slug_is_404(client, hook):
    r = client.post(f"/lead-intake/{hook['slug']}", headers={"X-Lead-Secret": hook["secret"]}, json={"phone": "abc"})
    assert r.status_code == 422
    assert client.post("/lead-intake/doesnotexist", headers={"X-Lead-Secret": "x"},
                       json={"phone": "9000000004"}).status_code == 404


def test_intake_is_rate_limited_per_slug(client, hook):
    url = f"/lead-intake/{hook['slug']}"
    codes = [client.post(url, headers={"X-Lead-Secret": "guess"}, json={"phone": "9000000005"}).status_code
             for _ in range(61)]
    assert codes[:60] == [403] * 60
    assert codes[60] == 429
