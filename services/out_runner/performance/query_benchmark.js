import http from 'k6/http';
import { check, sleep } from 'k6';

const targetUrl = __ENV.TARGET_URL;
const bearerToken = __ENV.TARGET_BEARER_TOKEN || '';
const targetVus = parseInt(__ENV.TARGET_VUS || '2', 10);
const targetDuration = __ENV.TARGET_DURATION || '10s';
const targetRps = __ENV.TARGET_RPS ? parseFloat(__ENV.TARGET_RPS) : 0;

export const options = targetRps > 0
  ? {
      scenarios: {
        constant_rate: {
          executor: 'constant-arrival-rate',
          rate: Math.max(1, Math.round(targetRps)),
          timeUnit: '1s',
          duration: targetDuration,
          preAllocatedVUs: Math.max(1, targetVus),
          maxVUs: Math.max(targetVus * 2, 10),
        },
      },
      summaryTrendStats: ['min', 'avg', 'med', 'p(95)', 'p(99)', 'max'],
    }
  : {
      vus: Math.max(1, targetVus),
      duration: targetDuration,
      summaryTrendStats: ['min', 'avg', 'med', 'p(95)', 'p(99)', 'max'],
    };

export default function () {
  const headers = { Accept: 'application/json' };
  if (bearerToken) {
    headers['Authorization'] = `Bearer ${bearerToken}`;
  }
  const res = http.get(targetUrl, { headers });
  check(res, {
    'status is 200': (r) => r.status === 200,
  });
  if (targetRps <= 0) {
    sleep(0.1);
  }
}
