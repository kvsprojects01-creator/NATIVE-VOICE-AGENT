# VaaniDesk — frontend

Vite + React 18 + TypeScript + React Router 6 + Redux Toolkit (RTK Query) + Tailwind CSS v4 + lucide-react + recharts.

```bash
npm install
npm run dev     # http://localhost:5173, proxies /v1 (incl. WebSocket) and /lead-intake to http://localhost:8000
npm run build   # tsc -b && vite build
npm test        # CSV parser / phone normaliser self-check
```

- Brand: rename in `src/brand.ts` (`BRAND_NAME`).
- API: every endpoint lives in `src/lib/api.ts`; response shapes in `src/lib/types.ts` (all optional fields, list endpoints accept a bare array or `{items}`).
- Auth: access/refresh tokens in localStorage, Bearer header, one shared refresh on 401 (`src/lib/auth.ts`).
- Realtime: `src/lib/realtime.ts` opens `/v1/ws?token=…` and invalidates RTK Query tags on `call.updated`, `campaign.updated`, `lead.updated`, `credits.updated`.
- Design tokens (light/dark) are CSS variables in `src/index.css`, mapped into Tailwind via `@theme inline`.
