# VaaniDesk — frontend

Vite + React 18 + TypeScript + React Router 6 + Redux Toolkit (RTK Query) + Tailwind CSS v4 + lucide-react + recharts.

Needs Node 22.6+ (`npm test` uses `node --experimental-strip-types`; CI uses Node 22). Start the backend first
(`../backend/README.md`), then from `clone/frontend`:

```bash
npm install
npm run dev     # http://localhost:5173, proxies /v1 (incl. WebSocket) and /lead-intake to http://localhost:8000 (VITE_API_TARGET overrides)
npm run build   # tsc -b && vite build
npm test        # node --test over src/**/*.test.ts: CSV/phone parser, api.ts ↔ ../backend/ROUTES.md contract, effect lint
```

UI acceptance (both servers up, Playwright + Chromium installed):
`python scripts_acceptance.py http://127.0.0.1:5173 ../screenshots` (exits non-zero on any failed step).

- Brand: rename in `src/brand.ts` (`BRAND_NAME`).
- API: every endpoint lives in `src/lib/api.ts`; response shapes in `src/lib/types.ts` (all optional fields, list endpoints accept a bare array or `{items}`).
- Auth (T13): the refresh token is an `HttpOnly` cookie the server sets (scoped to `/v1/auth`; JS never sees it) and the access token lives only in memory (`src/lib/auth.ts`); nothing token-bearing is in web storage. Every API call sends `X-VD-Client: web` (the server's CSRF proof) with `credentials: 'include'`. On page load `restoreSession()` refreshes with the cookie (skipped when the token-free `vd_session` flag says this browser is signed out). Old `vd_access_token`/`vd_refresh_token` keys are wiped on load, and the old refresh token is exchanged once for a cookie session. Refreshes rotate server-side and a replayed one signs the session out, so concurrent 401s share one in-flight refresh, a late 401 for an already-replaced access token just retries, and tabs serialise refreshes with a Web Lock (`vd-token-refresh`) or, without Web Locks, a `vd_refresh_lock` localStorage key holding only an owner id + expiry. Sign out calls `POST /v1/auth/logout` (server clears the cookie) and broadcasts to other tabs (`BroadcastChannel('vd-auth')`). Tested in `src/lib/auth.test.ts`.
- Realtime: `src/lib/realtime.ts` opens `/v1/ws?token=…` and invalidates RTK Query tags on `call.updated`, `campaign.updated`, `lead.updated`, `credits.updated`.
- Design tokens (light/dark) are CSS variables in `src/index.css`, mapped into Tailwind via `@theme inline`.
