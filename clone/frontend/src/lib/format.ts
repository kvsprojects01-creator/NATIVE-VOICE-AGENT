export const inr = (n?: number | null, digits = 0) =>
  n == null || Number.isNaN(n) ? '—' : `₹${Number(n).toLocaleString('en-IN', { maximumFractionDigits: digits, minimumFractionDigits: digits })}`

export const num = (n?: number | null) => (n == null ? '—' : Number(n).toLocaleString('en-IN'))

export const pct = (n?: number | null) => (n == null ? '—' : `${Math.round(n)}%`)

export function duration(s?: number | null) {
  if (s == null) return '—'
  const m = Math.floor(s / 60)
  const r = Math.round(s % 60)
  return m ? `${m}m ${r.toString().padStart(2, '0')}s` : `${r}s`
}

export function dateTime(iso?: string | null) {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' }) // calling hours and billing days are IST
}

export function ago(iso?: string | null) {
  if (!iso) return '—'
  const s = (Date.now() - new Date(iso).getTime()) / 1000
  if (Number.isNaN(s)) return '—'
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`
  return `${Math.floor(s / 86400)}d ago`
}

export const titleCase = (s?: string | null) => (s ? s.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()) : '—')

/** Accept either a bare array or a paginated {items|data|results} envelope. */
export function list<T>(r: unknown): T[] {
  if (Array.isArray(r)) return r as T[]
  const o = r as Record<string, unknown> | null
  const inner = o?.items ?? o?.rows ?? o?.data ?? o?.results ?? o?.messages
  return Array.isArray(inner) ? (inner as T[]) : []
}

/** Human message from an RTK Query / fetch error. */
export function errMsg(e: unknown): string {
  const err = e as { data?: { error?: { message?: string }; detail?: unknown; message?: string }; error?: string; status?: unknown; message?: string }
  if (err?.data?.error?.message) return err.data.error.message // API envelope: {error:{code,message,request_id}}
  const d = err?.data?.detail
  if (typeof d === 'string') return d
  if (Array.isArray(d)) return d.map((x: { msg?: string }) => x?.msg).filter(Boolean).join('; ') || 'Invalid input'
  return err?.data?.message || err?.error || err?.message || 'Something went wrong'
}
