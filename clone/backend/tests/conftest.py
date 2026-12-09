"""HTTP behaviour tests: one temp SQLite DB per session, a fast simulator, no provider keys."""
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="vaanidesk-test-")
# TEST_DATABASE_URL=postgresql+psycopg://… runs the suite on Postgres (CI job); its tables are dropped first.
os.environ.update({
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_tmp}/test.db", "JWT_SECRET": "test-secret-" + uuid.uuid4().hex,
    "SIM_TIME_SCALE": "0.0005", "RUNNER_TICK_S": "0.05", "INSTANT_DELAY_S": "3600", "RUNNER_ENABLED": "1",
    "VOICE_STAGE_TIMEOUT_S": "2", "COOKIE_SECURE": "0",
})
for k in ("SARVAM_API_KEY", "CARTESIA_API_KEY", "OPENAI_API_KEY", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET",
          "POSTHOG_KEY"):
    os.environ.pop(k, None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    if os.environ.get("TEST_DATABASE_URL"):  # a reused server database: start from empty tables
        from sqlalchemy import text

        from app.db import Base, engine
        Base.metadata.drop_all(engine)
        with engine.begin() as conn:  # so startup migrates from scratch instead of trusting a stale version row
            conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    with TestClient(app) as c:  # runs lifespan: migrations (alembic upgrade head) + background runner
        yield c


def signup(client, **over) -> dict:
    body = {"email": f"u{uuid.uuid4().hex[:10]}@example.com", "password": "s3cret-pass", "name": "Test Owner",
            "business_name": "Acme Traders", **over}
    r = client.post("/v1/auth/signup", json=body)
    assert r.status_code == 201, r.text
    return {**r.json(), "email": body["email"], "password": body["password"]}


@pytest.fixture
def auth(client):
    """Headers for a fresh workspace (₹50 welcome credits)."""
    return {"Authorization": f"Bearer {signup(client)['access_token']}"}


@pytest.fixture
def employee(client, auth):
    r = client.post("/v1/employees", json={"name": "Priya", "language": "Hindi", "channel": "bulk",
                                           "script": "Ask about their budget for the new flat."}, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def wait_for(fn, timeout=20.0, every=0.1):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(every)
    raise AssertionError("condition not met in time")
