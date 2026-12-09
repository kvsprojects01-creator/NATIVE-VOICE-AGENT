# VaaniDesk — backend

FastAPI + SQLAlchemy 2 on SQLite (default: dev, tests) or Postgres (`DATABASE_URL`). All API routes live under `/v1`; the public lead-intake URL is also served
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

## Postgres, Redis and multiple workers

SQLite is the default and needs nothing. For production (or more than one worker) use Postgres and Redis:

```bash
export DATABASE_URL=postgresql://user:pass@host:5432/vaanidesk   # postgres:// works too; psycopg 3 driver
export REDIS_URL=redis://host:6379/0
.venv/bin/python seed.py                                           # optional demo data
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4 \
    --proxy-headers --forwarded-allow-ips=<your proxy's IP>
```

- The schema is migrated at startup (Alembic, see "Database migrations"); workers starting together are serialised
  by a Postgres advisory lock. URL-encode special characters in the password.
- What makes several workers safe:
  - **Ledger**: every balance change locks the workspace row (`SELECT … FOR UPDATE`), so concurrent charges in
    different workers are serialised and can't overdraw or lose updates (SQLite, being single-process, uses a
    process lock instead).
  - **Rate limits** (login throttle, lead-intake limiter): Redis sorted sets shared by all workers when `REDIS_URL`
    is set; keys are SHA-256 hashes (no IP/email in Redis). Without Redis, or during a Redis outage, each worker
    falls back to its own in-process window, so limits multiply by the worker count.
  - **Scheduler**: only one worker runs the campaign/scheduled-call runner, elected by a Postgres advisory lock held
    on a dedicated connection; if that worker dies, another takes over within a tick (`RUNNER_TICK_S`).
  - **Realtime events**: published on a Redis channel and delivered by whichever worker holds the browser's
    WebSocket. Without Redis, a browser only hears events from its own worker.
- `--proxy-headers --forwarded-allow-ips=<proxy IP(s)>`: behind a reverse proxy, uvicorn otherwise sees the proxy's
  address for every request, so the login throttle would lump all users together (and one attacker could lock any
  email). Trust only your proxy's address (never `*` when the API port is reachable directly), and have the proxy
  *overwrite* `X-Forwarded-For` with the client address rather than append to a client-supplied header (see
  `../frontend/deploy/nginx.conf`).
- Tests on Postgres + Redis (what the `backend-postgres` CI job runs; tables in that database are dropped first):
  `TEST_DATABASE_URL=postgresql+psycopg://vd:vd@localhost/vd_test REDIS_URL=redis://localhost:6379/0 .venv/bin/python -m pytest -q`
- Docker Compose (UI behind nginx + API ×2 + Postgres + Redis): see the repository README.

## Database migrations

The schema is managed by Alembic (`alembic/`, `alembic.ini`; revision `0001` is the baseline = the schema as of T14).
The URL comes from `DATABASE_URL` (app config), never from `alembic.ini`, so the CLI and the API migrate the same
database. The API (and `seed.py`) run `app.migrations.upgrade_to_head()` at startup: it takes the schema advisory
lock on Postgres, upgrades to head, and is a no-op when the database is already current.

Changing a model:

```bash
.venv/bin/alembic revision --autogenerate -m "add score to leads"   # writes alembic/versions/<rev>_….py
#   review the generated file by hand: autogenerate misses renames (drop+add), server defaults, data migrations,
#   and on SQLite table changes run in batch mode (copy-and-move)
.venv/bin/alembic upgrade head      # apply it (or just start the API)
.venv/bin/alembic check             # exits non-zero when the models and the migrations differ (CI runs this)
```

