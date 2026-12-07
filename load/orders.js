// k6 load test for the orders API.
// Run: docker compose --profile load up k6   (or: k6 run -e BASE_URL=http://localhost:8000 load/orders.js)
import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';
const ITEMS = ['keyboard', 'mouse', 'monitor', 'laptop', 'headset'];

export const options = {
  scenarios: {
    shoppers: {
      executor: 'ramping-vus',
      stages: [
        { duration: __ENV.RAMP || '30s', target: Number(__ENV.VUS || 10) },
        { duration: __ENV.HOLD || '2m', target: Number(__ENV.VUS || 10) },
        { duration: '15s', target: 0 },
      ],
    },
  },
  // The same targets as the SLOs: the test fails if they are not met.
  thresholds: {
    'http_req_failed{expected_response:true}': ['rate<0.005'],
    http_req_duration: ['p(99)<300'],
    checks: ['rate>0.99'],
  },
};

// 409 (out of stock) is a valid business answer, not a failure.
http.setResponseCallback(http.expectedStatuses(201, 409));

export default function () {
  const item = ITEMS[Math.floor(Math.random() * ITEMS.length)];
  const res = http.post(`${BASE_URL}/orders`, JSON.stringify({ item, qty: 1 + Math.floor(Math.random() * 3) }), {
    headers: { 'Content-Type': 'application/json' },
    tags: { name: 'POST /orders' },
  });
  check(res, { 'order accepted or out of stock': (r) => r.status === 201 || r.status === 409 });
  sleep(0.2 + Math.random() * 0.3);
}
