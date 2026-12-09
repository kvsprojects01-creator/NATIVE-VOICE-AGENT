// Regression guard: an expression-bodied effect returns its value to React as the cleanup. Chrome's
// scrollIntoView now returns a Promise, which crashed the employee Test tab ("destroy is not a function").
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'

const SRC = new URL('..', import.meta.url).pathname

test('effects use a block body so they never return a non-function cleanup', () => {
  const bad = readdirSync(SRC, { recursive: true }).map(String).filter((f) => f.endsWith('.tsx') || (f.endsWith('.ts') && !f.endsWith('.test.ts')))
    .flatMap((f) => readFileSync(join(SRC, f), 'utf8').split('\n').map((l, i) => [f, i + 1, l] as const))
    .filter(([, , l]) => /use(Layout)?Effect\(\s*(async\s*)?\(\)\s*=>\s*[^{\s]/.test(l))
    .map(([f, n]) => `${f}:${n}`)
  assert.deepEqual(bad, [])
})