Databases made before T15 (by `create_all`, no `alembic_version` table): run `.venv/bin/python -m app.migrations`
(or start the API, which does the same). It compares the database with the baseline; when it matches, it creates any
tables the database predates (e.g. `refresh_tokens`), stamps revision `0001` and upgrades, keeping all data. Any other
difference stops with `LegacySchemaError` listing it; nothing is dropped or recreated. Plain `alembic upgrade head`
refuses such a database (its `CREATE TABLE` fails before anything changes), so use `python -m app.migrations` for it.
Docker Compose runs `python -m app.migrations` as a one-off `migrate` service before the API starts.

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
- Browser sessions (T13): the UI sends `X-VD-Client: web` on every call. Then login/signup/refresh put the refresh
  token **only** in a `vd_refresh` cookie (`HttpOnly; SameSite=Strict; Path=/v1/auth; Secure` unless
  `COOKIE_SECURE=0`, `Max-Age` = the token's remaining life) and the body carries just `access_token`, `token_type`,
  `user` (the UI keeps the access token in memory). `POST /v1/auth/refresh` and `/v1/auth/logout` with no body read
  the cookie. CSRF: a cookie is only accepted with the `X-VD-Client: web` header (a custom header forces a CORS
  preflight that only `CORS_ORIGINS` pass) **and** an `Origin` (or `Referer`) that is in `CORS_ORIGINS` or equals the
  API's own host; otherwise `403` and nothing is spent. A web login/signup from a foreign origin is also `403` (login
  CSRF). Logout, logout-all and any `401` on a web refresh clear the cookie. API clients (no header) keep the body
  flow unchanged: `refresh_token` in the response and in the refresh/logout body, no cookie. A body token sent *with*
  the web header is exchanged for a cookie session (how the UI migrates sessions stored by older builds).
