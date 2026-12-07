# NATIVE-VOICE-AGENT — VaaniDesk

AI voice-agent SaaS clone: FastAPI + SQLite backend (`clone/backend`) and Vite + React + TypeScript frontend
(`clone/frontend`). Providers run as simulators unless API keys are set, so everything works offline.

## Quick start (verified from a fresh clone)

```bash
# backend — Python 3.12
cd clone/backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python seed.py                       # demo@example.com / demo1234
.venv/bin/uvicorn app.main:app --port 8000     # API docs: http://localhost:8000/docs
.venv/bin/python -m pytest -q                  # backend tests

# frontend — Node 22.6+, in a second terminal
cd clone/frontend
npm install
npm run dev                                    # http://localhost:5173 (proxies /v1 to :8000)
npm run build && npm test
```

Details: [`clone/backend/README.md`](clone/backend/README.md) (API conventions, env vars, real vs simulated),
[`clone/frontend/README.md`](clone/frontend/README.md). Plan and status: [`PLAN.md`](PLAN.md). Review findings:
[`REVIEW.md`](REVIEW.md). Auth: refresh token in an HttpOnly `SameSite=Strict` cookie (access token in memory
only), CSRF-checked cookie refresh/logout, rotating refresh tokens with reuse detection, a 30-day absolute session cap,
`/v1/auth/logout` and `/v1/auth/logout-all` (see the backend README). Plain-http dev on a host other than
`localhost` needs `COOKIE_SECURE=0`. Code map: `graphify-out/GRAPH_REPORT.md` (open `graphify-out/graph.html`).

## CI

`.github/workflows/ci.yml` runs backend `pytest` and frontend `tsc -b`, `npm run build`, `npm test` on every pull
request and on pushes to `main`. GitHub Actions must be enabled for the repository
(Settings → Actions → General → "Allow all actions and reusable workflows"); if a PR shows no checks, start there.
