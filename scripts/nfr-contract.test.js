import assert from 'node:assert/strict'
import test from 'node:test'
import { isExpectedConflict } from './nfr-contract.js'

test('TC-062 permits only confirmed shared-slot contention in review or confirm', () => {
  const overlap = { detail: { code: 'BOOKING_CONFLICT' } }
  const booked = { detail: { code: 'SLOT_UNAVAILABLE', reason: 'BOOKED' } }
  for (const operation of ['review', 'confirm']) {
    assert.equal(isExpectedConflict(operation, 409, overlap), true)
    assert.equal(isExpectedConflict(operation, 409, booked), true)
    for (const payload of [
      null,
      { detail: { code: 'SLOT_UNAVAILABLE', reason: 'BLOCKED' } },
      { detail: { code: 'SLOT_UNAVAILABLE' } },
      { detail: { code: 'QUOTE_CHANGED' } },
      { detail: { code: 'database_conflict' } },
    ]) assert.equal(isExpectedConflict(operation, 409, payload), false)
  }
  for (const operation of ['search', 'detail', 'availability', 'preview', 'cancel'])
    assert.equal(isExpectedConflict(operation, 409, booked), false)
  assert.equal(isExpectedConflict('confirm', 422, booked), false)
})
