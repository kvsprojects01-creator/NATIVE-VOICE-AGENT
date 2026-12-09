# VaaniDesk / NATIVE-VOICE-AGENT — Implementation Plan

Integration branch: `main` (initial commit c047ec1). From here on: one branch per task
(`agent/<role>/<task-id>`), TDD, PR to `main`, separate reviewer pass, merge after checks.
No secrets, no .env, no DB files committed. Mock providers in tests.

## Roles (run serially by Hark)
lead (architect) · backend · frontend · qa · reviewer (devops)

## Todo

| ID | Role | Task | Done when |
|----|------|------|-----------|
| T1 | qa | Backend test baseline: run pytest, record failures | failures listed in this file |
| T2 | backend | Fix backend until pytest is green; app boots via uvicorn; seed.py runs; /v1/auth/login works with demo user | `pytest -q` passes, curl login 200 |
| T3 | backend | Route inventory: dump `app.routes` to `clone/backend/ROUTES.md` | file committed |
| T4 | frontend | Reconcile `src/lib/api.ts` with real routes (billing topup/confirm, numbers, inbound, api-keys, WS close codes) | `tsc -b`, `npm run build`, `npm test` pass |
| T5 | devops | CI: GitHub Actions workflow running backend pytest + frontend tsc/build/test | workflow green on PR |
| T6 | qa | Acceptance smoke: both servers up, `scripts_smoke.py` screenshots, key flows (signup/login, create agent, test call sim, campaign, leads CSV, billing sim) | screenshots in clone/screenshots, results in this file |
| T7 | reviewer | Code review (ECC code-reviewer + mattpocock code-review), fix blockers | review notes in REVIEW.md |
| T8 | lead | Graphify map of clone/, README run instructions verified, final report | README steps reproduce |
| T9 | backend | Refresh-token rotation + revocation (deferred in REVIEW.md): server-side `refresh_tokens` table, rotate on refresh, family revoke on reuse, logout + logout-all; frontend stores rotated token with a single in-flight refresh | pytest ×3 green, `tsc -b`/build/`npm test` green, acceptance 8/8, draft PR |
| T10 | backend | Exotel telephony provider: `ExotelTelephony` (env-only config, `TELEPHONY_PROVIDER=exotel`, simulator stays default), outbound placement, signed StatusCallback webhook with CallSid dedupe and status mapping, inbound Voicebot resolver routing to the employee bound to the ExoPhone, bidirectional media WebSocket bridged into STT→LLM→TTS with barge-in/clear, retries only for idempotent calls, clean ends on provider errors | pytest ×3 green with mocked Exotel HTTP + fake WS frames, ROUTES.md regenerated, draft PR stacked on #9 |
| T11 | backend | Sarvam live readiness: verify STT/TTS/LLM request+response shapes against current docs and fix mismatches; streaming STT/TTS clients wired into the media bridge with batch fallback; FailoverChain per stage with per-turn latency; `scripts/live_check.py` (manual, opt-in); README for keys, Exotel test number, tunnel and Exotel flow setup | pytest ×3 green with mocked HTTP/WS, draft PR stacked on T10 |
| T12 | backend | Restrict `POST /v1/auth/logout-all` to real user logins (JWT access token): workspace API keys (`opk_…`) get 403 with a clear error and revoke nothing | pytest ×3 green, draft PR stacked on #11 |
| T13 | backend | Browser auth via cookies: refresh token in an HttpOnly/Secure(env)/SameSite=Strict cookie scoped to `/v1/auth`, access token in memory only; CSRF (custom header + Origin) on cookie refresh/logout; logout(-all) clear the cookie; body flow kept for API clients; CORS explicit origins only; absolute session cap `SESSION_MAX_AGE_S`; frontend migrates/clears localStorage, restores the session on load, Web Locks + fallback lock, WS keeps 4401 sign-out | pytest ×3 green, `tsc -b`/build/`npm test` green, acceptance 8/8, draft PR stacked on #12 |
| T14 | backend | Postgres-ready + multi-worker safe: DB layer on Postgres via `DATABASE_URL` (SQLite default), no SQLite-only SQL, CI job with a Postgres service; rate limiter + login throttle on Redis (`REDIS_URL`, in-process fallback), ledger serialised by Postgres row/advisory locks; README `--proxy-headers` + docker-compose (api, postgres, redis, frontend) | pytest ×3 green on SQLite + Postgres, CI green, draft PR stacked on T13 |
| T15 | backend | Alembic migrations: baseline revision of the T14 schema, startup `upgrade_to_head()` instead of `create_all` (advisory lock, legacy `create_all` DBs verified + stamped, never dropped), CI drift check (`alembic upgrade head && alembic check`) on SQLite + Postgres, Compose `migrate` one-off, docs | pytest ×3 green on SQLite + Postgres, CI green, draft PR stacked on T14 |
| T16 | devops | CI off the deprecated Node 20 actions: bump `actions/checkout`, `actions/setup-python`, `actions/setup-node` in `.github/workflows/ci.yml` to their current released majors that run on Node 24 (verified from each action's GitHub releases + `action.yml`); no other job changes | all three CI jobs green, no "Node.js 20 is deprecated" annotation, draft PR stacked on #15 |

## Status log
(updated per task)

### T1 (qa) — backend test baseline — 2026-12-02 23:10 IST
- Command: `cd clone/backend && .venv/bin/python -m pytest -q` → **1 failed, 35 passed** (36 tests, ~23 s). App imports and boots under TestClient; all routers load.
- Failure: `tests/test_campaigns.py::test_launched_campaign_calls_every_contact_and_charges_credits` — campaign stays `running`, zero calls placed.
  - Root cause: the test posts `"calling_window": null` (meaning "any time"), but `Campaign.calling_window` has an ORM column default `"09:00-21:00"`, and SQLAlchemy applies a column default when the attribute is set to `None` on insert. So the campaign silently gets a 09:00–21:00 IST window; the runner skips it outside those hours. The test is wall-clock dependent (passes in daytime IST, fails at night). The frontend renders `null` as "any time", so the API contract is: explicit `null` = no window.
- Warnings: StarletteDeprecationWarning (httpx TestClient) — harmless.

### T2 (backend) — pytest green, boots, seeds, login — 2026-12-02 23:20 IST
- TDD: added `test_calling_window_null_means_any_time_and_omitted_gets_default` (failed first), then fixed: removed the ORM default on `Campaign.calling_window` (null = any time) and apply `DEFAULT_WINDOW = "09:00-21:00"` in `create_campaign` only when the client omits the field. Seed campaign now sets its window explicitly. No schema change (column already nullable).
- Added `tests/test_seed.py`: seed runs, second run is a no-op, demo user logs in, ledger reconciles.
- `.venv/bin/python -m pytest -q` → **38 passed** (×3 runs, ~3 s; the previously-failing campaign test no longer depends on wall-clock time).
- Fresh DB: `DATABASE_URL=sqlite:////tmp/vd_t2.db .venv/bin/python seed.py` → seeded (₹959.94, 18 calls, 18 leads); re-run → "nothing to do".
- `uvicorn app.main:app --port 8010` (background) → `/health` 200; `POST /v1/auth/login` demo → 200 with access_token; wrong password → 401 error envelope; `/v1/billing` with token → 200.

### T3 (backend) — route inventory — 2026-12-02 23:30 IST
- New `clone/backend/scripts/dump_routes.py` writes `clone/backend/ROUTES.md` (method, full path, module, handler). It flattens FastAPI 0.165's nested `_IncludedRouter`s (plain `app.routes` only shows `/health`) and skips private `/__…` paths.
- New `tests/test_routes_doc.py` fails when ROUTES.md drifts from the live app.
- Result: **185 HTTP operations + 1 WebSocket (`/v1/ws`)**, matches `scripts/count_routes.py` (190 route objects incl. docs).
- `pytest -q` → **39 passed**.
- Notes for T4: current user is `/v1/me` (alias `/v1/accounts/me`; there is no `/v1/auth/me`); top-up is `/v1/billing/orders` + `/v1/billing/orders/{id}/confirm` (aliases `/v1/wallet/topup/order|verify`); API keys `/v1/api-keys` (alias `/v1/developer/keys`).

### T4 (frontend) — reconcile api.ts with real routes — 2026-12-02 23:45 IST
- Audit (against T3's ROUTES.md + live responses from the seeded backend): every path in `src/lib/api.ts` already matched a real route — top-up is `POST /v1/billing/orders` (+ `Idempotency-Key`) → `POST /v1/billing/orders/{id}/confirm`; numbers/KYC/channels, inbound messages/done/missed and `/v1/api-keys` (create returns `key` once, revoke `DELETE` → 204) match in method, path, body and response shape. No path edits were needed.
- TDD: new `src/lib/api.contract.test.ts` (failed first: `./ws.ts` missing) parses every RTK Query endpoint (expanding `${action}`/`${step}` unions — 100+ method+path pairs) plus literal `/v1/...` download/refresh URLs and asserts each exists in `clone/backend/ROUTES.md`; also asserts the backend's only WebSocket close code is 4401 and the UI treats it as auth failure. Mutation check: renaming the order route to `/billing/topup` or the key revoke to PATCH makes it fail.
- WS close-code fix: new `src/lib/ws.ts` (`WS_CLOSE`, `isAuthClose`, `backoffMs`); `realtime.ts` now signs out (`tokens.clear()`) when the server closes with 4401/1008 and the token refresh fails, instead of reconnecting forever with a dead token.
- `npm test` now runs all `src/**/*.test.ts` via `node --test` (csv + contract: 6 pass).
- `npx tsc -b` ✅ · `npm run build` ✅ (37 s) · `npm test` ✅ 6/6.

### T5 (devops) — CI workflow — 2026-12-02 23:55 IST
- `.github/workflows/ci.yml`: on `pull_request`, push to `main`, manual dispatch. Jobs: **backend** (Python 3.12, `pip install -r requirements.txt`, `python -m pytest -q`) and **frontend** (Node 22, `npm ci && npx tsc -b && npm run build && npm test`). Read-only token, 15-min timeouts, superseded runs cancelled.
- CI result: ✅ green. (Update 2026-12-06, T8: the GitHub API shows the `CI` workflow `active`; run
  [46937980027](https://github.com/kvsprojects01-creator/NATIVE-VOICE-AGENT/actions/runs/46937980027) on PR #6
  (head 01085b9) passed both jobs. PRs #1–#5 have no runs. Not blocked: Actions are enabled on the repo.)

### T6 (qa) — acceptance smoke — 2026-12-03 00:15 IST
- Setup: fresh DB `DATABASE_URL=sqlite:////tmp/vd_t6.db` + `seed.py`; `uvicorn app.main:app --port 8000` and `npx vite --port 5173` in the background (simulator providers, no keys); Playwright Chromium headless shell (needed `apt-get install libatk1.0-0 libxcomposite1 libxdamage1 libatspi2.0-0` in this sandbox).
- `scripts_smoke.py http://127.0.0.1:5173 ../screenshots` → 19 screenshots (desktop ×16, mobile ×3), **0 console errors, 0 API ≥400**.
- New `clone/frontend/scripts_acceptance.py` drives the real UI and exits non-zero on any failed step, console error or API ≥400. Result **8/8 steps pass**:
  1. sign up via UI (₹50 welcome credits) 2. log out + log in via UI 3. hire an employee through the 3-step wizard
  4. web test call → simulated call completes (≈72 s simulated, outcome recorded) 5. campaign from a CSV upload (5 valid rows + 1 invalid dropped), all days 00:00–23:59, launch → completed, 5/5 called, 100% progress, ₹≈30 spent
  6. Export CSV downloads header + 5 contacts 7. 5 leads from the campaign show up (contacted/qualified) 8. add ₹500 credits via simulated checkout → balance +500, `/billing/reconciliation` ok.
- **Bug found and fixed (TDD)**: the employee **Test** tab crashed to a blank page in current Chrome — `useEffect(() => el.scrollIntoView(...))` returned the Promise that Chrome's `scrollIntoView` now returns, and React called it as the cleanup. New `src/lib/effects.test.ts` (failed first) bans expression-bodied effects; fixed `EmployeeDetail.tsx` and `Shell.tsx`. `npm test` 7/7, `tsc -b` ok.
- Screenshots: `clone/screenshots/accept-01…08-*.png` (new) + refreshed `desktop-*.png`, `mobile-*.png`.
- UX issues seen (not fixed here, see REVIEW.md): the Test-call result card shows "Queued" with a "Test call finished" toast and never updates; the chat preview shows a raw `{{name}}` placeholder in the welcome line; the employee header shows the "Draft" badge twice.

### T7 (reviewer) — code review + fixes — 2026-12-06 IST
- Branch `agent/reviewer/T7` (stacked on #6), draft PR #7. Findings and deferrals in `REVIEW.md`.
- TDD fixes: **HIGH** `{{placeholders}}` in welcome/script now filled from contact data (`render_placeholders`, key
  lookup only, unknown → empty) and `_run_call` passes all CSV columns; **HIGH** UI contact uploads stored extra
  columns as a stringified `vars` dict — now flattened; **MEDIUM** login throttling (5 failures / 5 min per IP+email
  → 429 envelope) and send-time SSRF re-check for webhook deliveries. Test tab card follows the call live; single
  Draft badge. Refresh-token rotation deferred (needs schema/migrations).
- `pytest -q` → **49 passed** · `tsc -b` ✅ · `npm run build` ✅ · `npm test` 7/7 · `scripts_acceptance.py` **8/8**
  (fresh seeded DB, 0 console errors, 0 API ≥400; campaign calls now carry `city` from the CSV).

### T8 (lead) — graph, README verification, final status — 2026-12-06 IST
- `graphify update clone` → 1173 nodes, 3823 edges, 66 communities (`graphify-out/`, cache ignored).
- README verified by following it in a fresh clone of `agent/reviewer/T7` in `/tmp`: venv + `pip install`, `seed.py`
  (re-run is a no-op), `uvicorn` → `/health`, `/docs` 200, demo login 200; `npm install`, `npm run build`, `npm test`
  7/7, `npm run dev` → 5173 serves and proxies `/v1/auth/login` (200). Fixes: Python 3.12 / Node 22.6+ stated,
  frontend `npm test` description updated, login throttle + placeholders documented, new root `README.md` with
  quick start and a CI note (Actions must be enabled in Settings → Actions → General).
- Fresh-clone runs exposed a flaky test (1 in ~11 runs): `test_scheduled_call_can_be_cancelled_but_not_twice`
  raced the runner after `retry` (re-queued to run now, 50 ms tick). Test now asserts "no longer cancelled".
  10/10 runs green after.
- Remaining risks: see `REVIEW.md` (refresh-token revocation, localStorage tokens, single-worker limits).

### T9 (backend) — refresh-token rotation and revocation — 2026-12-06 IST
- Branch `agent/backend/T9` from `origin/agent/lead/T8` (stacked on draft PR #8).
- TDD: `tests/test_refresh_tokens.py` (9 tests) written first; all failed for the intended reasons (no rotation,
  no `RefreshToken` model, `/auth/logout(-all)` 404, 4/4 concurrent refreshes succeeded, no `refresh_tokens` table
  after `create_all`). Then implemented:
  - `RefreshToken` model / `refresh_tokens` table: `id` (= JWT `jti`), `user_id`, `family_id`, `token_hash`
    (sha256, never the raw token), `created_at`, `expires_at`, `revoked_at`, `replaced_by`. New table, so the
    existing `create_all` adds it to old DBs (test with an old-schema DB + manual check on a copy of `app.db`:
    table added, 1 user / 18 calls intact, login → refresh → replay = 200/200/401).
  - `/v1/auth/refresh` rotates (conditional UPDATE spends the token, successor in the same family); a replayed
    rotated token revokes the family → 401 envelope "reuse detected"; a token revoked by logout → 401 "signed out".
    Tokens without a server record (pre-T9) → 401. Response shape unchanged.
  - `POST /v1/auth/logout` (revokes the presented token's session, always 204) and `POST /v1/auth/logout-all`
    (Bearer, `{"revoked": n}`). No password change/reset routes exist, so nothing else to hook.
  - Expired rows of a user are pruned whenever a new token is issued for that user.
- Frontend (`src/lib/auth.ts`): single in-flight refresh already existed; added a stale-401 skip (callers pass the
  access token they sent), a cross-tab Web Lock, and `logout()` (sign-out button now revokes server-side).
  New `src/lib/auth.test.ts` (5); the new cases failed first, and mutation checks (removing the single-flight guard
  or the stale guard) make it fail. Contract test now reads the `method:` of literal `fetch('/v1/…')` calls.
- `ROUTES.md` regenerated: 187 HTTP operations (+ `/v1/auth/logout`, `/v1/auth/logout-all`) + 1 WebSocket.
- `.venv/bin/python -m pytest -q` → **58 passed** ×3 · `npx tsc -b` ✅ · `npm run build` ✅ · `npm test` **12/12**.
- `scripts_acceptance.py` **8/8** (fresh seeded DB, 0 console errors, 0 API ≥400), plus a browser check: with an
  expired access token, a page load's burst of 401s caused exactly **1** `/auth/refresh` and the rotated token was
  stored; the Sign out button sent `POST /auth/logout` (204) and the token then got 401.

### T10 (backend) — Exotel telephony provider — 2026-12-06 IST
- Branch `agent/backend/T10` from `origin/agent/backend/T9` (stacked on draft PR #9). No keys exist: built against the
  official docs, configured only from env (`EXOTEL_SID/API_KEY/API_TOKEN/SUBDOMAIN/CALLER_ID/APP_ID/INBOUND_TOKEN`,
  `PUBLIC_BASE_URL`), every Exotel request in tests served by `httpx.MockTransport`; no real calls were made.
- TDD: `tests/test_exotel.py` (33 tests) written first; collection failed (no `media_bridge`/`exotel`/`audio` modules),
  then implemented:
  - `app/providers/exotel.py`: REST client (Basic auth, regional subdomain, `Calls/connect.json`, Call Details,
    v2_beta ExoPhones) and `ExotelTelephony` (`realtime = True`). "Connect Voice AI" (`StreamUrl` + `StreamType=bidirectional`)
    by default, "Connect with flow" (`Url=…/exoml/start_voice/<APP_ID>`) when `EXOTEL_APP_ID` is set. Retries with
    exponential backoff + jitter: reads on timeout/429/5xx; call placement only on connect errors/429 (a 5xx or read
    timeout is not retried: it could ring the customer twice).
  - `app/live_calls.py`: placing (`TimeLimit` = what the balance affords), webhook events, inbound/flow resolver,
    finalisation and reconciliation. Status map: queued/ringing→ringing, in-progress/answered→in_progress,
    completed→completed + conversation outcome, busy→busy, no-answer/canceled→no_answer, failed→failed (all with
    `ended_by=network`, no charge). Billing on `ConversationDuration` through the idempotent ledger behind an atomic claim
    (`ended_at` stamp), so duplicate callbacks, the bridge and the reconciler can never bill twice.
  - `provider_events` table (new table → `create_all` adds it) unique on (provider, CallSid, event): duplicates → `200 {"duplicate": true}`.
  - `app/routers/telephony.py`: `POST /v1/telephony/exotel/status/{call_id}?t=` (per-call HMAC token since Exotel
    doesn't sign webhooks; optional `EXOTEL_ALLOWED_IPS`; 64 KB cap; CallSid format + match, Status/EventType enums,
    duration 0–14400), `GET|POST /v1/telephony/exotel/voicebot?t=<EXOTEL_INBOUND_TOKEN>` (dynamic Voicebot URL → `{"url": wss…}`;
    inbound routed by the dialled ExoPhone to its bound employee, retried GETs return the same call),
    `WS /v1/telephony/exotel/media/{call_id}?t=`, `GET /v1/telephony/status` (provider + missing env, no secrets).
  - `app/media_bridge.py` + `app/providers/audio.py`: Exotel frames (connected/start/media/dtmf/mark/stop), PCM16 8 kHz
    (+ mu-law, 16/24 kHz), energy VAD → STT → LLM → TTS FailoverChains (trace + `latency_ms`/`first_audio_ms` per turn),
    replies in 200 ms frames (×320 bytes, ≥3.2 KB) + `mark`; caller speech while audio is queued → `clear` and the reply
    is cancelled. Wrong CallSid → close 4403, bad token → 4401, unexpected error → 1011 with the error saved; credit/time
    cap closes the socket (ends the Exotel leg).
  - `services._run_call`: realtime providers hand off to `place_live_call`; missing env → call `failed`
    (`telephony_misconfigured`) and its campaign pauses (no silent simulation); `failed` outcome is retryable within
    the campaign's attempt limit. `runner.recover()` leaves live Exotel calls alone; the runner reconciles stale ones
    every 60 s via Call Details.
  - `scripts/bind_exophone.py`: operator-only binding of an ExoPhone to a workspace/employee (verified against the
    account's ExoPhones). Not an API route because all workspaces share one Exotel account.
- `ROUTES.md` regenerated: 191 HTTP operations + 2 WebSockets (`dump_routes.py` now documents the media socket's auth).
- Boot check: `uvicorn` with `TELEPHONY_PROVIDER=exotel` + fake creds on a temp DB → `/health` 200, `/v1/telephony/status`
  shows exotel/connect_voice_ai, forged status callback → 403; server killed by PID.
- Unverified until a real account: `.json` suffix on connect, `StatusCallbackEvents[]` syntax in urlencoded bodies,
  exact query fields of the Voicebot dynamic-URL GET, and hangup via socket close. Frontend untouched (the status
  endpoint exists for a later indicator).


### T11 (backend) — Sarvam live readiness — 2026-12-07 IST
- Branch `agent/backend/T11` from `agent/backend/T10` (ddc4ff6; stacked on draft PR #10). PR #10 CI checked first:
  both jobs green on ddc4ff6 (backend pytest, frontend tsc/build/test), no commit statuses; no fix needed.
- Docs re-read (docs.sarvam.ai, Dec 2026): REST STT/TTS, chat v1/v2, realtime STT and TTS WebSockets; OpenAI
  `/v1/audio/transcriptions`. `tests/test_sarvam.py` (written first) matched the docs, so no test was changed.
- Fixes found against the docs (`app/providers/voice_ai.py`): every HTTP call goes through `_client()` with a
  module `_transport` hook (tests inject `httpx.MockTransport`); TTS sends `output_audio_codec: wav` and drops a
  speaker the model doesn't have (`BULBUL_V3_SPEAKERS` = the 37 v3 names, v4-flash takes `<name>_<lang>_<style>`;
  a mismatch is a 400 at Sarvam); chat routes `sarvam-105b*` to `/v1/chat/completions` and other models (e.g.
  `gemma4`) to `/v2`, and sends `reasoning_effort: null` on `sarvam-105b` (reasoning is on by default there);
  an empty LLM/TTS answer raises `EmptyReply` so the FailoverChain moves on; new `OpenAISTT` (default
  `gpt-transcribe`; `gpt-4o-*-transcribe` are deprecated) — STT order is now `sarvam,openai` (+ simulator).
- New `app/providers/sarvam_stream.py`: `SarvamStreamingSTT` (`wss://api.sarvam.ai/speech-to-text-realtime/ws`,
  saaras:v4, linear16, `endpointing=vad`, `audio_input`/`end`, events → `SttEvent`, fatal `error` → `StreamError`)
  and `SarvamStreamingTTS` (`wss://api.sarvam.ai/text-to-speech/ws?model=…&send_completion_event=true`,
  `config`/`text`/`flush`, linear16 @ 8 kHz chunks until `final`, `error` → `StreamError`, per-message timeout).
- `app/media_bridge.py`: behind `SARVAM_API_KEY` + `SARVAM_STREAMING` (default `1`), caller audio goes to the STT
  socket; server `vad.speech_start` while the bot talks → `clear` (barge-in), `transcript.final` → LLM turn; replies
  stream from the TTS socket as they arrive (premium tier keeps the batch chain, Cartesia first). Any stream failure
  switches that direction to energy VAD / REST for the rest of the call and is recorded as a `sarvam-stream` entry in
  the next trace's `failed`. `websockets>=13.0` added to requirements (17.4 already installed via uvicorn[standard]).
- `scripts/live_check.py`: manual TTS→STT→LLM round trip (+ `--stream` for both sockets) printing per-stage ms;
  exits 0 with a note without `SARVAM_API_KEY`, refuses to run when `CI` is set. Never run here (no key, no paid calls).
- README: env table, "Going live" (keys, Exotel test number, ngrok/cloudflared tunnel for `PUBLIC_BASE_URL`, App Bazaar
  Call Start → Voicebot (dynamic URL) → Hangup, ExoPhone binding), streaming in the media bridge section.
- `.venv/bin/python -m pytest -q` → **120 passed** ×3 (29 new in test_sarvam). Routes unchanged (ROUTES.md identical).
  Boot check with a fake key + `TELEPHONY_PROVIDER=exotel`: `/health` 200, stream factories resolve; server killed by PID.
- Unverified without real keys: live latency, Sarvam's actual handshake/close behaviour and chunk sizes, whether
  8 kHz realtime STT accuracy is acceptable on phone audio, OpenAI fallback quality for Indian languages, and the
  Exotel items listed under T10.
- CI: draft PR #11, run [47803780612](https://github.com/kvsprojects01-creator/NATIVE-VOICE-AGENT/actions/runs/47803780612)
  on head 6094f7f → ✅ success (backend pytest + frontend tsc/build/test); no fix needed.

### T12 (backend) — logout-all for user logins only — 2026-12-07 IST
- Branch `agent/backend/T12` from `origin/agent/backend/T11` (6094f7f; stacked on draft PR #11).
- Problem: `POST /v1/auth/logout-all` used the generic `current` dependency, which also accepts a workspace API key,
  so any integration holding an `opk_…` key could sign the owner out of every device.
- TDD: `test_logout_all_rejects_workspace_api_keys_and_revokes_nothing` (in `tests/test_refresh_tokens.py`) written
  first; it failed with `200 == 403` (the API key revoked both sessions). Then implemented:
  - `Ctx.via` (`"jwt"` | `"api_key"`) set by `ctx_for_token`, so the auth path is recorded once instead of re-parsing
    the header.
  - `security.require_user_session(action)`: dependency factory that 403s (`forbidden` envelope, "Workspace API keys
    cannot <action>. Sign in as a user and call this with your access token.") unless the caller used a user access
    token. `/auth/logout-all` uses it ("sign users out"); the API-key routes' existing inline `opk_` header check in
    `routers/misc.py` now uses the same dependency ("manage API keys"), status unchanged (403).
  - API-key call → 403 and both sessions still refresh; JWT call → `{"revoked": 2}` as before.
- `ROUTES.md` regenerated with `scripts/dump_routes.py`: identical (no route added/removed).
- `.venv/bin/python -m pytest -q` → **121 passed** ×3.

### T13 (backend) — browser auth via cookies, CSRF, absolute session cap — 2026-12-07 IST
- Branch `agent/backend/T13` from `origin/agent/backend/T12` (6a7b271; stacked on draft PR #12).
- TDD backend: `tests/test_auth_cookies.py` (23 tests) written first; 21 failed for the intended reasons (no cookie,
  no CSRF, no cap, no `parse_origins`). Mutation check after the fix: disabling the CSRF check or the cap fails 11.
  - Transport: `X-VD-Client: web` (sent by the UI) ⇒ login/signup/refresh set `vd_refresh` (`HttpOnly`,
    `SameSite=Strict`, `Path=/v1/auth`, `Secure` unless `COOKIE_SECURE=0`, `Max-Age` = token life) and the body has
    no `refresh_token`. No header ⇒ unchanged body flow for API clients (no cookie). Body token + web header ⇒
    exchanged for a cookie session (localStorage migration).
  - CSRF: a cookie is used only with the web header **and** an `Origin` (or `Referer`) in `CORS_ORIGINS` or equal to
    the API host; `null`/foreign/missing origin → `403 forbidden`, token not spent. Web login/signup checked too.
  - Logout (no body) revokes the cookie's session and clears it; logout-all clears it; a `401` on a web refresh
    (reuse, signed out, expired, missing) clears it. Reuse detection unchanged (cookie replay → family revoked).
  - `SESSION_MAX_AGE_S` (30 d): signed `sat` claim from the original sign-in, successors + cookie clamped to it,
    refresh past it → family revoked + `401` "session has expired"; pre-T13 tokens use the family's oldest row.
  - `config.parse_origins`: `CORS_ORIGINS` must be explicit `scheme://host[:port]`; `*`/malformed → startup error.
- TDD frontend: `src/lib/auth.test.ts` rewritten (14 tests; red first, then mutation-checked: removing the
  single-flight guard, the once-only legacy exchange, the storage-lock race check or the cross-tab sign-out each fails).
  `auth.ts`: access token in memory; legacy `vd_access_token`/`vd_refresh_token` wiped at import and the old refresh
  token exchanged once; `restoreSession()` on app load (`App.tsx` shows the boot loader until it resolves; skipped
  when the token-free `vd_session` flag is absent, so signed-out loads send no 401-bound request); Web Locks or a
  `vd_refresh_lock` localStorage lock (owner id + expiry only); `BroadcastChannel('vd-auth')` sign-out to other tabs.
  `api.ts`: `credentials: 'include'`, `X-VD-Client: web`, and no unauthenticated request while signed out (the `/me`
  refetch during sign-out used to 401). WebSocket unchanged (`?token=` from memory; 4401 → refresh or sign out).
- `scripts_acceptance.py` now mints its API token from the cookie under the app's lock, checks the cookie flags,
  that no token is in web storage, reload + deep-link restore, and that the Sign out button clears the cookie.
- Results: `.venv/bin/python -m pytest -q` → **144 passed** ×3 · `npx tsc -b` ✅ · `npm run build` ✅ · `npm test`
  **21/21** · acceptance **8/8** against `http://localhost:5173` with the default `COOKIE_SECURE=1` (0 console errors,
  0 API ≥400; 20 WebSocket connects, all accepted). Manual migration check: a pre-T13 localStorage session opens
  `/leads` signed in, old keys gone, cookie set. `ROUTES.md` regenerated: identical (no path changes).
  (Sandbox needed `playwright install chromium-headless-shell` + `apt-get install libatk1.0-0 libxcomposite1
  libxdamage1 libatspi2.0-0` again.) Servers killed by PID.
- CI: draft PR #13, run [47814161331](https://github.com/kvsprojects01-creator/NATIVE-VOICE-AGENT/actions/runs/47814161331)
  on head a98a184 → ✅ success (backend pytest + frontend tsc/build/test); no fix needed.

### T14 (backend) — Postgres-ready, multi-worker safe — 2026-12-07 IST
- Branch `agent/backend/T14` from `agent/backend/T13` (a98a184; stacked on draft PR #13).
- First run on Postgres 17 (local, `TEST_DATABASE_URL`): 144/144 passed, because the SQLite-only `json_extract`
  paths had no tests. TDD from there (each red first on Postgres or by mutation):
  - `tests/test_portability.py`: captured-field filters on calls/leads (strings, ints vs floats, booleans, several
    keys, a quote in the key), bare-key presence, breakdown by `captured.<key>` → 9 failed on Postgres
    (`function json_extract(json, …) does not exist`). Fix: `db.json_field` / `json_field_eq` → `json_extract` on
    SQLite, `CAST(col AS JSONB) -> :key` compared with a JSONB literal on Postgres (keys bound, types preserved).
  - Ledger: 12 concurrent 700-paise debits on ₹50 → exactly 7 succeed and the balances form one serial history; 6
    concurrent replays of one `ref_id` move money once. `_apply` now locks the workspace row (`FOR UPDATE`,
    `populate_existing`) before the idempotency check; the process lock stays for SQLite only. Mutation: without
    `FOR UPDATE` on Postgres all 12 succeed (overdraw).
  - Scheduler: `runner.Leadership` (Postgres session advisory lock on a dedicated connection; invalidated on release
    so the pool can't keep it); only the leader runs `recover()` + ticks, others re-check every tick. Test: exclusive,
    released → taken over, leader connection dropped → taken over; always leader on SQLite.
  - `db.create_schema()`: `create_all` under `pg_advisory_xact_lock` (main, seed, bind_exophone). Test: 6 threads on
    a fresh database; without the lock 3/3 runs failed with `UniqueViolation` on `pg_type`.
  - `app/limits.py` + `tests/test_limits.py` (11, memory and fakeredis): sliding window (`hit`/`blocked`/`add`/
    `clear`), atomic MULTI in Redis with rejected hits taken back out, hashed keys with TTL, shared across "workers",
    in-process fallback on Redis errors, bounded memory. Login throttle and lead-intake limiter use it.
  - `app/events.py` + `tests/test_events_bus.py`: with `REDIS_URL` events go over Redis pub/sub (one subscriber thread
    per worker, reconnect with backoff); without it, or when publish fails, in-process as before.
  - `config.DATABASE_URL`: `postgres://`/`postgresql://` → psycopg 3; Postgres engine uses `pool_pre_ping`.
  - `conftest.py`: `TEST_DATABASE_URL` runs the suite on that database (tables dropped first).
- CI: new `backend-postgres` job (Postgres 17 + Redis 7 service containers, `TEST_DATABASE_URL` + `REDIS_URL`).
  requirements: `psycopg[binary]`, `redis`, `fakeredis`.
- Deploy: `docker-compose.yml` (postgres, redis, api ×2 workers, frontend), `clone/backend/Dockerfile` (non-root,
  `--proxy-headers --forwarded-allow-ips=$FORWARDED_ALLOW_IPS`), `clone/frontend/Dockerfile` + `deploy/nginx.conf`
  (SPA + same-origin proxy for `/v1`, WebSockets, `/lead-intake`; overwrites `X-Forwarded-For`), `.dockerignore`s.
  `vite.config.ts` reads `VITE_API_TARGET`. README: "Postgres, Redis and multiple workers" + "Docker Compose".
- Results: `pytest -q` → **171 passed** ×3 on SQLite and ×3 on Postgres 17 + Redis 7 (real Redis: hashed
  `vd:limit:*` keys seen). `tsc -b` ✅ · build ✅ · `npm test` 21/21.
  End-to-end on a fresh Postgres DB with Redis and `uvicorn --workers 2`: seed (re-run no-op), exactly 1 scheduler
  advisory lock in `pg_locks`, 6 wrong logins spread over both workers → 5×401 then 429; 6 WebSockets × 4 lead
  updates → `[4,4,4,4,4,4]` with Redis vs `[0,4,0,4,0,4]` without; `scripts_acceptance.py` **8/8** via Vite and
  **8/8** via the bundled nginx config on :8080 (`nginx -t` ok; uvicorn logged the forwarded client address),
  0 console errors, 0 API ≥400. Docker itself is not available in this sandbox: the Dockerfiles and compose file
  are YAML/syntax-checked and their nginx config was run for real, but `docker compose up` is unverified.
  All servers (uvicorn, vite, nginx) killed by PID. `ROUTES.md` regenerated: identical.
- CI: draft PR #14, run [47817080289](https://github.com/kvsprojects01-creator/NATIVE-VOICE-AGENT/actions/runs/47817080289)
  on head aea079c → ✅ success for all three jobs: backend pytest (SQLite), **backend pytest on Postgres 17 +
  Redis 7 service containers** (new), frontend tsc/build/test. No fix needed.

### T15 (backend) — Alembic migrations — 2026-12-09 IST
- Branch `agent/backend/T15` from `agent/backend/T14` (6928b11; stacked on draft PR #14).
- `alembic>=1.13` (1.20.1 with SQLAlchemy 2.1.9). `alembic.ini` + `alembic/env.py` (URL from `DATABASE_URL` via app
  config, `Base.metadata`, `compare_type`, SQLite `render_as_batch`, advisory lock on Postgres for the CLI too).
  `alembic/versions/0001_baseline_schema.py`: frozen T14 schema (24 tables, 71 indexes, 2 named unique constraints).
- `app/migrations.py`: `upgrade_to_head()` → `upgraded` / `stamped` / `current`; one transaction under
  `pg_advisory_xact_lock`; an unversioned `create_all` database is diffed against the baseline, tables it predates
  are created, then it is stamped `0001`; any other difference → `LegacySchemaError` (nothing changed, never drops).
  `python -m app.migrations` = same path. `db.create_schema()` now calls it (API lifespan, seed, scripts).
- Tests: `tests/test_migrations.py` (12). Fixes this round: drift test copies tables with `Table.to_metadata(new_md)`
  (no `MetaData.to_metadata` in SA 2.1) and adds a column → exactly one `add_column`; index assertion ignores the
  index Postgres reports behind each UNIQUE constraint (`duplicates_constraint`). `test_portability` worker-race test
  and the pre-T9 refresh-token test now go through the migration path (asserting head revision / one version row).
- Results: `pytest -q` → **180 passed, 2 skipped** ×3 on SQLite (the 2 skips are the Postgres-only worker races) and
  **182 passed** ×3 on Postgres 17 + Redis 8 (local, apt). `alembic upgrade head && alembic check` → "No new upgrade
  operations detected" on SQLite and Postgres (the Float columns `leads.time_to_call_s`, `transactions.minutes` are
  `double precision` with no false type diff). Legacy on Postgres: `create_all` DB + `python -m app.migrations` →
  `stamped`, rerun → `current`; 6 workers on a legacy DB → 1 stamped + 5 current. Plain `alembic upgrade head` on an
  unstamped legacy SQLite DB exits 1 (as documented).
- CI: drift step (`alembic upgrade head && alembic check`) before pytest in `backend` (temp SQLite file) and
  `backend-postgres` (`$TEST_DATABASE_URL`). Docker: `COPY alembic alembic.ini`; Compose one-off `migrate` service
  (`python -m app.migrations`), `api` waits for `service_completed_successfully`. Docker unavailable in sandbox:
  compose/Dockerfile YAML-checked only.
- Docs: backend README "Database migrations"; REVIEW.md no-migrations risk resolved + 3 new LOW risks; root README.
- CI: draft PR #15, run [48359596969](https://github.com/kvsprojects01-creator/NATIVE-VOICE-AGENT/actions/runs/48359596969)
  on head 3081797 → ✅ success for all three jobs. Drift step ran in both backend jobs ("No new upgrade operations
  detected"); pytest 180 passed + 2 skipped (SQLite), 182 passed (Postgres 17 + Redis 7). No fix needed.
  Local Postgres/Redis stopped by PID.

### T16 (devops) — CI actions off Node 20 — 2026-12-09 IST
- Branch `agent/devops/T16` from `origin/agent/backend/T15` (1b9fc65; stacked on draft PR #15).
- Before: PR #15 run 48359596969 had one warning annotation per job: "Node.js 20 is deprecated. The following
  actions target Node.js 20 but are being forced to run on Node.js 24: actions/checkout@v4, actions/setup-python@v5 /
  actions/setup-node@v4".
- `.github/workflows/ci.yml` (only the `uses:` lines changed): `actions/checkout@v4` → `@v7` (×3, latest v7.0.1),
  `actions/setup-python@v5` → `@v7` (×2, latest v7.1.0), `actions/setup-node@v4` → `@v7` (latest v7.2.0). Each `v7`
  tag's `action.yml` declares `using: node24`. No separate cache/upload actions in the file (pip/npm caching is the
  setup actions' built-in `cache:` input, unchanged). Inputs used (`python-version`, `cache`, `cache-dependency-path`,
  `node-version`) are unchanged in v7; v7 release notes list no removal of them.
- REVIEW.md: no Node 20 deprecation note present — unchanged.
- CI: draft PR #16, run [48366167517](https://github.com/kvsprojects01-creator/NATIVE-VOICE-AGENT/actions/runs/48366167517)
  on head b8a57a5 → ✅ success for all three jobs (runner logs: checkout@v7, setup-python@v7, setup-node@v7 downloaded).
  Drift step "No new upgrade operations detected" in both backend jobs; pytest 180 passed + 2 skipped (SQLite),
  182 passed (Postgres 17 + Redis 7); frontend tsc/build OK, `npm test` 21/21. **0 annotations** on every job (was 1
  Node 20 deprecation warning per job). Remaining in-log warning: the known StarletteDeprecationWarning (httpx
  TestClient), unrelated. No fix needed.
