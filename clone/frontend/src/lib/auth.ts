const ACCESS = 'vd_access_token'
const REFRESH = 'vd_refresh_token'

export const tokens = {
  get access() { return localStorage.getItem(ACCESS) },
  get refresh() { return localStorage.getItem(REFRESH) },
  set(access: string, refresh?: string | null) {
    localStorage.setItem(ACCESS, access)
    if (refresh) localStorage.setItem(REFRESH, refresh)
    window.dispatchEvent(new Event('auth-change'))
  },
  clear() {
    localStorage.removeItem(ACCESS)
    localStorage.removeItem(REFRESH)
    window.dispatchEvent(new Event('auth-change'))
  },
}

let refreshing: Promise<boolean> | null = null

type Locks = { request: (name: string, cb: () => Promise<boolean>) => Promise<boolean> }
/** Web Locks serialise refreshes across tabs (they share localStorage); absent in old browsers and in tests. */
const withRefreshLock = (fn: () => Promise<boolean>): Promise<boolean> => {
  const locks = (globalThis as { navigator?: { locks?: Locks } }).navigator?.locks
  return locks ? locks.request('vd-token-refresh', fn) : fn()
}

/**
 * One in-flight refresh shared by every request that hit a 401.
 *
 * The server rotates refresh tokens and treats a replayed one as theft (it revokes the whole session), so a refresh
 * token must be sent at most once:
 * - concurrent callers share one request, and the rotated `refresh_token` from the response replaces the old one;
 * - `staleAccess` is the access token the failed request was sent with: if it was already replaced (another refresh
 *   finished in between), the caller just retries with the new one instead of spending the new refresh token;
 * - another tab may rotate the token while this one waits for the cross-tab lock: then reuse its result.
 */
export function refreshTokens(staleAccess?: string | null): Promise<boolean> {
  if (refreshing) return refreshing
  if (staleAccess && tokens.access && tokens.access !== staleAccess) return Promise.resolve(true)
  const rt = tokens.refresh
  if (!rt) return Promise.resolve(false)
  refreshing = withRefreshLock(async () => {
    const current = tokens.refresh
    if (current !== rt) return !!current && !!tokens.access // rotated by another tab while we waited
    const r = await fetch('/v1/auth/refresh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: rt }),
    })
    if (!r.ok) return false
    const j = await r.json()
    if (!j?.access_token || !j?.refresh_token) return false
    tokens.set(j.access_token, j.refresh_token)
    return true
  })
    .catch(() => false)
    .finally(() => { refreshing = null })
  return refreshing
}

/** Sign out: revoke this session's refresh token server-side (best effort), then drop the local tokens. */
export async function logout(): Promise<void> {
  const rt = tokens.refresh
  try {
    if (rt) {
      await fetch('/v1/auth/logout', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: rt }),
      })
    }
  } catch { /* offline: the token still expires; local sign-out must not depend on the network */ }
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
