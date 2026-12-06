# VaaniDesk — backend

FastAPI + SQLAlchemy 2 + SQLite. All API routes live under `/v1`; the public lead-intake URL is also served
without the prefix at `/lead-intake/{slug}`. A background runner inside the API process paces campaigns and
fires scheduled calls.

## Run

Needs Python 3.12 (what CI uses). From the repository root:

```bash
cd clone/backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # once
.venv/bin/python seed.py                                             # demo data (idempotent)
.venv/bin/uvicorn app.main:app --port 8000                           # http://localhost:8000/docs
.venv/bin/python -m pytest -q                                        # behaviour tests (temp DB, fast simulator)
.venv/bin/python scripts/count_routes.py                             # registered route count
```

Demo login: `demo@example.com` / `demo1234` (workspace "Sunrise Realty": 2 employees, a 20-contact campaign with
14 calls made, inbound calls and messages, one business number, ~₹960 credits).

Frontend: `cd ../frontend && npm run dev` (port 5173, proxies `/v1` incl. the WebSocket and `/lead-intake` to 8000).

## API conventions

- Auth: `Authorization: Bearer <access JWT>` from `/v1/auth/login|signup|refresh`, or a workspace API key
  (`opk_…`, created at `/v1/api-keys`, alias `/v1/developer/keys`; the raw key is returned once). API keys can't
  manage API keys.
- Sessions (refresh tokens): `/v1/auth/login|signup` start a session and return `refresh_token`; each
  `POST /v1/auth/refresh` **rotates** it (the presented token is spent, the response carries its successor in the
  same session; response shape unchanged: `access_token`, `refresh_token`, `token_type`, `user`). Clients must store
  the new token and never send a spent one again: replaying a rotated token (or two concurrent refreshes with the
  same token) is treated as theft and revokes that whole session → `401` (`unauthorized`, "reuse detected").
  `POST /v1/auth/logout` `{refresh_token}` revokes that session (always `204`); `POST /v1/auth/logout-all` (Bearer)
  revokes all of the user's sessions → `{"revoked": n}`. Stored server-side in `refresh_tokens` as SHA-256 hashes
  only. Access JWTs stay stateless: they remain valid until `ACCESS_TTL_S` after logout. Refresh tokens issued
  before this change have no server record and are rejected once (users sign in again). There are no
  password-change/reset routes yet; when added they must call `revoke_all_refresh_tokens`.
