import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';

// Staging-only load test for the jobs API.
// NEVER run against production (nairobidevops.org) without separate explicit approval.
// Target: staging.nairobidevops.org via K6_BASE_URL env var.

const BASE_URL = __ENV.K6_BASE_URL || 'https://staging.nairobidevops.org';

const errorCount = new Counter('errors');

export const options = {
  stages: [
    { duration: '10s', target: 10 },   // ramp up to 10 VUs
    { duration: '20s', target: 10 },   // hold at 10 VUs
    { duration: '10s', target: 0 },    // ramp down
  ],
  thresholds: {
    http_req_duration: ['p(95)<500'],  // 95% of requests under 500ms
    http_req_failed: ['rate<0.01'],     // error rate under 1%
    errors: ['count<50'],               // fewer than 50 errors total
  },
};

const params = {
  page: 1,
  per_page: 20,
  track: 'core',
};

export default function () {
  const res = http.get(`${BASE_URL}/job/api/jobs`, { params });

  const success = check(res, {
    'status is 200': (r) => r.status === 200,
    'has jobs array': (r) => r.json('jobs') !== undefined,
    'response time < 500ms': (r) => r.timings.duration < 500,
  });

  if (!success) {
    errorCount.add(1);
  }

  sleep(1);
}

export function handleSummary(data) {
  return {
    'stdout': JSON.stringify({
      checks: data.checks,
      http_req_duration: data.metrics.http_req_duration,
      errors: data.metrics.errors,
    }, null, 2),
  };
}
