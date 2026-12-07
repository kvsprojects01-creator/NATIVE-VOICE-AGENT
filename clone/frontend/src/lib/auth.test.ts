// Run: npm test. Refresh tokens rotate server-side (T9) and a replayed one revokes the session, so the client must
// never send the same refresh token twice: one in-flight refresh, store the rotated token, skip stale refreshes.
import assert from 'node:assert/strict'
import { test } from 'node:test'

const store = new Map<string, string>()
Object.assign(globalThis, {
  localStorage: {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, String(v)),
    removeItem: (k: string) => void store.delete(k),
  },
  window: new EventTarget(),
})

type Call = { url: string; body: any; resolve: (r: Response) => void; reject: (e: unknown) => void }
let calls: Call[] = []
globalThis.fetch = ((url: string, init: RequestInit) =>
  new Promise<Response>((resolve, reject) => {
    calls.push({ url: String(url), body: init?.body ? JSON.parse(String(init.body)) : null, resolve, reject })
  })) as typeof fetch
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const tick = () => new Promise((r) => setTimeout(r, 0))

const { tokens, refreshTokens, logout } = await import('./auth.ts')

function reset(access = 'A1', refresh = 'R1') {
  calls = []
  store.clear()
  tokens.set(access, refresh)
}

test('concurrent 401s share one refresh and the rotated refresh token is stored and used next time', async () => {
  reset()
  const all = Promise.all([refreshTokens(), refreshTokens(), refreshTokens()])
  await tick()
  assert.equal(calls.length, 1, 'exactly one POST /v1/auth/refresh in flight')
  assert.equal(calls[0].url, '/v1/auth/refresh')
  assert.deepEqual(calls[0].body, { refresh_token: 'R1' })
  calls[0].resolve(json(200, { access_token: 'A2', refresh_token: 'R2', token_type: 'bearer' }))
  assert.deepEqual(await all, [true, true, true])
  assert.equal(tokens.access, 'A2')
  assert.equal(tokens.refresh, 'R2')

  const next = refreshTokens()
  await tick()
  assert.equal(calls.length, 2)
  assert.deepEqual(calls[1].body, { refresh_token: 'R2' }, 'never replays the spent R1')
  calls[1].resolve(json(200, { access_token: 'A3', refresh_token: 'R3' }))
  assert.equal(await next, true)
  assert.equal(tokens.refresh, 'R3')
})

test('a 401 for a request sent with an access token that was already replaced retries without refreshing', async () => {
  reset('A2', 'R2')
  assert.equal(await refreshTokens('A1'), true)
  assert.equal(calls.length, 0, 'the late 401 must not spend R2')
})

test('a failed refresh resolves false for every waiter and keeps no stale in-flight promise', async () => {
  reset()
  const both = Promise.all([refreshTokens(), refreshTokens()])
  await tick()
  assert.equal(calls.length, 1)
  calls[0].resolve(json(401, { error: { code: 'unauthorized', message: 'Refresh token reuse detected' } }))
  assert.deepEqual(await both, [false, false])
  const again = refreshTokens()
  await tick()
  assert.equal(calls.length, 2, 'a later refresh starts a new request')
  calls[1].reject(new Error('offline'))
  assert.equal(await again, false)
})

test('another tab rotating the token while this one waits for the lock means no second refresh', async () => {
  reset()
  const held: Array<() => void> = []
  const original = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: {
      locks: {
        request: (_name: string, cb: () => Promise<unknown>) =>
          new Promise((resolve) => held.push(() => resolve(cb()))),
      },
    },
  })
  try {
    const p = refreshTokens()
    await tick()
    store.set('vd_refresh_token', 'R2-from-other-tab') // the other tab finished its refresh first
    store.set('vd_access_token', 'A2-from-other-tab')
    held.shift()!()
    assert.equal(await p, true)
    assert.equal(calls.length, 0, 'R1 was already spent by the other tab')
  } finally {
    if (original) Object.defineProperty(globalThis, 'navigator', original)
    else delete (globalThis as { navigator?: unknown }).navigator
  }
})

test('logout revokes the refresh token server-side and clears local tokens, even if the request fails', async () => {
  reset()
  const p = logout()
  await tick()
  assert.equal(calls.length, 1)
  assert.equal(calls[0].url, '/v1/auth/logout')
  assert.deepEqual(calls[0].body, { refresh_token: 'R1' })
  calls[0].reject(new Error('offline'))
  await p
  assert.equal(tokens.access, null)
  assert.equal(tokens.refresh, null)
})