- Absolute session cap: a session (refresh-token family) ends `SESSION_MAX_AGE_S` (default 30 days) after the
  original sign-in, however often it is refreshed. The sign-in time travels in the refresh JWT's signed `sat` claim;
  rotated tokens and the cookie are clamped to it, and a refresh past it revokes the family → `401` "session has
  expired". Tokens from before T13 (no `sat`) count from the family's oldest stored row.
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
| `DATABASE_URL` | `sqlite:///<backend>/app.db` | SQLAlchemy URL; `postgres://…`/`postgresql://…` use psycopg 3 |
| `REDIS_URL` | (unset) | Shared rate limits + realtime event fan-out for multiple workers; unset = in-process |
| `TEST_DATABASE_URL` | (unset) | Tests only: run pytest against this database instead of a temp SQLite file |
| `JWT_SECRET` | random, persisted to `.jwt_secret` (0600) | Token signing. **Set it in any shared deployment.** |
| `ACCESS_TTL_S` / `REFRESH_TTL_S` | 3600 / 30 days | Token lifetimes (refresh TTL restarts on each rotation, capped by `SESSION_MAX_AGE_S`) |
| `SESSION_MAX_AGE_S` | 30 days | Absolute session length from the original sign-in; refresh never extends it |
| `COOKIE_SECURE` | `1` | `Secure` flag on the refresh cookie. Browsers accept Secure cookies on `http://localhost`; set `0` only for plain-http dev on another host |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated explicit origins (`scheme://host[:port]`). Credentials are allowed, so `*` (or any malformed entry) fails at startup. Also the CSRF origin allowlist |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | Used in intake and recording URLs |
| `RUNNER_ENABLED` | `1` | `0` disables the background campaign/scheduled-call runner (e.g. a read-only API replica) |
| `SIM_TIME_SCALE` | `0.05` | Real seconds per simulated call second (tests use 0.0005) |
| `RUNNER_TICK_S` / `INSTANT_DELAY_S` | 1 / 5 | Runner tick; delay before an instant lead is called |
| `SARVAM_API_KEY` | – | Enables Sarvam STT (Saaras v4), TTS (Bulbul v3) and chat LLM |
| `SARVAM_LLM_MODEL` | `sarvam-105b-conversations` | `sarvam-105b*` go to `/v1/chat/completions`, any other model (e.g. `gemma4`) to `/v2/chat/completions` |
| `SARVAM_STREAMING` | `1` | With a Sarvam key, live calls use the realtime STT and TTS WebSockets (batch REST on any stream failure). `0` = batch only |
| `CARTESIA_API_KEY` (+ `CARTESIA_VOICE_ID`) | – | Enables Cartesia Sonic TTS |
| `OPENAI_API_KEY` (+ `OPENAI_MODEL`, `OPENAI_STT_MODEL`) | – / `gpt-4o-mini` / `gpt-transcribe` | Enables OpenAI as the LLM and STT fallback |
| `STT_PROVIDERS` / `LLM_PROVIDERS` / `TTS_TIER_PREFERENCE` | `sarvam,openai` / `sarvam,openai` / see `app/config.py` | Failover order per stage (a provider joins only when its key is set) |
| `VOICE_STAGE_TIMEOUT_S` | 8 | Per-provider timeout before failing over |
| `VOICE_SIMULATOR_FALLBACK` | `1` | Append the simulator as the last provider of every chain |
| `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` | `rzp_test_simulated` / – | With a secret set, top-up verify requires a valid Razorpay signature |
| `RAZORPAY_WEBHOOK_SECRET` | – | Enables the signed `POST /v1/billing/razorpay/webhook` |
| `POSTHOG_KEY` / `POSTHOG_HOST` | – / us.i.posthog.com | Onboarding funnel events (fire-and-forget) |
| `ALLOW_PRIVATE_URLS` | unset | `1` lets webhook/custom-API URLs target private/loopback hosts (local dev only; SSRF guard otherwise) |
| `TELEPHONY_PROVIDER` | `simulator` | `exotel` places real calls (see "Real calls with Exotel" below); `twilio`/`plivo` are stubs |
| `EXOTEL_SID` / `EXOTEL_API_KEY` / `EXOTEL_API_TOKEN` | – | Exotel account SID + API key/token (Basic auth). Required when `TELEPHONY_PROVIDER=exotel` |
| `EXOTEL_SUBDOMAIN` | `api.exotel.com` | `api.in.exotel.com` for Mumbai-region accounts (the wrong one fails auth) |
| `EXOTEL_CALLER_ID` | – | Default ExoPhone (caller ID) for employees without a bound number |
| `EXOTEL_APP_ID` | – | Set to an App Bazaar flow id to dial through that flow ("Connect with flow"); unset = "Connect Voice AI" |
| `EXOTEL_INBOUND_TOKEN` | – | Shared secret in the Voicebot applet URL; inbound calls are refused (503) until it is set |
| `EXOTEL_ALLOWED_IPS` / `EXOTEL_TRUST_FORWARDED` | – / `0` | Optional CIDR allowlist for Exotel webhooks; `1` reads the client IP from `X-Forwarded-For` |
| `EXOTEL_HTTP_TIMEOUT_S` / `EXOTEL_MAX_RETRIES` | 10 / 3 | Exotel REST timeout and attempts (see retry rules below) |
| `EXOTEL_RING_TIMEOUT_S` / `EXOTEL_MAX_CALL_S` / `EXOTEL_RECORD` | 30 / 1800 / `0` | Ring time, hard call cap (also capped by the workspace balance), Exotel recording |
| `VAD_RMS_THRESHOLD` / `VAD_END_SILENCE_MS` / `VAD_MIN_SPEECH_MS` / `BARGE_IN_MS` | 700 / 700 / 250 / 200 | Live-call turn detection and barge-in |

No secret has a hard-coded value; keys are read from the environment only.

## Real vs simulated

**Real (when keyed / always):**
- Sarvam (STT, TTS, LLM), Cartesia (TTS) and OpenAI (LLM, STT) HTTP adapters behind a `FailoverChain` per stage
  (exception, timeout or an empty answer → next provider; trace recorded per call turn), plus Sarvam's streaming
  STT/TTS WebSockets on live calls. Request/response shapes checked against docs.sarvam.ai (Dec 2026) and tested
  with mocked HTTP/WebSockets only — `scripts/live_check.py` is the manual check against the real API.
