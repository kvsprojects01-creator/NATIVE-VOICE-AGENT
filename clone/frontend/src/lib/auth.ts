// T13: the refresh token lives only in an HttpOnly cookie the server sets (scoped to /v1/auth, unreadable here),
// and the access token only in this module's memory, so an XSS can't lift a long-lived credential from storage.
// A page load restores the session by refreshing with the cookie.

/** Sent on every API call: tells the server to use cookie transport, and is the CSRF proof it requires. */
export const WEB_HEADERS = { 'X-VD-Client': 'web' } as const

const LEGACY_KEYS = ['vd_access_token', 'vd_refresh_token'] as const
const LOCK_KEY = 'vd_refresh_lock'
/** "This browser signed in and hasn't signed out" — a flag, never a token. Lets a signed-out page load skip the
 *  restore request (which would only 401). If it is lost while a cookie exists, the user just signs in again. */
const HINT_KEY = 'vd_session'

const storage = (): Storage | null => {
  try { return (globalThis as { localStorage?: Storage }).localStorage ?? null } catch { return null } // disabled storage throws
}

/** Pre-T13 builds kept both tokens in localStorage: take the refresh token once (to swap it for a cookie session)
 *  and wipe both keys right away, so no token stays in storage even if that swap never happens. */
let legacyRefresh: string | null = null
{
  const ls = storage()
  try {
    legacyRefresh = ls?.getItem('vd_refresh_token') ?? null
    LEGACY_KEYS.forEach((k) => ls?.removeItem(k))
  } catch { /* storage unavailable: nothing to migrate */ }
}

const hint = {
  get: () => { try { return storage()?.getItem(HINT_KEY) === '1' } catch { return false } },
  set: (on: boolean) => { try { on ? storage()?.setItem(HINT_KEY, '1') : storage()?.removeItem(HINT_KEY) } catch { /* ignore */ } },
}

let access: string | null = null
const emit = () => (globalThis as { window?: EventTarget }).window?.dispatchEvent(new Event('auth-change'))

/** Tabs no longer share tokens through storage; a sign-out is broadcast so other tabs drop theirs too. */
const channel: BroadcastChannel | null = typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel('vd-auth')
;(channel as unknown as { unref?: () => void } | null)?.unref?.() // Node (tests): don't keep the process alive
if (channel) channel.onmessage = (e) => { if (e.data === 'signed-out' && access) { access = null; emit() } }

export const tokens = {
  get access() { return access },
  set(token: string) { access = token; hint.set(true); emit() },
  clear() {
    const had = access !== null
    access = null
    hint.set(false)
    emit()
    if (had) channel?.postMessage('signed-out')
  },
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

/**
 * Cross-tab mutual exclusion for browsers without Web Locks: a localStorage key holding only an owner id and an
 * expiry (never a token). A tab that closes mid-refresh leaves a lock that expires after `ttlMs`.
 * Best effort (storage has no compare-and-set), so the server's reuse detection stays the backstop.
 */
export async function storageLock<T>(fn: () => Promise<T>, { ttlMs = 10_000, pollMs = 50 } = {}): Promise<T> {
  const ls = storage()
  const me = Math.random().toString(36).slice(2) + Date.now().toString(36)
  const owner = () => {
    try { const v = JSON.parse(ls!.getItem(LOCK_KEY) ?? 'null'); return v && v.until > Date.now() ? String(v.id) : null } catch { return null }
  }
  try {
    for (;;) {
      if (!owner()) {
        ls!.setItem(LOCK_KEY, JSON.stringify({ id: me, until: Date.now() + ttlMs }))
        await sleep(pollMs) // let a racing tab's write land, then check who won
        if (owner() === me) break
      } else {
        await sleep(pollMs)
      }
    }
  } catch {
    return fn() // no usable storage: single-tab behaviour
  }
  try {
    return await fn()
  } finally {
    try { if (owner() === me) ls!.removeItem(LOCK_KEY) } catch { /* ignore */ }
  }
}

type Locks = { request: (name: string, cb: () => Promise<boolean>) => Promise<boolean> }
/** Serialise refreshes across tabs (they share the cookie, and a concurrent replay would revoke the session). */
const withRefreshLock = (fn: () => Promise<boolean>): Promise<boolean> => {
  const locks = (globalThis as { navigator?: { locks?: Locks } }).navigator?.locks
  return locks ? locks.request('vd-token-refresh', fn) : storageLock(fn)
}

let refreshing: Promise<boolean> | null = null

/**
 * One in-flight refresh shared by every request that hit a 401 (the server rotates the cookie on each refresh).
 * `staleAccess` is the access token the failed request was sent with: if it was already replaced, the caller just
 * retries with the new one instead of rotating again.
 */
export function refreshTokens(staleAccess?: string | null): Promise<boolean> {
  if (refreshing) return refreshing
  if (staleAccess && access && access !== staleAccess) return Promise.resolve(true)
  refreshing = withRefreshLock(async () => {
    const legacy = legacyRefresh
    legacyRefresh = null // sent at most once, whatever happens
    const r = await fetch('/v1/auth/refresh', {
      method: 'POST',
      credentials: 'include',
      headers: legacy ? { ...WEB_HEADERS, 'Content-Type': 'application/json' } : WEB_HEADERS,
      body: legacy ? JSON.stringify({ refresh_token: legacy }) : undefined,
    })
    if (r.status === 401) hint.set(false) // no live session behind the cookie: don't retry on the next load
    if (!r.ok) return false
    const j = await r.json()
    if (typeof j?.access_token !== 'string' || !j.access_token) return false
    tokens.set(j.access_token)
    return true
  })
    .catch(() => false)
    .finally(() => { refreshing = null })
  return refreshing
}

let restoring: Promise<boolean> | null = null
/** App load: restore the session from the refresh cookie (once per page, however many times it is called). */
export function restoreSession(): Promise<boolean> {
  restoring ??= access ? Promise.resolve(true) : legacyRefresh || hint.get() ? refreshTokens() : Promise.resolve(false)
  return restoring
}

/** Sign out: revoke this session server-side (best effort; the server also clears the cookie), then drop the
 *  in-memory token and tell other tabs. */
export async function logout(): Promise<void> {
  try {
    await fetch('/v1/auth/logout', { method: 'POST', credentials: 'include', headers: WEB_HEADERS })
  } catch { /* offline: the session still expires; local sign-out must not depend on the network */ }
  tokens.clear()
}

/** fetch with auth + one refresh retry, for downloads and form uploads that bypass RTK Query. */
export async function authFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const go = () => fetch(path, { ...init, headers: { ...(init.headers || {}), ...(tokens.access ? { Authorization: `Bearer ${tokens.access}` } : {}) } })
  const sent = tokens.access
  let r = await go()
  if (r.status === 401 && (await refreshTokens(sent))) r = await go()
  if (r.status === 401) tokens.clear()
  return r
}

export async function downloadFile(path: string, filename: string) {
  const r = await authFetch(path)
  if (!r.ok) throw new Error(`Download failed (${r.status})`)
  const url = URL.createObjectURL(await r.blob())
  const a = Object.assign(document.createElement('a'), { href: url, download: filename })
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
