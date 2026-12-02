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

/** One in-flight refresh shared by every request that hit a 401. */
export function refreshTokens(): Promise<boolean> {
  const rt = tokens.refresh
  if (!rt) return Promise.resolve(false)
  refreshing ??= fetch('/v1/auth/refresh', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refresh_token: rt }),
  })
    .then(async (r) => {
      if (!r.ok) return false
      const j = await r.json()
      if (!j?.access_token) return false
      tokens.set(j.access_token, j.refresh_token ?? rt)
      return true
    })
    .catch(() => false)
    .finally(() => { refreshing = null })
  return refreshing
}

/** fetch with auth + one refresh retry, for downloads and form uploads that bypass RTK Query. */
export async function authFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const go = () => fetch(path, { ...init, headers: { ...(init.headers || {}), ...(tokens.access ? { Authorization: `Bearer ${tokens.access}` } : {}) } })
  let r = await go()
  if (r.status === 401 && (await refreshTokens())) r = await go()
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