- PostHog capture (when `POSTHOG_KEY` is set).
- Razorpay signature verification on top-up verify and on the gateway webhook (when secrets are set);
  idempotent orders (`Idempotency-Key`) and exactly-once crediting.
- Outbound webhooks (deliveries) with HMAC-SHA256 `X-Signature`, SSRF-guarded URLs.
- The credit ledger, per-second billing, reconciliation, statements and PDF invoices.
- Auth (PBKDF2 passwords, JWT access/refresh), API keys (SHA-256 hashed), lead intake, rate limit, WebSocket.

**Simulated:**
- Telephony by default: dialling is a deterministic simulator (~72% answered). `TELEPHONY_PROVIDER=exotel`
  switches outbound and inbound calls to Exotel (built against the docs, tested with mocked HTTP only; see below).
  Twilio/Plivo adapters are stubs.
- Conversations without provider keys: scripted caller turns in 7 Indian languages, simulator LLM/TTS.
  Even with keys, simulated (non-Exotel) calls have a scripted caller (no live audio) — only the agent's LLM/TTS
  turns hit real APIs. Live Exotel calls use real caller audio end to end.
- Telecom KYC (PAN/GST/Aadhaar/DigiLocker), number inventory and purchase (instant approval).
- Google Calendar connect and test bookings.
- Call recordings (a generated tone per turn, served from a signed URL).
- Teaching by image/voice upload (stored as a knowledge note, no OCR/ASR).
- Pipecat real-time pipeline: `app/providers/realtime_pipecat.py` is an outline, not wired in (live Exotel calls use
  the built-in bridge in `app/media_bridge.py` instead).
- Razorpay order creation (orders are local ids; checkout is a demo modal).

## Going live: keys, a test number, a tunnel

Nothing below is needed for development or tests: without keys every stage is simulated. To take a real call:

1. **Keys** — put them in the environment of the API process (never in git; `.env` is ignored):
   ```bash
   export SARVAM_API_KEY=sk_...            # dashboard.sarvam.ai → API keys; enables STT/TTS/LLM
   export OPENAI_API_KEY=sk-...            # optional: LLM + STT fallback
   export CARTESIA_API_KEY=... CARTESIA_VOICE_ID=...   # optional: premium-tier TTS
   export VOICE_SIMULATOR_FALLBACK=0       # optional: fail the turn instead of speaking simulator silence
   ```
   Check the keys before wiring telephony (spends a few paise, prints per-stage latency, never runs in CI):
   `.venv/bin/python scripts/live_check.py --language Hindi [--stream]`.
2. **Exotel account + test number** — sign up at my.exotel.com, complete KYC, and ask Exotel to enable
   **Voice Streaming / AgentStream** (Voicebot applet) on the account. The trial ExoPhone works as the test number;
   trial accounts usually only dial numbers you have verified in the dashboard, so verify your own phone first.
   Copy the API key/token and SID from *Settings → API* and the regional subdomain (`api.exotel.com` or
   `api.in.exotel.com`):
   ```bash
   export TELEPHONY_PROVIDER=exotel EXOTEL_SID=... EXOTEL_API_KEY=... EXOTEL_API_TOKEN=...
   export EXOTEL_SUBDOMAIN=api.in.exotel.com EXOTEL_CALLER_ID=0XXXXXXXXXX   # your ExoPhone
   export EXOTEL_INBOUND_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
   ```
