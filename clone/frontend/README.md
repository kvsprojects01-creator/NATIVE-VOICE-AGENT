# VaaniDesk — frontend

Vite + React 18 + TypeScript + React Router 6 + Redux Toolkit (RTK Query) + Tailwind CSS v4 + lucide-react + recharts.

Needs Node 22.6+ (`npm test` uses `node --experimental-strip-types`; CI uses Node 22). Start the backend first
(`../backend/README.md`), then from `clone/frontend`:

```bash
npm install
npm run dev     # http://localhost:5173, proxies /v1 (incl. WebSocket) and /lead-intake to http://localhost:8000
npm run build   # tsc -b && vite build
npm test        # node --test over src/**/*.test.ts: CSV/phone parser, api.ts ↔ ../backend/ROUTES.md contract, effect lint
```

UI acceptance (both servers up, Playwright + Chromium installed):
`python scripts_acceptance.py http://127.0.0.1:5173 ../screenshots` (exits non-zero on any failed step).

- Brand: rename in `src/brand.ts` (`BRAND_NAME`).
- API: every endpoint lives in `src/lib/api.ts`; response shapes in `src/lib/types.ts` (all optional fields, list endpoints accept a bare array or `{items}`).
- Auth: access/refresh tokens in localStorage (XSS-readable; see `REVIEW.md`), Bearer header. Refresh tokens rotate server-side and a replayed one signs the session out, so `src/lib/auth.ts` sends each refresh token at most once: concurrent 401s share one in-flight refresh, the rotated token from the response replaces the old one, a late 401 for an already-replaced access token just retries, and a Web Lock (`vd-token-refresh`) keeps two tabs from refreshing the same token. Sign out calls `POST /v1/auth/logout` before clearing tokens. Tested in `src/lib/auth.test.ts`.
- Realtime: `src/lib/realtime.ts` opens `/v1/ws?token=…` and invalidates RTK Query tags on `call.updated`, `campaign.updated`, `lead.updated`, `credits.updated`.
- Design tokens (light/dark) are CSS variables in `src/index.css`, mapped into Tailwind via `@theme inline`.
