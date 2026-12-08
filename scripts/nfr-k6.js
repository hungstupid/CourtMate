import http from 'k6/http'
import exec from 'k6/execution'
import { sleep } from 'k6'
import { Counter, Rate, Trend } from 'k6/metrics'
import { isExpectedConflict } from './nfr-contract.js'

const fixture = JSON.parse(open(__ENV.FIXTURE_PATH || '/fixture.json'))
const base = __ENV.BASE_URL || 'http://host.docker.internal:8017'
if (!/^http:\/\/(localhost|127\.0\.0\.1|host\.docker\.internal):[0-9]+$/.test(base))
  throw new Error('The PA4 workload requires an isolated local API.')

const reads = new Trend('srs_read_ms', true)
const writes = new Trend('srs_write_ms', true)
const errors = new Rate('srs_unexpected_errors')
const conflicts = new Counter('srs_expected_conflicts')
const failures = new Counter('srs_unexpected_failures')
const successes = new Counter('srs_successful_requests')
const requests = new Counter('srs_steady_requests')
const operations = ['search', 'detail', 'availability', 'preview', 'review', 'confirm', 'cancel']
export const options = {
  scenarios: {
    warmup: { executor: 'constant-vus', vus: 30, duration: '5s', gracefulStop: '0s' },
    steady: { executor: 'constant-vus', vus: 30, duration: '60s', startTime: '5s', gracefulStop: '5s' },
  },
  thresholds: {
    srs_read_ms: ['p(95)<800'],
    srs_write_ms: ['p(95)<1500'],
    srs_unexpected_errors: ['rate<0.01'],
    ...Object.fromEntries(operations.map(operation => [
      `srs_successful_requests{operation:${operation}}`, ['count>0'],
    ])),
  },
  discardResponseBodies: false,
}

function request(operation, method, path, status, validate, body) {
  const write = method === 'POST'
  const headers = { Accept: 'application/json' }
  if (write) {
    headers.Authorization = `Bearer ${fixture.tokens[(exec.vu.idInTest - 1) % 30]}`
    headers['Content-Type'] = 'application/json'
  }
  const result = http.request(method, `${base}${path}`, body === undefined ? null : JSON.stringify(body), {
    headers,
    timeout: '10s',
    redirects: 0,
    tags: { name: operation },
  })
  let payload = null
  try {
    payload = result.json()
  } catch {
    // A response that cannot be decoded as JSON fails the contract.
  }
  const valid = result.status === status && payload !== null && validate(payload)
  if (exec.scenario.name === 'steady') {
    const tags = { operation }
    const expected = isExpectedConflict(operation, result.status, payload)
    if (!valid && !expected) {
      const code = payload?.detail?.code
      const reason = typeof code === 'string' && /^[a-zA-Z_]{3,48}$/.test(code)
        ? ` (${code})`
        : ''
      console.warn(`Unexpected ${operation} response: HTTP ${result.status}${reason}`)
    }
    const latency = write ? writes : reads
    latency.add(result.timings.duration, tags)
    requests.add(1, tags)
    conflicts.add(expected ? 1 : 0, tags)
    failures.add(!valid && !expected ? 1 : 0, tags)
    successes.add(valid ? 1 : 0, tags)
    errors.add(!valid && !expected, tags)
  }
  return valid ? payload : null
}

function slotList(rows, ids, idKey) {
  return Array.isArray(rows) && rows.length === ids.length &&
    rows.every((row, index) => row?.[idKey] === ids[index] && row.price_vnd === 120000)
}

export default function () {
  const i = exec.scenario.iterationInTest % 5
  const courtPath = `/api/courts/${fixture.court}`
  if (i === 0) {
    request('search', 'GET', `/api/courts?q=${encodeURIComponent(`Benchmark ${fixture.marker}`)}`, 200,
      (rows) => Array.isArray(rows) && rows.length === 1 && rows[0]?.id === fixture.court)
  } else if (i === 1) {
    request('detail', 'GET', courtPath, 200,
      (court) => court.id === fixture.court && court.active === true && court.max_players === 8)
  } else if (i === 2) {
    request('availability', 'GET', `${courtPath}/availability?date=${fixture.date}`, 200,
      (day) => day.court_id === fixture.court && day.playing_date === fixture.date &&
        day.timezone === 'Asia/Ho_Chi_Minh' && slotList(day.slots, fixture.slots, 'id') &&
        day.slots.every((slot) => ['AVAILABLE', 'BOOKED'].includes(slot.status)))
  } else if (i === 3) {
    request('preview', 'GET', `${courtPath}/preview`, 200,
      (preview) => Array.isArray(preview.slots) && preview.slots.every((slot) =>
        fixture.slots.includes(slot?.id) && slot.status === 'AVAILABLE' && slot.price_vnd === 120000))
  } else {
    const offset = (exec.vu.idInTest - 1) % 7
    const slot_ids = fixture.slots.slice(offset, offset + 2)
    const review = request('review', 'POST', '/api/bookings/review', 200,
      (quote) => quote.court_id === fixture.court && quote.total_price_vnd === 240000 &&
        quote.duration_minutes === 120 && /^[0-9a-f]{64}$/.test(quote.quote) &&
        /^[0-9a-f-]{36}$/.test(quote.confirmation_id) &&
        slotList(quote.slots, slot_ids, 'id'), { slot_ids })
    if (review) {
      const confirmation = request('confirm', 'POST', '/api/bookings', 201,
        (booking) => booking.id === review.confirmation_id && booking.court_id === fixture.court &&
          booking.status === 'CONFIRMED' && booking.total_price_vnd === 240000 &&
          slotList(booking.slots, slot_ids, 'slot_id'), { slot_ids, quote: review.quote })
      if (confirmation) {
        request('cancel', 'POST', `/api/bookings/${confirmation.id}/cancel`, 200,
          (booking) => booking.id === confirmation.id && booking.status === 'CANCELLED' &&
            booking.total_price_vnd === 240000 && slotList(booking.slots, slot_ids, 'slot_id'))
      }
    }
  }
  sleep(1)
}