3. **Public URL (tunnel)** — Exotel must reach the status callbacks over HTTPS and the media socket over WSS:
   ```bash
   .venv/bin/uvicorn app.main:app --port 8000 &          # note the PID, kill it by PID when done
   ngrok http 8000                                        # or: cloudflared tunnel --url http://localhost:8000
   export PUBLIC_BASE_URL=https://<id>.ngrok-free.app     # restart uvicorn with this set
   curl -s $PUBLIC_BASE_URL/health && curl -s -H "Authorization: Bearer <JWT>" $PUBLIC_BASE_URL/v1/telephony/status
   ```
   Free tunnel URLs change on every restart: update `PUBLIC_BASE_URL` and the Voicebot applet URL each time.
   Exotel expects the socket to be accepted within ~10 s and caps one streaming session at ~60 min.
4. **Exotel flow (App Bazaar)** — create a custom app: **Call Start → Voicebot applet → Hangup**. In the Voicebot
   applet choose the *dynamic URL* option and enter
   `https://<PUBLIC_BASE_URL host>/v1/telephony/exotel/voicebot?t=<EXOTEL_INBOUND_TOKEN>` (leave the sample rate at
   8 kHz). Under *ExoPhones*, install this app on your number, then bind the number to an employee with
   `scripts/bind_exophone.py` (below). Call the ExoPhone: the employee greets you.
   For outbound through the same flow set `EXOTEL_APP_ID=<app id>`; without it outbound uses Connect Voice AI
   (`StreamUrl`) and needs no flow at all.
5. **Watch a call** — the call's `provider_trace` shows each turn's stage, provider (`sarvam-stream`, `sarvam`,
   `openai`, `cartesia`, `simulator`), `latency_ms` and any failover; the transcript turns carry `first_audio_ms`.

## Real calls with Exotel

`TELEPHONY_PROVIDER=exotel` + the `EXOTEL_*` variables above. Web test calls stay simulated; every other call
(campaigns, instant leads, call-number, outbound test call, inbound) goes over Exotel.

