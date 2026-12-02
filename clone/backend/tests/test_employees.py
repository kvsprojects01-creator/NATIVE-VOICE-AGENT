from conftest import signup


def test_employee_create_read_update_archive(client, auth):
    r = client.post("/v1/employees", json={"name": "Arjun", "language": "Tamil", "voice_id": "P07",
                                           "channel": "inbound"}, headers=auth)
    assert r.status_code == 201
    emp = r.json()
    assert emp["tier"] == "premium"  # P07 is a premium voice
    assert emp["status"] == "draft"

    assert [e["id"] for e in client.get("/v1/employees", headers=auth).json()] == [emp["id"]]

    p = client.patch(f"/v1/employees/{emp['id']}", json={"name": "Arjun K", "welcome_message": "Vanakkam!"},
                     headers=auth)
    assert p.status_code == 200 and p.json()["name"] == "Arjun K"
    assert client.get(f"/v1/employees/{emp['id']}", headers=auth).json()["welcome_message"] == "Vanakkam!"

    assert client.delete(f"/v1/employees/{emp['id']}", headers=auth).status_code == 204
    assert client.get("/v1/employees", headers=auth).json() == []
    assert client.get(f"/v1/employees/{emp['id']}", headers=auth).json()["status"] == "archived"


def test_employee_rejects_unknown_voice_and_language(client, auth):
    assert client.post("/v1/employees", json={"name": "X", "voice_id": "nope"}, headers=auth).status_code == 422
    assert client.post("/v1/employees", json={"name": "X", "language": "Klingon"}, headers=auth).status_code == 422


def test_employees_are_isolated_between_workspaces(client, auth, employee):
    other = {"Authorization": f"Bearer {signup(client)['access_token']}"}
    assert client.get(f"/v1/employees/{employee['id']}", headers=other).status_code == 404
    assert client.patch(f"/v1/employees/{employee['id']}", json={"name": "hijack"}, headers=other).status_code == 404
    assert client.get("/v1/employees", headers=other).json() == []
