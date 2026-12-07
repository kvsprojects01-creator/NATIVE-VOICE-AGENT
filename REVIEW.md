# VaaniDesk clone — code review (T7)

Reviewer pass over `main..agent/reviewer/T7` (T1–T6 plus this branch), using the ECC
`code-reviewer` checklist (security → quality → React/backend patterns → performance → best practices,
only findings with a concrete failure mode) and the mattpocock `code-review` two axes (Standards / Spec,
spec = `PLAN.md` + `clone/backend/README.md`). Both axes were run by one reviewer (no sub-agents).

Date: 2026-12-06 IST. Backend `pytest -q` 49 passed; frontend `tsc -b`, `npm run build`, `npm test` 7/7;
UI acceptance `scripts_acceptance.py` 8/8 (0 console errors, 0 API ≥400).

## Fixed in this branch

| Sev | Finding | Fix | Test |
|-----|---------|-----|------|
| HIGH | `{{name}}`-style placeholders in the welcome message and script were spoken literally (and sent raw to the LLM as the system prompt). `VoiceEngine.converse` used `welcome_message` verbatim; `services._run_call` passed only `name`/`phone`, so CSV columns never reached the call. | `render_placeholders()` in `app/providers/voice_ai.py`: regex `{{ key }}` → case-insensitive dict lookup only (no attribute access, no eval); unknown/empty keys render `""`, `{{}}` is left as typed; falls back to the language greeting if the rendered welcome is blank. Applied to welcome, each script line and the LLM system prompt. Built-ins: `name`, `agent`/`agent_name`, `biz`/`business`/`business_name`; contact columns override. `_run_call` now passes every `pre_call` column. | `tests/test_placeholders.py` (5) |
| HIGH | UI-uploaded campaign contacts stored their extra CSV columns as one string: the UI posts `{phone, name, vars: {city}}`, `parse_contacts` treated `vars` as a column and saved `{"vars": "{'city': 'Pune'}"}`. So `{{city}}` could never resolve for UI uploads and the contacts export showed a Python repr. Found while verifying the placeholder fix against the acceptance run. | `parse_contacts` flattens a nested `vars` dict (keys lower-cased, top-level fields win); flat columns from API/CSV unchanged. | `test_contacts_accept_nested_vars_from_the_ui_as_well_as_flat_columns` |
| MEDIUM | `/v1/auth/login` had no throttling: unlimited password guessing. | Sliding window of **failed** attempts per (client IP, lower-cased email): 5 failures / 300 s → `429` with the standard error envelope (`code: rate_limited`) and `Retry-After`; a successful login clears the counter; other accounts from the same IP unaffected; memory bounded at 10k keys. | `tests/test_security_hardening.py` (3) |
| MEDIUM | Outbound webhook URLs were SSRF-checked only when saved; at send time a host could re-resolve to a private IP (DNS rebinding) or a row could predate the check. | `send_delivery` re-runs `util.check_outbound_url` (off the event loop) before posting, records `blocked: …` as the delivery error and counts a failure; `follow_redirects=False` made explicit. | `test_webhook_url_is_rechecked_for_ssrf_at_send_time` |
| MEDIUM | Employee Test tab: result card stuck on "Queued" while a toast said "Test call finished". | `useCallQuery` polls the call (1.5 s) until `completed`/`failed`; toast now "Test call started". | acceptance step 4 asserts the card reaches "Completed" |
| LOW | Employee header showed the "Draft" badge twice (status badge + publish badge). | Publish badge hidden when status is already `draft`. | acceptance asserts exactly one "Draft" |
| LOW | (T8) Flaky `test_scheduled_call_can_be_cancelled_but_not_twice` (~1 in 11 runs): `retry` re-queues the call to run now and the test runner's 50 ms tick could pick it up before the `status=pending` listing. | Test asserts the call is no longer cancelled instead of still pending. | 10/10 runs green |
| MEDIUM | (T9) **Refresh tokens were neither rotated nor revocable**: `/v1/auth/refresh` accepted any unexpired refresh JWT for 30 days, no logout. | New `refresh_tokens` table (jti, user_id, family_id, sha256 `token_hash`, created/expires/revoked_at, replaced_by), created by the existing `create_all` on old DBs (no migration; verified on a copy of a pre-T9 `app.db`). Every refresh rotates (conditional `UPDATE … WHERE revoked_at IS NULL`: of concurrent refreshes with one token only one spends it, and the losers count as reuse); replaying a rotated token revokes the whole family → 401 envelope. `POST /v1/auth/logout` revokes the session, `POST /v1/auth/logout-all` all sessions. Pre-T9 refresh tokens are rejected (one re-login). No password change/reset routes exist to hook. Frontend: rotated token stored, single in-flight refresh, stale-401 skip, cross-tab Web Lock, sign-out calls logout. | `tests/test_refresh_tokens.py` (9), `src/lib/auth.test.ts` (5) |
| MEDIUM | (T12) **Resolved:** `POST /v1/auth/logout-all` accepted workspace API keys (`opk_…`), so any integration holding a key could sign the owner out of every device. | `Ctx.via` records whether the caller used a user access token or an API key; new `security.require_user_session(action)` dependency returns 403 (`forbidden`, "Workspace API keys cannot sign users out. Sign in as a user…") and nothing is revoked. The API-key management routes reuse the same dependency instead of their inline `opk_` header check. | `test_logout_all_rejects_workspace_api_keys_and_revokes_nothing` |

