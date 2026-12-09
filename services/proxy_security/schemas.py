import hashlib
import hmac
import math
import re

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException


SOURCE_FIELDS = set("""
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


NUMERIC_FIELDS = {
    "latitude",
    "longitude",
    "confidence_score",
    "speed_kph",
}

TIME_FIELDS = {
    "observed_at",
    "source_updated_at",
}

TEXT_FIELDS = (
    SOURCE_FIELDS
    - NUMERIC_FIELDS
    - TIME_FIELDS
    - {"lane_number"}
)

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def timestamp(value, field):
    if not isinstance(value, str) or len(value.strip()) < 16:
        raise HTTPException(
            422, f"{field} must include date and time"
        )

    s = value.strip()

    try:
        if s[2] == "-" and s[5] == "-":
            dt = datetime.strptime(
                s, "%d-%m-%Y %H:%M:%S"
            )
        else:
            dt = datetime.fromisoformat(
                s.replace("Z", "+00:00")
            )

        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=VN_TZ)

        dt = dt.astimezone(timezone.utc)

    except (ValueError, OverflowError):
        raise HTTPException(
            422, f"Invalid {field}"
        ) from None

    if dt.microsecond % 1000:
        raise HTTPException(
            422,
            f"{field} must have millisecond precision or less"
        )

    return dt


def validate_payload(payload, key: str) -> int:

    if not isinstance(payload, dict):
        raise HTTPException(422, "Expected a JSON object")

    batch = "events" in payload

    if batch:
        if (
            set(payload) != {"events"}
            or not isinstance(payload["events"], list)
        ):
            raise HTTPException(
                422,
                "Batch body must contain only an events list"
            )

        rows = payload["events"]

    else:
        rows = [payload]

    if not 1 <= len(rows) <= 1000:
        raise HTTPException(
            422, "Expected 1 to 1000 events"
        )

    ids = []

    for i, row in enumerate(rows):

        # Validate object and schema
        if not isinstance(row, dict):
            raise HTTPException(
                422, f"Event {i}: expected a JSON object"
            )

        if set(row) != SOURCE_FIELDS:
            raise HTTPException(
                422,
                {
                    "event_index": i,
                    "missing": sorted(
                        SOURCE_FIELDS - set(row)
                    ),
                    "extra": sorted(
                        set(row) - SOURCE_FIELDS
                    ),
                },
            )

        # Validate text fields
        for field in sorted(TEXT_FIELDS):
            if (
                not isinstance(row[field], str)
                or not row[field].strip()
            ):
                raise HTTPException(
                    422,
                    f"Event {i}: {field} must be non-empty text"
                )

        oid = row["observation_id"]

        if not re.fullmatch(r"[A-Za-z0-9_-]+", oid):
            raise HTTPException(
                422, "Invalid observation_id"
            )

        if not re.fullmatch(
            r"[A-Z0-9]+",
            row["detected_plate_number"]
        ):
            raise HTTPException(
                422, "Invalid detected_plate_number"
            )

        # Validate numeric types
        for field in sorted(NUMERIC_FIELDS):
            value = row[field]

            if type(value) not in (int, float):
                raise HTTPException(
                    422, f"{field} must be a number"
                )

            try:
                finite = math.isfinite(value)
            except OverflowError:
                finite = False

            if not finite:
                raise HTTPException(
                    422, f"{field} must be finite"
                )

        # Validate numeric ranges
        for field, low, high in [
            ("latitude", -90, 90),
            ("longitude", -180, 180),
            ("confidence_score", 0, 1),
        ]:
            if not low <= row[field] <= high:
                raise HTTPException(
                    422, f"{field} out of range"
                )

        if row["speed_kph"] < 0:
            raise HTTPException(
                422, "speed_kph must be non-negative"
            )

        if (
            type(row["lane_number"]) is not int
            or not 1 <= row["lane_number"] <= 2**63 - 1
        ):
            raise HTTPException(
                422, "lane_number must be a positive integer"
            )

        # Validate timestamps
        if timestamp(
            row["source_updated_at"], "source_updated_at"
        ) < timestamp(
            row["observed_at"], "observed_at"
        ):
            raise HTTPException(
                422,
                "source_updated_at precedes observed_at"
            )

        ids.append(oid)

    # Validate Idempotency-Key
    if batch:
        expected = "batch-" + hashlib.sha256(
            "\x1f".join(ids).encode()
        ).hexdigest()
    else:
        expected = ids[0]

    if not hmac.compare_digest(
        key.encode(),
        expected.encode()
    ):
        raise HTTPException(
            422, "Incorrect Idempotency-Key"
        )

    return len(rows)


def valid_ack(body, count: int) -> bool:

    if (
        not isinstance(body, dict)
        or body.get("ok") is not True
    ):
        return False

    counts = [
        body.get(k)
        for k in (
            "accepted_count",
            "inserted_count",
            "duplicates",
        )
    ]

    if any(
        type(n) is not int or n < 0
        for n in counts
    ):
        return False

    accepted, inserted, duplicates = counts

    return (
        accepted == count
        and inserted + duplicates == accepted
    )