- Errors: every non-2xx is `{"error": {"code", "message", "request_id"}}` (validation errors add `details`).
  Each response carries `X-Request-ID` (echoed from the request when it's a safe token, generated otherwise).
- Realtime: `ws://host/v1/ws?token=<access JWT or API key>`; events `call.updated`, `campaign.updated`,
  `lead.updated`, `credits.updated`. A bad or missing token is closed with code **4401**. Send `ping` → `pong`.
- Login throttling: 5 failed `/v1/auth/login` attempts per (client IP, email) within 5 minutes → `429`
  (`rate_limited`, `Retry-After`); a successful login clears the count. In-memory, per process.
- Placeholders: `{{name}}`, `{{agent}}`, `{{biz}}` and any contact column (e.g. `{{city}}` from a CSV) are filled
  into the welcome message and script per call; unknown keys render empty. Plain key lookup only.
- Lead intake: `POST /lead-intake/{slug}` with header `X-Lead-Secret` (constant-time compared) and a JSON object
  with `phone` (+ any fields). `202` accepted · `401` no secret · `403` wrong secret · `404` unknown/disabled slug ·
  `422` bad phone/body · `413` body > 64 KB · `429` more than 60 requests/min per slug (in-memory, per process).
- Money is stored as integer paise; 1 credit = ₹1. Calls bill per second (Standard ₹5/min, Premium ₹6.8/min),
  every ledger row is unique on `(workspace, kind, ref_id)` so replays never move money twice, and
  `GET /v1/billing/reconciliation` proves ledger sum == balance.

## Environment

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///<backend>/app.db` | SQLAlchemy URL |
| `JWT_SECRET` | random, persisted to `.jwt_secret` (0600) | Token signing. **Set it in any shared deployment.** |
| `ACCESS_TTL_S` / `REFRESH_TTL_S` | 3600 / 30 days | Token lifetimes (refresh TTL restarts on each rotation) |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated allowed origins |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | Used in intake and recording URLs |
| `RUNNER_ENABLED` | `1` | `0` disables the background campaign/scheduled-call runner (e.g. a read-only API replica) |
| `SIM_TIME_SCALE` | `0.05` | Real seconds per simulated call second (tests use 0.0005) |
| `RUNNER_TICK_S` / `INSTANT_DELAY_S` | 1 / 5 | Runner tick; delay before an instant lead is called |
| `SARVAM_API_KEY` | – | Enables Sarvam STT (Saaras), TTS (Bulbul) and chat LLM |
| `CARTESIA_API_KEY` (+ `CARTESIA_VOICE_ID`) | – | Enables Cartesia Sonic TTS |
| `OPENAI_API_KEY` (+ `OPENAI_MODEL`) | – | Enables OpenAI as an LLM fallback |
| `STT_PROVIDERS` / `LLM_PROVIDERS` / `TTS_TIER_PREFERENCE` | `sarvam` / `sarvam,openai` / see `app/config.py` | Failover order per stage |
| `VOICE_STAGE_TIMEOUT_S` | 8 | Per-provider timeout before failing over |
| `VOICE_SIMULATOR_FALLBACK` | `1` | Append the simulator as the last provider of every chain |
| `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` | `rzp_test_simulated` / – | With a secret set, top-up verify requires a valid Razorpay signature |
| `RAZORPAY_WEBHOOK_SECRET` | – | Enables the signed `POST /v1/billing/razorpay/webhook` |
| `POSTHOG_KEY` / `POSTHOG_HOST` | – / us.i.posthog.com | Onboarding funnel events (fire-and-forget) |
| `ALLOW_PRIVATE_URLS` | unset | `1` lets webhook/custom-API URLs target private/loopback hosts (local dev only; SSRF guard otherwise) |
| `TELEPHONY_PROVIDER` | `simulator` | `twilio`/`plivo` are stubs that only check their env vars |

No secret has a hard-coded value; keys are read from the environment only.

## Real vs simulated

**Real (when keyed / always):**
- Sarvam (STT, TTS, LLM), Cartesia (TTS) and OpenAI (LLM) HTTP adapters behind a `FailoverChain` per stage
  (exception or timeout → next provider; trace recorded per call turn).
- PostHog capture (when `POSTHOG_KEY` is set).
- Razorpay signature verification on top-up verify and on the gateway webhook (when secrets are set);
  idempotent orders (`Idempotency-Key`) and exactly-once crediting.
- Outbound webhooks (deliveries) with HMAC-SHA256 `X-Signature`, SSRF-guarded URLs.
- The credit ledger, per-second billing, reconciliation, statements and PDF invoices.
- Auth (PBKDF2 passwords, JWT access/refresh), API keys (SHA-256 hashed), lead intake, rate limit, WebSocket.

**Simulated:**
- Telephony: dialling is a deterministic simulator (~72% answered); Twilio/Plivo adapters are stubs.
- Conversations without provider keys: scripted caller turns in 7 Indian languages, simulator LLM/TTS.
  Even with keys, the caller side is simulated (no live audio) — only the agent's LLM/TTS turns hit real APIs.
- Telecom KYC (PAN/GST/Aadhaar/DigiLocker), number inventory and purchase (instant approval).
- Google Calendar connect and test bookings.
- Call recordings (a generated tone per turn, served from a signed URL).
- Teaching by image/voice upload (stored as a knowledge note, no OCR/ASR).
- Pipecat real-time pipeline: `app/providers/realtime_pipecat.py` is an outline, not wired into the runner.
- Razorpay order creation (orders are local ids; checkout is a demo modal).

## Known limits

- The ledger lock, the intake rate limiter and the login throttle are per process: run a single API worker with
  SQLite. Behind a reverse proxy, start uvicorn with `--proxy-headers` so throttling sees client IPs.
- Access tokens are not revocable (stateless, 1 h default); only refresh tokens are. A replayed refresh token
  signs out that session (theft detection), so clients must share one in-flight refresh (see `src/lib/auth.ts`).
- Outbound webhook deliveries are attempted once (status and last error are recorded per delivery, no retry queue).
