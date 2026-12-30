import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter, Trend } from 'k6/metrics';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';
const ACCOUNT_COUNT = Number(__ENV.ACCOUNT_COUNT || 20);
const RUN_ID = `${Date.now()}-${Math.floor(Math.random() * 100000)}`;

const transferLatency = new Trend('transfer_latency', true);
const replayedCounter = new Counter('idempotent_replays');

export const options = {
  stages: [
    { duration: '30s', target: 10 },
    { duration: '1m', target: 50 },
    { duration: '30s', target: 10 },
    { duration: '10s', target: 0 },
  ],
  thresholds: {
    http_req_duration: ['p(95)<500'],
    http_req_failed: ['rate<0.01'],
    checks: ['rate>0.99'],
    transfer_latency: ['p(95)<500'],
  },
};

function jsonHeaders(extra = {}) {
  return { 'Content-Type': 'application/json', ...extra };
}

export function setup() {
  const accounts = [];
  for (let i = 0; i < ACCOUNT_COUNT; i++) {
    const res = http.post(
      `${BASE_URL}/api/v1/accounts`,
      JSON.stringify({
        name: `k6 account ${i}`,
        account_number: `K6-${RUN_ID}-${i}`,
        initial_balance: '1000000.0000',
      }),
      { headers: jsonHeaders() },
    );
    if (res.status !== 201) {
      throw new Error(`setup failed creating account ${i}: ${res.status} ${res.body}`);
    }
    accounts.push(res.json('id'));
  }
  return { accounts };
}

export default function (data) {
  const accounts = data.accounts;
  const fromIdx = Math.floor(Math.random() * accounts.length);
  let toIdx = Math.floor(Math.random() * accounts.length);
  if (toIdx === fromIdx) {
    toIdx = (toIdx + 1) % accounts.length;
  }

  // Deterministic per-(VU, iteration) key: retrying this iteration is safe.
  const idempotencyKey = `k6-${RUN_ID}-${__VU}-${__ITER}`;
  const amount = (Math.random() * 100 + 0.01).toFixed(4);
  const payload = {
    source_account_id: accounts[fromIdx],
    destination_account_id: accounts[toIdx],
    amount,
    currency: 'USD',
    description: 'k6 load test transfer',
  };

  const res = http.post(`${BASE_URL}/api/v1/transfers`, JSON.stringify(payload), {
    headers: jsonHeaders({ 'Idempotency-Key': idempotencyKey }),
    tags: { endpoint: 'transfers' },
  });

  transferLatency.add(res.timings.duration);
  if (res.headers['X-Idempotent-Replay']) {
    replayedCounter.add(1);
  }

  const ok = check(res, {
    'transfer accepted': (r) => r.status === 201 || r.status === 200,
    'amount returned': (r) => r.json('amount') === amount,
    'request-id present': (r) => Boolean(r.headers['X-Request-ID']),
    'not rate limited': (r) => r.status !== 429,
  });

  if (res.status === 429) {
    sleep(Number(res.headers['Retry-After'] || 1));
  } else if (!ok) {
    console.warn(`transfer failed: ${res.status} ${res.body}`);
  }
  sleep(0.1);
}
