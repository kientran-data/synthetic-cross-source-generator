
import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = 'http://127.0.0.1:8088';
const TOKEN = __ENV.GATEWAY_TOKEN;

if (!TOKEN) {
    throw new Error('Missing GATEWAY_TOKEN');
}

export const options = {
    vus: 1,
    duration: '30s',

    discardResponseBodies: true,

    summaryTrendStats: [
        'avg', 'min', 'med', 'max',
        'p(90)', 'p(95)', 'p(99)'
    ],

    thresholds: {
        http_req_failed: [{
            threshold: 'rate<0.01',
            abortOnFail: true,
            delayAbortEval: '10s'
        }],

        checks: ['rate>0.99'],

        http_req_duration: [
            'p(95)<500',
            {
                threshold: 'p(95)<2000',
                abortOnFail: true,
                delayAbortEval: '10s'
            }
        ],

        'http_req_duration{api:bhxh}': [
            'p(95)<500'
        ],

        'http_req_duration{api:camera}': [
            'p(95)<500'
        ]
    }
};

const headers = {
    Authorization: `Bearer ${TOKEN}`,
    Accept: 'application/json'
};

export default function () {

    const bhxh = http.get(
        `${BASE_URL}/api/v1/bhxh` +
        '?from_date=2026-01-01' +
        '&to_date=2026-09-30' +
        '&page=1&page_size=100',
        {
            headers,
            timeout: '10s',
            redirects: 0,
            tags: { api: 'bhxh' }
        }
    );

    check(bhxh, {
        'BHXH returns 200': r => r.status === 200
    });

    const camera = http.get(
        `${BASE_URL}/api/v1/camera/observations` +
        '?observed_at_from=2026-10-20' +
        '&observed_at_to=2026-10-26' +
        '&page=1&page_size=100',
        {
            headers,
            timeout: '10s',
            redirects: 0,
            tags: { api: 'camera' }
        }
    );

    check(camera, {
        'Camera returns 200': r => r.status === 200
    });

    sleep(0.5);
}