## Deferred (not fixed here)

| Sev | Finding | Why deferred / what to do |
|-----|---------|---------------------------|
| MEDIUM | **Tokens in `localStorage`** (`frontend/src/lib/auth.ts`). Any XSS can read both tokens. | Move the refresh token to an `HttpOnly; Secure; SameSite=Strict` cookie and keep the access token in memory; needs a backend cookie path for `/auth/refresh` and CSRF consideration. React's escaping and no `dangerouslySetInnerHTML` lower, but don't remove, the risk. |
| MEDIUM | **Per-process state = single worker only.** Login throttle, lead-intake rate limiter (`routers/misc.py`) and the ledger lock (`services._ledger_lock`) are in-process. With >1 uvicorn worker, limits multiply by the worker count and concurrent balance changes in different workers are no longer serialised (SQLite's write lock still prevents corruption, but the read-check-write on balance is only safe in one process). | Run one worker (as the README does) until limits move to Redis and balance updates become a single conditional `UPDATE … WHERE balance >= x`. |
| LOW | Login throttle keys on `request.client.host`. Behind a reverse proxy every user shares the proxy IP (one attacker could lock a victim's email for 5 min from the same proxy). Distributed guessing from many IPs is not covered. | Run uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy>`; add a per-email global cap if needed. |
| LOW | Send-time SSRF check still has a small TOCTOU window: `check_outbound_url` resolves, then httpx resolves again. Same for `POST /employees/{id}/custom-apis/test`. | Pin the resolved IP (custom transport that connects to the vetted address with the original Host/SNI). |
| LOW | `POST /v1/voicelink/kyc/aadhaar-init` returns a hard-coded `http://localhost:5173/...` `redirect_url`/`consent_url` (`routers/numbers.py:198`). The UI never reads it (it only uses `request_id`), so it is dead and wrong outside local dev. | Remove the fields or build them from a configured public app URL. |
| LOW | Seed variance: `seed.py` uses `random.Random(42)` but each simulated conversation is seeded by the call's random UUID, so balance/outcomes differ per fresh seed (₹959.94 vs ₹960.24 seen). Tests only assert invariants, so nothing breaks; screenshots/demos differ slightly. | Derive call ids (or conversation seeds) from the seed RNG if byte-identical demos are wanted. |
| LOW | The Test tab's chat preview and the sandbox chat show/send the raw template (`{{name}}` in the first bubble and system prompt) because there is no contact there. | Render with sample values (owner name, business) in the sandbox, or label the bubble as a template. |
| INFO | **CI status** — the PLAN assumed Actions were not running. Checked via the GitHub API on 2026-12-06: the `CI` workflow (`.github/workflows/ci.yml`, id 438673181) is `active`, and its one run so far (run 46937980027, PR #6, head 01085b9) finished **success** for both jobs. PRs #1–#5 have no runs (opened before the workflow existed on their heads or before Actions was enabled). So CI does run on new PRs; if a fork/new repo shows no runs, enable Actions in Settings → Actions → General. |

## Standards axis (judgement calls, no hard violations)
- No `CODING_STANDARDS.md`/`CONTRIBUTING.md` in the repo; the README "shortcut:" comment convention for known
  compromises is followed by the new throttle code.
- Possible *Duplicated Code*: the sliding-window limiter now exists twice (`routers/misc.py` lead intake,
  `routers/auth.py` login). Worth one small `util.SlidingWindow` when a third use appears.
- Possible *Data Clump*: `employee`/`contact` travel as loose dicts into `VoiceEngine.converse`; a small typed
  dataclass would make the placeholder contract explicit. Not changed to keep the diff small.

## Spec axis
- PLAN T7 "fix blockers": both HIGH issues (placeholders, nested contact vars) fixed with tests; MEDIUM security
  items fixed; refresh-token rotation/revocation followed in T9.
- No scope creep beyond the contact-vars fix, which was required for the placeholder fix to work from the UI.
