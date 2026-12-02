// Run: node --experimental-strip-types src/lib/csv.test.ts
import assert from 'node:assert/strict'
import { normalizePhone, parseCsv } from './csv.ts'

assert.deepEqual(parseCsv('name,phone\r\n"Rao, K",98765 43210\n"say ""hi""",+919876543210\n\n'), [['name', 'phone'], ['Rao, K', '98765 43210'], ['say "hi"', '+919876543210']])
assert.deepEqual(parseCsv('a\n"multi\nline"'), [['a'], ['multi\nline']])
assert.equal(normalizePhone('98765 43210'), '+919876543210')
assert.equal(normalizePhone('09876543210'), '+919876543210')
assert.equal(normalizePhone('919876543210'), '+919876543210')
assert.equal(normalizePhone('+1 415 555 0100'), '+14155550100')
assert.equal(normalizePhone('12345'), null)
console.log('csv ok')