**Flow of an outbound call.** The runner calls `POST https://<EXOTEL_SUBDOMAIN>/v1/Accounts/<SID>/Calls/connect.json`
with `From=<customer>`, `CallerId=<employee's ExoPhone or EXOTEL_CALLER_ID>`, `StreamUrl=wss://<PUBLIC_BASE_URL>/v1/telephony/exotel/media/<call_id>?t=<token>`,
`StreamType=bidirectional`, `StatusCallback=https://<PUBLIC_BASE_URL>/v1/telephony/exotel/status/<call_id>?t=<token>`
(`answered` + `terminal`, JSON), `CustomField=<call_id>`, `TimeLimit=<what the balance affords, ≤ EXOTEL_MAX_CALL_S>`.
With `EXOTEL_APP_ID` set it sends `Url=http://my.exotel.com/<SID>/exoml/start_voice/<APP_ID>` instead of the stream
fields, and the flow's Voicebot applet fetches the socket URL from the resolver below. The call is `ringing` until
Exotel reports `answered`/opens the media socket (`in_progress`), and is finalised on the `terminal` callback:
billed per second on `ConversationDuration` (fallback: the bridge's own measurement), exactly once.

**Inbound.** A call to an ExoPhone runs your Exotel flow; its Voicebot applet uses the dynamic URL
`https://<PUBLIC_BASE_URL>/v1/telephony/exotel/voicebot?t=<EXOTEL_INBOUND_TOKEN>`. We look up the dialled number,
route to the employee bound to it and answer `{"url": "wss://…/media/<call_id>?t=…"}` (`404` unbound number,
`402` no credits, `503` inbound not configured). Bind numbers with the operator script (not an API, because all
workspaces share one Exotel account): `.venv/bin/python scripts/bind_exophone.py --workspace <id> --number 0XXXXXXXXXX --employee <id>`
(checks the number against the account's ExoPhones).

**Media bridge** (`app/media_bridge.py`): Exotel's JSON frames (`connected`, `start`, `media`, `dtmf`, `mark`, `stop`)
carry base64 16-bit/8 kHz mono PCM (mu-law and 16/24 kHz also handled). An energy VAD finds caller utterances →
STT → LLM → TTS (each a `FailoverChain`, traced per turn with `latency_ms` and `first_audio_ms`) → replies in
200 ms frames (multiples of 320 bytes, ≥ 3.2 KB) followed by a `mark`. Caller speech while the bot's audio is
still queued sends `clear` (barge-in). With a Sarvam key and `SARVAM_STREAMING=1` the caller's audio goes to
Sarvam's realtime STT socket instead (`wss://api.sarvam.ai/speech-to-text-realtime/ws`, saaras:v4, linear16,
server VAD): `vad.speech_start` while the bot talks triggers the barge-in, `transcript.final` starts the turn; replies
stream from Bulbul's TTS socket (`wss://api.sarvam.ai/text-to-speech/ws`, linear16 @ 8 kHz) as they are synthesised.
A failed handshake, fatal stream error or broken socket switches that direction to the batch path for the rest of
the call and is recorded as a `sarvam-stream` entry in the next trace's `failed` list. The socket closes at the call's credit/time limit or on an unexpected
error (code 1011, error saved on the call), which ends the Exotel leg.

**Security.** Exotel does not sign webhooks, so each per-call URL carries an HMAC token (403 without it), the
inbound URL a shared secret, payloads are size-capped and validated (CallSid format and match, Status/EventType
enums, durations 0–14400), events are deduplicated on `(CallSid, event)` so retries never bill twice, and
`EXOTEL_ALLOWED_IPS` can restrict sources. **Retries:** reads retry on timeouts/429/5xx with exponential backoff;
placing a call retries only when it provably never reached Exotel (connection refused/connect timeout) or was
rejected with 429 — never after a 5xx/read timeout, which could ring the customer twice. A dial error ends the
call as `failed` with no charge (retried within the campaign's attempt limit); missing env fails the call with
`telephony_misconfigured` and pauses its campaign. Calls whose callback never arrives are reconciled every minute
via the Call Details API. `GET /v1/telephony/status` shows the provider and what is missing (no secrets).

Docs used: [Connect Voice AI](https://developer.exotel.com/docs/agentstream/connect-voice-ai),
[Connect to flow](https://developer.exotel.com/docs/voice-v1/api-reference/connect-to-flow),
[StatusCallback](https://developer.exotel.com/docs/voice-v1/api-reference/status-callback),
[Stream & Voicebot applet](https://developer.exotel.com/docs/agentstream/stream-voicebot-applet),
[Auth & webhooks](https://developer.exotel.com/docs/references/authentication),
[ExoPhones](https://developer.exotel.com/docs/exophones/api-reference/list-numbers). Not confirmed without an
account: whether `connect` needs the `.json` suffix, the accepted array syntax for `StatusCallbackEvents` in a
urlencoded body, the exact query fields of the Voicebot dynamic-URL GET (`CallFrom`/`CallTo` vs `From`/`To` — both
are read), and the REST hangup for a stream leg (we close the socket instead).

## Known limits

- Multiple workers need Postgres + Redis (see "Postgres, Redis and multiple workers"); with SQLite run one worker.
  Behind a reverse proxy, start uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy>` so throttling sees
  client IPs.
- On a scheduler hand-over, the new leader's `recover()` marks every simulated call still `queued/ringing/in_progress`
  as interrupted, including any a *living* worker started via "call now" in the last seconds (no per-worker owner
  column). Rare (leader death only) and visible (status `failed`, error `interrupted`).
- Access tokens are not revocable (stateless, 1 h default); only refresh tokens are. A replayed refresh token
  signs out that session (theft detection), so clients must share one in-flight refresh (see `src/lib/auth.ts`).
- Live Exotel calls keep per-process state (open media sessions, the inbound/finalise locks): with
  `TELEPHONY_PROVIDER=exotel`, run one API worker until those move to the database.
- Outcome of a live call is a keyword heuristic over the caller's words (no extra LLM call); unclear → `not_interested`.
- Outbound webhook deliveries are attempted once (status and last error are recorded per delivery, no retry queue).
