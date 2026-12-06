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

