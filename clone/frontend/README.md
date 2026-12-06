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
- Auth: access/refresh tokens in localStorage (XSS-readable; see `REVIEW.md`), Bearer header, one shared refresh on 401 (`src/lib/auth.ts`).
- Realtime: `src/lib/realtime.ts` opens `/v1/ws?token=…` and invalidates RTK Query tags on `call.updated`, `campaign.updated`, `lead.updated`, `credits.updated`.
- Design tokens (light/dark) are CSS variables in `src/index.css`, mapped into Tailwind via `@theme inline`.
