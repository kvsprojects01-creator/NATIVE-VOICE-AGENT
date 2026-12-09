// Run: npm test. T13: the refresh token lives only in an HttpOnly cookie (never readable here) and the access token
// only in memory. Refresh tokens still rotate server-side and a replayed one revokes the session, so the client must
// never send two refreshes at once: one in-flight refresh per tab, and a cross-tab lock (Web Locks, or a
// localStorage lock key that holds no token when Web Locks are missing).
import assert from 'node:assert/strict'
import { test } from 'node:test'

const store = new Map<string, string>()
store.set('vd_access_token', 'OLD-ACCESS') // what a pre-T13 build left behind
store.set('vd_refresh_token', 'OLD-REFRESH')
store.set('theme', 'dark')
Object.assign(globalThis, {
  localStorage: {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, String(v)),
    removeItem: (k: string) => void store.delete(k),
  },
  window: new EventTarget(),
})

type Call = { url: string; init: RequestInit; body: any; resolve: (r: Response) => void; reject: (e: unknown) => void }
let calls: Call[] = []
globalThis.fetch = ((url: string, init: RequestInit = {}) =>
  new Promise<Response>((resolve, reject) => {
    calls.push({ url: String(url), init, body: init.body ? JSON.parse(String(init.body)) : null, resolve, reject })
  })) as typeof fetch
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const tick = (ms = 0) => new Promise((r) => setTimeout(r, ms))
/** Wait until `n` requests went out (the storage-lock fallback polls before sending), then a little longer so an
 *  unexpected extra request would show up too. */
const sent = async (n: number) => {
  for (let i = 0; i < 200 && calls.length < n; i++) await tick(5)
  await tick(20)
}
const header = (c: Call, k: string) => new Headers(c.init.headers).get(k)

const { tokens, refreshTokens, restoreSession, logout, storageLock } = await import('./auth.ts')

/** Nothing but the theme (and, transiently, the token-free lock) may live in localStorage. */
const noTokensStored = () =>
  assert.deepEqual([...store.entries()].filter(([k, v]) => k !== 'theme' && k !== 'vd_refresh_lock' && !(k === 'vd_session' && v === '1')), [])

function assertCookieRefresh(c: Call) {
  assert.equal(c.url, '/v1/auth/refresh')
  assert.equal(c.init.method, 'POST')
  assert.equal(c.init.credentials, 'include', 'the HttpOnly cookie must be sent')
  assert.equal(header(c, 'X-VD-Client'), 'web', 'CSRF header the server requires for cookie sessions')
}

test('importing auth clears pre-T13 tokens from localStorage at once (and leaves other keys alone)', () => {
  assert.equal(store.has('vd_access_token'), false)
  assert.equal(store.has('vd_refresh_token'), false)
  assert.equal(store.get('theme'), 'dark')
})

test('restore on app load: the legacy refresh token is exchanged once for a cookie session, then cookies only', async () => {
  calls = []
  const a = restoreSession()
  const b = restoreSession() // StrictMode double effect: still one request
  await sent(1)
  assert.equal(calls.length, 1)
  assertCookieRefresh(calls[0])
  assert.deepEqual(calls[0].body, { refresh_token: 'OLD-REFRESH' })
  calls[0].resolve(json(200, { access_token: 'A1', token_type: 'bearer', user: {} }))
  assert.deepEqual(await Promise.all([a, b]), [true, true])
  assert.equal(tokens.access, 'A1')
  noTokensStored()

  const next = refreshTokens()
  await sent(2)
  assertCookieRefresh(calls[1])
  assert.equal(calls[1].body, null, 'the legacy token is never sent twice')
  calls[1].resolve(json(200, { access_token: 'A2' }))
  assert.equal(await next, true)
  assert.equal(tokens.access, 'A2')
  noTokensStored()
})

test('a signed-out page load (no session hint, nothing to migrate) restores nothing and sends no request', async () => {
  // fresh module state is needed for restoreSession's memo: re-import under a cache-busting URL
  calls = []
  store.delete('vd_session')
  const fresh = await import('./auth.ts?signed-out')
  assert.equal(await fresh.restoreSession(), false)
  assert.equal(calls.length, 0, 'no 401-bound refresh request')
  store.set('vd_session', '1') // signed in earlier: restore uses the cookie
  const again = await import('./auth.ts?hinted')
  const p = again.restoreSession()
  await sent(1)
  assertCookieRefresh(calls[0])
  calls[0].resolve(json(200, { access_token: 'AH' }))
  assert.equal(await p, true)
  assert.equal(again.tokens.access, 'AH')
})

test('the session hint is a flag only: set on sign-in, removed on sign-out', () => {
  tokens.set('A-x')
  assert.equal(store.get('vd_session'), '1')
  tokens.clear()
  assert.equal(store.has('vd_session'), false)
})

test('tokens.set keeps the access token in memory only', () => {
  tokens.set('A-mem')
  assert.equal(tokens.access, 'A-mem')
  noTokensStored()
})

test('concurrent 401s share one cookie refresh', async () => {
  calls = []
  tokens.set('A1')
  const all = Promise.all([refreshTokens('A1'), refreshTokens('A1'), refreshTokens()])
  await sent(1)
  assert.equal(calls.length, 1, 'exactly one POST /v1/auth/refresh in flight')
  calls[0].resolve(json(200, { access_token: 'A2' }))
  assert.deepEqual(await all, [true, true, true])
  assert.equal(tokens.access, 'A2')
})

