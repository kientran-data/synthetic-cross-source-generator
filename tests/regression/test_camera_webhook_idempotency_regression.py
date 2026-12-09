"""Live BUG-05 regression script: Camera Webhook API idempotency & conflict detection.

Run from the repository root:
    python tests/regression/test_camera_webhook_idempotency_regression.py
Uses the running Camera Webhook API, not a mock. Standard library only.
A successful control request can persist one synthetic test event.
"""

import argparse
import csv
import getpass
import json
import os
import sys

from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CAMERA_CSV = REPO_ROOT / "output" / "sources" / "src_camera_observation.csv"

FIELDS = set("""
    observation_id
    camera_id
    location_code
    camera_name
    road_name
    province_name
    latitude
    longitude
    observed_at
    detected_plate_number
    detected_plate_color
    detected_vehicle_type
    confidence_score
    speed_kph
    lane_number
    image_snapshot_path
    observation_direction
    camera_location_address
    camera_managing_agency
    source_updated_at
    plate_crop_image_path
""".split())


# Load one valid Camera Event from CSV
def load_event(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)

        if set(reader.fieldnames or []) != FIELDS:
            raise ValueError(
                "CSV does not match the 21-field Camera contract"
            )

        event = next(reader, None)

    if event is None:
        raise ValueError("Camera CSV is empty")

    for field in (
        "latitude",
        "longitude",
        "confidence_score",
        "speed_kph",
    ):
        event[field] = float(event[field])

    event["lane_number"] = int(event["lane_number"])

    event["observation_id"] = (
        "OBS_TEST_BUG05_" + uuid4().hex.upper()
    )

    return event


# Send HTTP request
def send(url, token, event):
    request = Request(
        url,
        data=json.dumps(
            event,
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
            "Idempotency-Key": event["observation_id"],
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=15) as response:
            status = response.status
            raw = response.read()

    except HTTPError as exc:
        with exc:
            status = exc.code
            raw = exc.read()

    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError):
        body = None

    return status, body


# Validate ACK
def valid_ack(status, body, inserted, duplicates):
    expected = {
        "accepted_count": 1,
        "inserted_count": inserted,
        "duplicates": duplicates,
    }

    return (
        status == 200
        and isinstance(body, dict)
        and body.get("ok") is True
        and all(
            type(body.get(k)) is int and body[k] == v
            for k, v in expected.items()
        )
    )


# Print test result
def report(name, passed, status, body, expected):
    result = "PASS" if passed else "FAIL"

    print(f"{result}: {name} -> HTTP {status}")
    print(f"      Response: {body!r}")

    if not passed:
        print(f"      Expected: {expected}")

    return int(passed)


def main():
    parser = argparse.ArgumentParser(
        description="Camera regression and idempotency tests"
    )

    parser.add_argument(
        "--url",
        default="http://localhost:8080/api/camera/events",
    )

    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_CAMERA_CSV,
    )

    args = parser.parse_args()

    try:
        token = (
            os.environ.get("CAMERA_WEBHOOK_BEARER_TOKEN")
            or getpass.getpass(
                "Webhook Bearer Token (input hidden): "
            )
        )

        if not token.strip():
            raise ValueError("Bearer Token is required")

        event = load_event(args.csv)

        print("Target URL:", args.url)

        print(
            "Synthetic observation_id / Idempotency-Key:",
            event["observation_id"],
        )

        print(
            "NOTE: one synthetic control event "
            "may be persisted in the receiver.\n"
        )

        # ========================================
        # TEST 01: New valid event
        # ========================================

        status, body = send(args.url, token, event)

        passed = report(
            "Regression: new valid event",
            valid_ack(status, body, 1, 0),
            status,
            body,
            "HTTP 200, ok=true, accepted=1, "
            "inserted=1, duplicates=0",
        )

        if not passed:
            print("\nRESULT: 0/3 PASS, 1 FAIL, 2 NOT TESTED")
            print(
                "Blocked: initial insertion must succeed "
                "before testing retries."
            )
            return 1

        # ========================================
        # TEST 02: Identical retry
        # ========================================

        status, body = send(args.url, token, event)

        passed += report(
            "Regression: identical retry",
            valid_ack(status, body, 0, 1),
            status,
            body,
            "HTTP 200, ok=true, accepted=1, "
            "inserted=0, duplicates=1",
        )

        # ========================================
        # TEST 03: Same ID, different payload
        # ========================================

        changed = dict(event)

        changed["road_name"] = (
            event["road_name"] + " [TEST CONFLICT]"
        )

        status, body = send(args.url, token, changed)

        expected_detail = (
            "Conflicting payload for observation_id="
            + event["observation_id"]
        )

        conflict_ok = (
            status == 409
            and isinstance(body, dict)
            and body.get("detail") == expected_detail
        )

        passed += report(
            "ISSUE-05: same ID, different payload",
            conflict_ok,
            status,
            body,
            f"HTTP 409, detail={expected_detail!r}",
        )

        print(
            f"\nRESULT: {passed}/3 PASS, "
            f"{3 - passed} FAIL"
        )

        return 0 if passed == 3 else 1

    except (
        OSError,
        ValueError,
        KeyError,
        URLError,
        EOFError,
    ) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())