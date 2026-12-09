"""Live BUG-04 regression script: Camera Webhook API payload & schema validation.

Run from the repository root:
    python tests/regression/test_camera_webhook_validation_regression.py
Uses the running Camera Webhook API, not a mock. Standard library only.
A successful control request can persist one synthetic test event.
"""
import argparse
import copy
import csv
import getpass
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CAMERA_CSV = REPO_ROOT / 'output' / 'sources' / 'src_camera_observation.csv'

FIELDS = set('''observation_id camera_id location_code camera_name road_name
province_name latitude longitude observed_at detected_plate_number
 detected_plate_color detected_vehicle_type confidence_score speed_kph
lane_number image_snapshot_path observation_direction camera_location_address
camera_managing_agency source_updated_at plate_crop_image_path'''.split())


def load_event(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if set(reader.fieldnames or []) != FIELDS:
            raise ValueError('CSV schema does not match the 21-field Camera contract')
        event = next(reader, None)
    if event is None:
        raise ValueError('Camera CSV is empty')
    for field in ('latitude', 'longitude', 'confidence_score', 'speed_kph'):
        event[field] = float(event[field])
    event['lane_number'] = int(event['lane_number'])
    # Use a fresh synthetic ID; never overwrite an existing observation.
    event['observation_id'] = 'OBS_TEST_BUG04_' + uuid4().hex.upper()
    return event


def send(url, token, event):
    request = Request(
        url, data=json.dumps(event, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json',
                 'Authorization': 'Bearer ' + token,
                 'Idempotency-Key': event['observation_id']},
        method='POST',
    )
    try:
        with urlopen(request, timeout=15) as response:
            status, raw = response.status, response.read()
    except HTTPError as exc:
        with exc:
            status, raw = exc.code, exc.read()
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError):
        body = None
    return status, body


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://localhost:8080/api/camera/events')
    parser.add_argument('--csv', type=Path,
                        default=DEFAULT_CAMERA_CSV)
    args = parser.parse_args()
    token = os.environ.get('CAMERA_WEBHOOK_BEARER_TOKEN') or getpass.getpass('Webhook Bearer Token (input hidden): ')
    if not token.strip():
        print('ERROR: Bearer Token is required.', file=sys.stderr)
        return 2
    try:
        event = load_event(args.csv)
        print('Synthetic test observation_id:', event['observation_id'])
        print('NOTE: the valid control event may be stored in the running receiver.')
        status, body = send(args.url, token, event)
        if not (status == 200 and isinstance(body, dict) and body.get('ok') is True
                and body.get('accepted_count') == 1 and body.get('inserted_count') == 1
                and body.get('duplicates') == 0):
            print(f'BLOCKED: valid control expected HTTP 200 and one insert; got HTTP {status}, {body!r}')
            print('Check token, CSV, service health and database before testing validation.')
            return 2
        print('PASS: valid control -> HTTP 200, inserted_count=1')
        # Each case starts from the same valid event and changes exactly one field.
        # Same ID/key reduces the risk of storing malformed new records if validation
        # regresses; a 409 is still a FAIL, not a successful validation rejection.
        cases = [
            ('latitude wrong type', 'latitude', 'invalid', 'latitude must be a number'),
            ('latitude out of range', 'latitude', 100, 'latitude out of range'),
            ('longitude out of range', 'longitude', -181, 'longitude out of range'),
            ('confidence negative', 'confidence_score', -10, 'confidence_score out of range'),
            ('confidence above one', 'confidence_score', 1.1, 'confidence_score out of range'),
            ('speed negative', 'speed_kph', -50, 'speed_kph must be non-negative'),
            ('boolean numeric', 'speed_kph', True, 'speed_kph must be a number'),
            ('lane fractional', 'lane_number', 1.5, 'lane_number must be a positive integer'),
            ('lane zero', 'lane_number', 0, 'lane_number must be a positive integer'),
            ('camera ID empty', 'camera_id', '', 'Event 0: camera_id must be non-empty text'),
            ('invalid timestamp', 'observed_at', 'invalid-date', 'observed_at must include date and time'),
            ('reversed timestamps', 'source_updated_at', '2000-01-01T00:00:00Z', 'source_updated_at precedes observed_at'),
        ]
        passed = 1
        for name, field, value, expected in cases:
            payload = copy.deepcopy(event)
            payload[field] = value
            status, body = send(args.url, token, payload)
            detail = body.get('detail') if isinstance(body, dict) else None
            ok = status == 422 and detail == expected
            passed += int(ok)
            print(f'{"PASS" if ok else "FAIL"}: {name} -> HTTP {status}, detail={detail!r}')
            if not ok:
                print(f'      Expected HTTP 422, detail={expected!r}')
        # Check schema independently; expected response contains missing/extra keys.
        for name, missing in [('missing field', True), ('extra field', False)]:
            payload = copy.deepcopy(event)
            if missing:
                del payload['road_name']
                expected = {'event_index': 0, 'missing': ['road_name'], 'extra': []}
            else:
                payload['unexpected_field'] = 'test'
                expected = {'event_index': 0, 'missing': [], 'extra': ['unexpected_field']}
            status, body = send(args.url, token, payload)
            detail = body.get('detail') if isinstance(body, dict) else None
            ok = status == 422 and detail == expected
            passed += int(ok)
            print(f'{"PASS" if ok else "FAIL"}: {name} -> HTTP {status}, detail={detail!r}')
            if not ok:
                print(f'      Expected HTTP 422, detail={expected!r}')
        total = 1 + len(cases) + 2
        print(f'\nRESULT: {passed}/{total} PASS, {total-passed} FAIL')
        return 0 if passed == total else 1
    except (OSError, ValueError, KeyError, URLError) as exc:
        print(f'BLOCKED: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
