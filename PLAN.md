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
- CI result: _pending first run_