test('a 401 for a request sent with an access token that was already replaced retries without refreshing', async () => {
  calls = []
  tokens.set('A2')
  assert.equal(await refreshTokens('A1'), true)
  assert.equal(calls.length, 0, 'must not rotate the cookie again')
})

test('a failed refresh (no cookie / revoked / offline) resolves false and keeps no in-flight promise', async () => {
  calls = []
  tokens.clear()
  store.set('vd_session', '1')
  const both = Promise.all([refreshTokens(), refreshTokens()])
  await sent(1)
  assert.equal(calls.length, 1)
  calls[0].resolve(json(401, { error: { code: 'unauthorized', message: 'Missing refresh token' } }))
  assert.deepEqual(await both, [false, false])
  assert.equal(tokens.access, null)
  assert.equal(store.has('vd_session'), false, 'a dead session drops the hint')
  const again = refreshTokens()
  await sent(2)
  assert.equal(calls.length, 2, 'a later refresh starts a new request')
  calls[1].reject(new Error('offline'))
  assert.equal(await again, false)
})

test('refreshes go through the Web Lock when the browser has one', async () => {
  calls = []
  const names: string[] = []
  const original = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { locks: { request: (name: string, cb: () => Promise<unknown>) => { names.push(name); return cb() } } },
  })
  try {
    const p = refreshTokens()
    await sent(1)
    calls[0].resolve(json(200, { access_token: 'A9' }))
    assert.equal(await p, true)
    assert.deepEqual(names, ['vd-token-refresh'])
    assert.equal(store.has('vd_refresh_lock'), false, 'no storage lock when Web Locks exist')
  } finally {
    if (original) Object.defineProperty(globalThis, 'navigator', original)
    else delete (globalThis as { navigator?: unknown }).navigator
  }
})

test('without Web Locks the localStorage lock serialises holders, holds no token and is released', async () => {
  const log: string[] = []
  const held = (name: string) => async () => {
    log.push(`${name}:in`)
    const v = store.get('vd_refresh_lock')!
    assert.deepEqual(Object.keys(JSON.parse(v)).sort(), ['id', 'until'], 'lock value is an owner id + expiry only')
    await tick(30)
    log.push(`${name}:out`)
    return name
  }
  const [a, b] = await Promise.all([storageLock(held('a'), { ttlMs: 2000, pollMs: 5 }), storageLock(held('b'), { ttlMs: 2000, pollMs: 5 })])
  assert.deepEqual([a, b], ['a', 'b'])
  assert.deepEqual(log, ['a:in', 'a:out', 'b:in', 'b:out'])
  assert.equal(store.has('vd_refresh_lock'), false)
})

test('two tabs writing the storage lock at once: the one whose write lost waits for the winner', async () => {
  const ls = globalThis.localStorage as unknown as { setItem: (k: string, v: string) => void }
  const realSet = ls.setItem
  let raced = false
  ls.setItem = (k: string, v: string) => {
    realSet(k, v)
    if (k === 'vd_refresh_lock' && !raced) { // another tab's write lands right after ours and wins
      raced = true
      realSet(k, JSON.stringify({ id: 'other-tab', until: Date.now() + 5000 }))
      setTimeout(() => store.delete('vd_refresh_lock'), 40) // the other tab finishes its refresh
    }
  }
  try {
    const t0 = Date.now()
    let ranAt = 0
    await storageLock(async () => { ranAt = Date.now() }, { ttlMs: 5000, pollMs: 5 })
    assert.ok(ranAt - t0 >= 35, `ran after ${ranAt - t0} ms, while the other tab still held the lock`)
  } finally {
    ls.setItem = realSet
  }
})

test('a storage lock left by a closed tab expires and is taken over; errors still release it', async () => {
  store.set('vd_refresh_lock', JSON.stringify({ id: 'dead-tab', until: Date.now() - 1 }))
  assert.equal(await storageLock(async () => 'ok', { ttlMs: 1000, pollMs: 5 }), 'ok')
  assert.equal(store.has('vd_refresh_lock'), false)
  await assert.rejects(storageLock(async () => { throw new Error('boom') }, { ttlMs: 1000, pollMs: 5 }), /boom/)
  assert.equal(store.has('vd_refresh_lock'), false)
})

test('logout revokes the cookie session server-side and clears memory, even if the request fails', async () => {
  calls = []
  tokens.set('A1')
  const other = new BroadcastChannel('vd-auth')
  const got: unknown[] = []
  other.onmessage = (e) => got.push(e.data)
  try {
    const p = logout()
    await sent(1)
    assert.equal(calls.length, 1)
    assert.equal(calls[0].url, '/v1/auth/logout')
    assert.equal(calls[0].init.credentials, 'include')
    assert.equal(header(calls[0], 'X-VD-Client'), 'web')
    assert.equal(calls[0].body, null, 'no token in the body: the server reads the cookie')
    calls[0].reject(new Error('offline'))
    await p
    assert.equal(tokens.access, null)
    await tick(20)
    assert.deepEqual(got, ['signed-out'], 'other tabs are told to drop their in-memory token')
  } finally {
    other.close()
  }
})

test('a sign-out in another tab clears this tab\'s in-memory access token', async () => {
  tokens.set('A1')
  const other = new BroadcastChannel('vd-auth')
  other.postMessage('signed-out')
  other.close()
  await tick(20)
  assert.equal(tokens.access, null)
})
