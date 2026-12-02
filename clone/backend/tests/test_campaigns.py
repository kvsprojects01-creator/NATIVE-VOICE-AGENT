import math

from conftest import wait_for

STANDARD_PAISE_PER_MIN = 500  # ₹5/min, billed per second


def test_launched_campaign_calls_every_contact_and_charges_credits(client, auth, employee):
    contacts = [{"phone": f"98765432{i:02d}", "name": f"Lead {i}"} for i in range(5)]
    r = client.post("/v1/campaigns", headers=auth, json={
        "name": "Flat enquiries", "employee_id": employee["id"], "contacts": contacts,
        "calling_window": None, "concurrency": 5, "retry_enabled": False})
    assert r.status_code == 201, r.text
    camp = r.json()
    assert camp["import_summary"]["added"] == 5

    assert client.post(f"/v1/campaigns/{camp['id']}/launch", headers=auth).json()["status"] == "running"
    done = wait_for(lambda: (c := client.get(f"/v1/campaigns/{camp['id']}", headers=auth).json())["status"]
                    == "completed" and c)
    assert done["progress_pct"] == 100

    calls = client.get(f"/v1/calls?campaign_id={camp['id']}", headers=auth).json()
    assert len(calls) == 5 and all(c["status"] == "completed" for c in calls)
    for c in calls:  # per-second billing at the standard rate, rounded up to the paisa
        assert round(c["cost_inr"] * 100) == math.ceil(c["duration_s"] * STANDARD_PAISE_PER_MIN / 60)

    assert {c["outcome"] for c in calls} & {"interested", "callback", "not_interested"}, "some calls connect"
    spent = sum(c["cost_inr"] for c in calls)
    assert spent > 0
    balance = client.get("/v1/billing", headers=auth).json()["credits_balance"]
    assert balance == round(50 - spent, 2)
    assert client.get("/v1/billing/reconciliation", headers=auth).json()["ok"] is True


def test_campaign_cannot_launch_without_contacts(client, auth, employee):
    camp = client.post("/v1/campaigns", headers=auth, json={"name": "Empty", "employee_id": employee["id"]}).json()
    r = client.post(f"/v1/campaigns/{camp['id']}/launch", headers=auth)
    assert r.status_code == 409


def test_calling_window_null_means_any_time_and_omitted_gets_default(client, auth, employee):
    base = {"name": "W", "employee_id": employee["id"]}
    explicit = client.post("/v1/campaigns", headers=auth, json={**base, "calling_window": None}).json()
    assert explicit["calling_window"] is None
    omitted = client.post("/v1/campaigns", headers=auth, json=base).json()
    assert omitted["calling_window"] == "09:00-21:00"
