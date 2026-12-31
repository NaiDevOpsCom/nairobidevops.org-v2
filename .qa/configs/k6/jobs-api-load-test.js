import { URL, URLSearchParams } from 'https://jslib.k6.io/url/1.0.0/index.js';
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';

// Staging-only load test for the jobs API.
// NEVER run against production (nairobidevops.org) without separate explicit approval.
// Target: staging.nairobidevops.org via K6_BASE_URL env var.
// Local development may use http://127.0.0.1:8000.

const ALLOWED_HOSTS = new Set([
  'staging.nairobidevops.org',
  '127.0.0.1',
  'localhost',
]);

const rawBaseUrl = __ENV.K6_BASE_URL || 'https://staging.nairobidevops.org';
const parsedUrl = new URL(rawBaseUrl);

if (!ALLOWED_HOSTS.has(parsedUrl.hostname)) {
  throw new Error(
    `Refusing to run load test against unauthorized host '${parsedUrl.hostname}'. ` +
      `Allowed hosts: ${[...ALLOWED_HOSTS].join(', ')}. ` +
      `Set K6_BASE_URL to a staging or local URL.`,
  );
}

const BASE_URL = rawBaseUrl;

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

const queryParams = new URLSearchParams({
  page: '1',
  per_page: '20',
  track: 'core',
});

const jobsApiUrl = `${BASE_URL}/job/api/jobs?${queryParams.toString()}`;

export default function () {
  const res = http.get(jobsApiUrl);

  const success = check(res, {
    'status is 200': (r) => r.status === 200,
    'has jobs array': (r) => Array.isArray(r.json('jobs')),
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
