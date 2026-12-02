# Recon evidence: outpero.com (public, unauthenticated)

Captured 2026-11-30 from public assets only. No authenticated session yet (user's Chrome can't be CDP-attached from the sandbox; HAR requested).

## Topology (observed)
- Marketing: https://outpero.com — Next.js (turbopack chunks `/_next/static/chunks/*.js`, `dpl_` Vercel deploy id).
- App: https://app.outpero.com — Vite + React SPA (`index.html` → `/assets/index-DWM_MGzF.js`, ~230 code-split chunks in `recon/app/assets/`). No source maps (`.js.map` → 404).
- API: `https://api.outpero.com/v1` (base, in `api-Zpm9FfJL.js`); public lead intake `https://api.outpero.com/lead-intake/{slug}` with header `X-Outpero-Lead-Secret`, returns 202.
- Auth: Supabase (`https://eqormeymmhddytcvpvbz.supabase.co`, supabase-js gotrue, implicit flow, JWT Bearer, auto refresh). Realtime: Supabase realtime broadcast (`/api/broadcast`).
- State: Redux Toolkit (redux.js.org error URLs). Icons: lucide-react. Styling: Tailwind v4 CSS vars (see tokens).
- Third-party: Razorpay checkout (`checkout.razorpay.com/v1/checkout.js`), Cloudflare Turnstile captcha, Sentry, Google Calendar OAuth, WhatsApp (wa.me), "voicelink" telephony KYC (Aadhaar/PAN/GST/DigiLocker), Cloudflare bot challenge.

## Route inventory (App-Dsp-5bUR.js, observed)
`/` (home), `/employees`, `/employees/new` (?channel=bulk|inbound|instant, ?rebuild=), `/employees/:id` (+ /script, /settings, /training, /test, /instant), `/campaigns`, `/campaigns/new` (?duplicate=, ?employee=, ?list=), `/campaigns/:id` (+ /settings), `/conversations`, `/leads` (?view=priority, ?campaign=, ?employee=), `/instant` (/queue, /sources), `/inbound` (/messages, /missed), `/numbers` (/buy, /kyc), `/performance`, `/billing` (/add, /details, /statement, /invoice/:id), `/developers`, `/help`, `/settings` (/memory, /partners, /prompts), `/team`.

Domain term: an AI agent is an "employee". Channels: instant (call new leads in 30s), bulk (campaigns), inbound.

## Customer API endpoints (observed client calls)
See `endpoints.tsv` (method, path, chunk). Admin console (`/admin/console/*`, `root-2dKD1ZYM.js`) is internal staff tooling — out of scope.

## Design tokens (index-D6J6fsMt.css, observed)
Light/dark: canvas #f6f6f8/#0c0a12, card #fff/#121019, border #e4e4e9/#ffffff13, brand #7a50dc/#a483ec, brand-strong #673fc4, brand-soft #f2ecfd, chart-1..5 purple/green/gold/blue. Boot loader: wordmark with light sweep.

## Pricing/business rules (observed on marketing site)
1 credit = ₹1; Standard ₹5/min, Premium ₹6.8/min, Custom from ₹3.5/min; 50 free credits; business number ₹649/month; credits never expire; prices excl. GST. 7 languages: Hindi, Telugu, Tamil, Kannada, Malayalam, Marathi, English.

## Unknown / inferred
- All server-side logic (campaign pacing, retry scheduling, billing ledger, LLM/STT/TTS pipeline) is inferred; not observable from client.
- Response shapes only partially inferable from how chunks read fields; authenticated HAR would confirm.
