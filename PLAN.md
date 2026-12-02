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
