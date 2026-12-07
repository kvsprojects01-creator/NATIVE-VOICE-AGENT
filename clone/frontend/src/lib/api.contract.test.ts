// Contract test: every HTTP call the UI makes must exist in the backend's generated route inventory
// (clone/backend/ROUTES.md), and the WebSocket close code the UI treats as "auth rejected" must be the one the
// backend sends. Run: npm test
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { WS_CLOSE, backoffMs, isAuthClose } from './ws.ts'

const SRC = new URL('..', import.meta.url).pathname
const BACKEND = new URL('../../../backend/', import.meta.url).pathname
const norm = (p: string) => p.replace(/\{[^}]+\}/g, '{}')

const routes = new Set(
  [...readFileSync(join(BACKEND, 'ROUTES.md'), 'utf8').matchAll(/^\| (\w+) \| `([^`]+)`/gm)].map((m) => `${m[1]} ${norm(m[2])}`),
)

/** (method, path) for each RTK Query endpoint in api.ts; `${action}`-style segments expand to their literal union. */
function apiCalls(): string[] {
  const src = readFileSync(join(SRC, 'lib/api.ts'), 'utf8')
  const blocks = src.split(/\n {4}(?=\w+: b\.(?:query|mutation)<)/).slice(1)
  const out: string[] = []
  for (const block of blocks) {
    const name = block.slice(0, block.indexOf(':'))
    const tpl = block.match(/(?:post\(|url: |query: \([^)]*\) => )([`'])(\/[^`']*)\1/)
    assert.ok(tpl, `${name}: no URL found`)
    const method = block.match(/method: '(\w+)'/)?.[1] ?? (/post\(/.test(block) ? 'POST' : 'GET')
    let paths = [tpl[2].split('?')[0].replace(/\$\{qs\(.*$/, '')] // a trailing ${qs(...)} is the query string
    for (const v of tpl[2].matchAll(/\$\{(\w+)\}/g)) {
      const union = block.match(new RegExp(`${v[1]}: ((?:'[^']+'(?: \\| )?)+)`))
      const values = union ? [...union[1].matchAll(/'([^']+)'/g)].map((m) => m[1]) : ['{}']
      paths = paths.flatMap((p) => values.map((val) => p.replace(v[0], val)))
    }
    paths = paths.map((p) => p.replace(/\$\{[^}]+\}/g, '{}'))
    out.push(...paths.map((p) => `${method} /v1${p}`))
  }
  return out
}

/** Literal `/v1/...` paths used outside RTK Query (downloads, refresh). Treated as GET unless known POST. */
function literalCalls(): string[] {
  const files = readdirSync(SRC, { recursive: true }).map(String).filter((f) => /\.tsx?$/.test(f) && !f.endsWith('.test.ts'))
  const out: string[] = []
  for (const f of files) {
    const src = readFileSync(join(SRC, f), 'utf8')
    for (const m of src.matchAll(/[`'](\/v1\/[^`'?$]*(?:\$\{[^}]+\}[^`'?$]*)*)/g)) {
      const p = m[1].replace(/\$\{[^}]+\}/g, '{}')
      if (p === '/v1/ws') continue
      // fetch(url, { method: 'POST', ... }): the method follows the literal inside the same call
      const init = src.slice(m.index! + m[0].length, m.index! + m[0].length + 80)
      const method = /^[`']\s*,\s*\{\s*method:\s*'(\w+)'/.exec(init)?.[1] ?? 'GET'
      out.push(`${method} ${p}`)
    }
  }
  return out
}

test('route inventory is readable', () => assert.ok(routes.size > 100, `only ${routes.size} routes parsed`))

test('every RTK Query endpoint exists in the backend', () => {
  const calls = apiCalls()
  assert.ok(calls.length > 80, `only ${calls.length} endpoints parsed`)
  assert.deepEqual(calls.filter((c) => !routes.has(norm(c))), [])
})

test('every literal /v1 path (downloads, refresh) exists in the backend', () => {
  const calls = literalCalls()
  assert.ok(calls.length >= 3)
  assert.deepEqual(calls.filter((c) => !routes.has(norm(c))), [])
})

test('WebSocket: backend closes bad tokens with the code the UI treats as auth failure', () => {
  const misc = readFileSync(join(BACKEND, 'app/routers/misc.py'), 'utf8')
  const codes = [...misc.matchAll(/websocket\.close\(code=(\d+)/g)].map((m) => Number(m[1]))
  assert.deepEqual(codes, [WS_CLOSE.unauthorized])
  assert.ok(routes.has('GET /v1/ws') || /\/v1\/ws/.test(readFileSync(join(BACKEND, 'ROUTES.md'), 'utf8')))
  assert.equal(isAuthClose(4401), true)
  assert.equal(isAuthClose(1008), true)
  assert.equal(isAuthClose(1006), false) // network drop: reconnect, keep the session
  assert.equal(isAuthClose(1000), false)
})

test('reconnect backoff doubles and caps at 30 s', () => {
  assert.deepEqual([0, 1, 2, 5, 10].map(backoffMs), [1000, 2000, 4000, 30000, 30000])
})
