"""Camera AI webhook receiver with optional MongoDB or bounded RAM storage.

Compatible with Camera Publisher:
  - POST /api/camera/events: one 21-field event, or {"events": [..]}.
  - Idempotency-Key: observation_id for single; batch-<sha256(join(ids, '\\x1f'))> for batch.
  - Optional Bearer auth configured with CAMERA_WEBHOOK_BEARER_TOKEN.
  - POST response still exposes accepted_count and duplicates.
  - GET /received reports statistics from the selected storage mode.

MongoDB uses observation_id as _id for durable event-level deduplication.
RAM mode retains only a bounded window of observation IDs and five recent payloads.
"""

from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import asyncio
import hashlib
import hmac
import logging
import os
from threading import Lock
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo
import json
import math
import re
from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.encoders import jsonable_encoder
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import BulkWriteError, PyMongoError

LOG = logging.getLogger("camera_webhook")
VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")

SOURCE_FIELDS = {
    "observation_id", "camera_id", "location_code", "camera_name", "road_name",
    "province_name", "latitude", "longitude", "observed_at", "detected_plate_number",
    "detected_plate_color", "detected_vehicle_type", "confidence_score", "speed_kph",
    "lane_number", "image_snapshot_path", "observation_direction",
    "camera_location_address", "camera_managing_agency", "source_updated_at",
    "plate_crop_image_path",
}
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

def build_mongo_uri() -> str:
    """Read Mongo connection details from environment (no hardcoded passwords)."""
    # Optional full URI for externally managed MongoDB deployments.
    explicit_uri = os.getenv("MONGO_URI", "").strip()
    if explicit_uri:
        return explicit_uri

    username = os.getenv("MONGO_USERNAME", "").strip()
    password = os.getenv("MONGO_PASSWORD", "")
    if not username or not password:
        raise RuntimeError("Set MONGO_USERNAME and MONGO_PASSWORD, or MONGO_URI")

    host = os.getenv("MONGO_HOST", "mongodb").strip()
    port = int(os.getenv("MONGO_PORT", "27017"))
    auth_source = os.getenv("MONGO_AUTH_SOURCE", "admin")
    return (
        f"mongodb://{quote_plus(username)}:{quote_plus(password)}@{host}:{port}/"
        f"?authSource={quote_plus(auth_source)}"
    )


def parse_timestamp(value, field_name: str):
    """Return BSON-compatible UTC datetime; accept CSV DMY or ISO-8601."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise HTTPException(422, f"{field_name} must be a datetime string or null")
    s = value.strip()
    try:
        if len(s) >= 10 and s[2] == "-" and s[5] == "-":
            result = datetime.strptime(s, "%d-%m-%Y %H:%M:%S")
        else:
            result = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, f"{field_name} must be DD-MM-YYYY HH:MM:SS or ISO-8601")
    # CSV without a timezone uses the project's Vietnam local-time convention.
    if result.tzinfo is None:
        result = result.replace(tzinfo=VN_TZ)
    return result.astimezone(timezone.utc)


def validate_and_normalize(
    payload: dict,
    idempotency_key: str,
):
    batch = "events" in payload

    # 1. Validate request structure.
    if batch:
        if (
            set(payload) != {"events"}
            or not isinstance(payload["events"], list)
        ):
            raise HTTPException(
                422,
                "Batch body must contain only an events list",
            )

        rows = payload["events"]

    else:
        rows = [payload]

    if not rows or len(rows) > 1000:
        raise HTTPException(
            422,
            "Expected 1 to 1000 events",
        )

    ids = []
    normalized = []
    now = datetime.now(timezone.utc)

    for index, row in enumerate(rows):

        # 2. Validate schema.
        if not isinstance(row, dict):
            raise HTTPException(
                422,
                f"Event {index}: expected a JSON object",
            )

        if set(row) != SOURCE_FIELDS:
            raise HTTPException(
                422,
                {
                    "event_index": index,
                    "missing": sorted(
                        SOURCE_FIELDS - set(row)
                    ),
                    "extra": sorted(
                        set(row) - SOURCE_FIELDS
                    ),
                },
            )

        record = dict(row)

        # 3. Validate text fields.
        for field in TEXT_FIELDS:
            value = row[field]

            if (
                not isinstance(value, str)
                or not value.strip()
            ):
                raise HTTPException(
                    422,
                    f"Event {index}: "
                    f"{field} must be non-empty text",
                )

        # 4. Validate identifiers.
        oid = row["observation_id"]

        if not re.fullmatch(r"[A-Za-z0-9_-]+", oid):
            raise HTTPException(
                422,
                "Invalid observation_id",
            )

        if not re.fullmatch(
            r"[A-Z0-9]+",
            row["detected_plate_number"],
        ):
            raise HTTPException(
                422,
                "Invalid detected_plate_number",
            )

        # 5. Validate numeric types.
        for field in NUMERIC_FIELDS:
            value = row[field]

            if type(value) not in (int, float):
                raise HTTPException(
                    422,
                    f"{field} must be a number",
                )

            try:
                value = float(value)
            except OverflowError:
                raise HTTPException(
                    422,
                    f"{field} out of range",
                ) from None

            if not math.isfinite(value):
                raise HTTPException(
                    422,
                    f"{field} must be finite",
                )

            record[field] = value or 0.0

        # 6. Validate numeric ranges.
        if not -90 <= record["latitude"] <= 90:
            raise HTTPException(
                422,
                "latitude out of range",
            )

        if not -180 <= record["longitude"] <= 180:
            raise HTTPException(
                422,
                "longitude out of range",
            )

        if not 0 <= record["confidence_score"] <= 1:
            raise HTTPException(
                422,
                "confidence_score out of range",
            )

        if record["speed_kph"] < 0:
            raise HTTPException(
                422,
                "speed_kph must be non-negative",
            )

        if (
            type(row["lane_number"]) is not int
            or not 1 <= row["lane_number"] <= 2**63 - 1
        ):
            raise HTTPException(
                422,
                "lane_number must be a positive integer",
            )

        # 7. Validate timestamps.
        for field in TIME_FIELDS:
            value = row[field]

            if (
                not isinstance(value, str)
                or len(value.strip()) < 16
            ):
                raise HTTPException(
                    422,
                    f"{field} must include date and time",
                )

            try:
                dt = parse_timestamp(value, field)
            except (OverflowError, ValueError):
                raise HTTPException(
                    422,
                    f"Invalid {field}",
                ) from None

            # MongoDB BSON datetime uses milliseconds.
            if dt.microsecond % 1000:
                raise HTTPException(
                    422,
                    f"{field} must have "
                    "millisecond precision or less",
                )

            record[field] = dt

        # 8. Validate temporal consistency.
        if (
            record["source_updated_at"]
            < record["observed_at"]
        ):
            raise HTTPException(
                422,
                "source_updated_at precedes observed_at",
            )

        # 9. Add internal storage metadata.
        ids.append(oid)

        record["_id"] = oid
        record["received_at"] = now

        normalized.append(record)

    # 10. Verify Idempotency-Key.
    if batch:
        digest = hashlib.sha256(
            "\x1f".join(ids).encode("utf-8")
        ).hexdigest()

        expected_key = "batch-" + digest

    else:
        expected_key = ids[0]

    if not hmac.compare_digest(
        idempotency_key.encode("utf-8"),
        expected_key.encode("utf-8"),
    ):
        raise HTTPException(
            422,
            "Incorrect Idempotency-Key",
        )

    return normalized
def event_fingerprint(doc: dict) -> str:
    """
    Generate a deterministic fingerprint using
    only the original 21 source fields.
    """

    source = {
        field: doc[field]
        for field in SOURCE_FIELDS
    }

    # Normalize equivalent numeric values.
    # Example: 40 and 40.0 represent the same value.
    for field in NUMERIC_FIELDS:
        if type(source[field]) in (int, float):
            source[field] = (
                float(source[field]) or 0.0
            )

    encoded = json.dumps(
        jsonable_encoder(source),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )

    return hashlib.sha256(
        encoded.encode("utf-8")
    ).hexdigest()


def verify_existing_event(
    stored,
    expected_hash,
    oid,
):
    if stored is None:
        raise HTTPException(
            503,
            "MongoDB write not confirmed; retry",
        )

    try:
        matches = (
            event_fingerprint(stored)
            == expected_hash
        )

    except (
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
    ):
        matches = False

    if not matches:
        raise HTTPException(
            409,
            f"Conflicting payload for observation_id={oid}",
        )
def parse_memory_max_seen_ids() -> int:
    """Validate the maximum number of IDs held for temporary deduplication.

    A bounded cache prevents RAM from growing with the complete source dataset.
    These IDs are only used while memory mode is running; no persistence/TTL.
    """
    raw = os.getenv("MEMORY_MAX_SEEN_IDS", "10000").strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError("MEMORY_MAX_SEEN_IDS must be an integer between 1 and 1000000") from exc
    if not 1 <= value <= 1_000_000:
        raise RuntimeError("MEMORY_MAX_SEEN_IDS must be an integer between 1 and 1000000")
    return value


@asynccontextmanager
async def lifespan(app: FastAPI):
    mode = os.getenv("WEBHOOK_STORAGE_MODE", "memory").strip().lower()
    if mode not in {"memory", "mongo"}:
        raise RuntimeError("WEBHOOK_STORAGE_MODE must be 'memory' or 'mongo'")
    app.state.storage_mode = mode

    if mode == "memory":
        # The RAM-only mode must never access MongoDB. Keep a FIFO window of IDs
        # for best-effort deduplication; eject oldest IDs when the cap is reached.
        app.state.memory_lock = Lock()
        app.state.memory_max_seen_ids = parse_memory_max_seen_ids()
        app.state.seen_ids = {}
        app.state.seen_id_order = deque()
        app.state.last_five = deque(maxlen=5)
        app.state.total_requests = 0
        app.state.duplicates = 0
        app.state.accepted_new = 0
        app.state.evicted_ids = 0
        LOG.info(
            "Camera Webhook started in MEMORY mode (MongoDB disabled; max_cached_ids=%d)",
            app.state.memory_max_seen_ids,
        )
        yield
        return

    uri = build_mongo_uri()
    client = MongoClient(uri, tz_aware=True, serverSelectionTimeoutMS=3000)
    try:
        # Compose profiles do not create a hard dependency between Webhook and
        # Mongo. Allow Mongo time to initialize without crashing the Webhook.
        for attempt in range(1, 31):
            try:
                client.admin.command("ping")
                break
            except PyMongoError:
                if attempt == 30:
                    raise RuntimeError("MongoDB did not become ready")
                LOG.warning("MongoDB not ready; retrying (%s/30)", attempt)
                await asyncio.sleep(2)

        database = client[os.getenv("MONGO_DB", "synthetic_camera")]
        app.state.events = database[os.getenv("MONGO_COLLECTION", "camera_events")]
        app.state.stats = database["webhook_stats"]
        app.state.events.create_index(
            [("camera_id", ASCENDING), ("observed_at", DESCENDING)],
            name="idx_camera_observed_at",
        )
        LOG.info("Camera Webhook started in MONGO mode")
        yield
    finally:
        client.close()


app = FastAPI(title="Camera AI Webhook API (optional MongoDB)", lifespan=lifespan)


def check_auth(authorization: str) -> None:
    token = os.getenv("CAMERA_WEBHOOK_BEARER_TOKEN", "")

    # Fail Closed: Reject requests if token is not configured
    if not token.strip():
        raise HTTPException(
            status_code=503,
            detail="Bearer authentication is not configured"
        )

    expected = "Bearer " + token

    # Validate Bearer Token
    if not hmac.compare_digest(authorization, expected):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid Bearer token",
            headers={"WWW-Authenticate": "Bearer"}
        )


@app.get("/health")
def health():
    if app.state.storage_mode == "memory":
        return {"status": "ok", "storage": "memory"}
    try:
        app.state.events.database.client.admin.command("ping")
    except PyMongoError:
        raise HTTPException(503, "MongoDB unavailable")
    return {"status": "ok", "storage": "mongodb"}


@app.post("/api/camera/events")
def receive(
    payload: dict = Body(...),
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
    ),
    authorization: str = Header(
        default="",
        alias="Authorization",
    ),
):
    # BUG-01 and BUG-02 authentication remains unchanged.
    check_auth(authorization)

    # BUG-04: Validate the complete request.
    docs = validate_and_normalize(
        payload,
        idempotency_key,
    )

    by_id = {}
    hashes = {}

    # Detect conflicting observations inside
    # the same request before writing anything.
    for doc in docs:
        oid = doc["observation_id"]
        digest = event_fingerprint(doc)

        if oid in hashes and hashes[oid] != digest:
            raise HTTPException(
                409,
                f"Conflicting payload for observation_id={oid}",
            )

        by_id[oid] = doc
        hashes[oid] = digest

    # ==========================================
    # MEMORY STORAGE
    # ==========================================
    if app.state.storage_mode == "memory":

        with app.state.memory_lock:

            # Check all conflicts before inserting.
            for oid, digest in hashes.items():
                if (
                    oid in app.state.seen_ids
                    and app.state.seen_ids[oid] != digest
                ):
                    raise HTTPException(
                        409,
                        f"Conflicting payload "
                        f"for observation_id={oid}",
                    )

            # Select genuinely new observations.
            pending = [
                doc
                for oid, doc in by_id.items()
                if oid not in app.state.seen_ids
            ]

            for doc in pending:
                oid = doc["observation_id"]

                # Store observation ID and fingerprint.
                app.state.seen_ids[oid] = hashes[oid]

                app.state.seen_id_order.append(oid)

                # Keep the existing bounded cache.
                if (
                    len(app.state.seen_id_order)
                    > app.state.memory_max_seen_ids
                ):
                    oldest_id = (
                        app.state.seen_id_order.popleft()
                    )

                    del app.state.seen_ids[oldest_id]

                    app.state.evicted_ids += 1

                # Preserve the existing response structure.
                app.state.last_five.appendleft(
                    {
                        k: v
                        for k, v in doc.items()
                        if k != "_id"
                    }
                )

            inserted_count = len(pending)

            duplicates = len(docs) - inserted_count

            app.state.total_requests += 1
            app.state.duplicates += duplicates
            app.state.accepted_new += inserted_count

    # ==========================================
    # MONGODB STORAGE
    # ==========================================
    else:
        try:
            events = app.state.events

            # Retrieve observations that already exist.
            existing = {
                doc["_id"]: doc
                for doc in events.find(
                    {
                        "_id": {
                            "$in": list(by_id)
                        }
                    }
                )
            }

            # Reject existing IDs with changed payloads
            # before attempting new inserts.
            for oid, stored in existing.items():
                verify_existing_event(
                    stored,
                    hashes[oid],
                    oid,
                )

            pending = [
                doc
                for oid, doc in by_id.items()
                if oid not in existing
            ]

            inserted_count = 0

            if pending:
                try:
                    result = events.insert_many(
                        pending,
                        ordered=False,
                    )

                    if not result.acknowledged:
                        raise HTTPException(
                            503,
                            "MongoDB write not confirmed; retry",
                        )

                    inserted_count = len(
                        result.inserted_ids
                    )

                except BulkWriteError as exc:
                    details = exc.details or {}

                    errors = details.get(
                        "writeErrors",
                        [],
                    )

                    # Other write errors are not safe ACKs.
                    if (
                        not errors
                        or any(
                            err.get("code") != 11000
                            for err in errors
                        )
                        or details.get(
                            "writeConcernErrors"
                        )
                    ):
                        raise HTTPException(
                            503,
                            "MongoDB write not confirmed; retry",
                        ) from exc

                    inserted_count = int(
                        details.get("nInserted", 0)
                    )

                    # Another request may have inserted
                    # the same observation concurrently.
                    pending_ids = [
                        doc["_id"]
                        for doc in pending
                    ]

                    stored_docs = {
                        doc["_id"]: doc
                        for doc in events.find(
                            {
                                "_id": {
                                    "$in": pending_ids
                                }
                            }
                        )
                    }

                    # Do not blindly accept duplicate-key
                    # errors. Verify the stored payload.
                    for oid in pending_ids:
                        verify_existing_event(
                            stored_docs.get(oid),
                            hashes[oid],
                            oid,
                        )

            duplicates = len(docs) - inserted_count

            # Preserve existing operational counters.
            app.state.stats.update_one(
                {"_id": "global"},
                {
                    "$inc": {
                        "total_requests": 1,
                        "duplicates": duplicates,
                    }
                },
                upsert=True,
            )

        except PyMongoError as exc:
            raise HTTPException(
                503,
                "MongoDB unavailable "
                "or write not confirmed; retry",
            ) from exc

    # ==========================================
    # STRICT ACK CONTRACT
    # ==========================================
    return {
        "ok": True,
        "accepted_count": len(docs),
        "inserted_count": inserted_count,
        "duplicates": duplicates,
    }

@app.get("/received")
def received(
    authorization: str = Header(default="", alias="Authorization")
):
    check_auth(authorization)
    """Backward-compatible inspection endpoint for either storage mode."""
    if app.state.storage_mode == "memory":
        with app.state.memory_lock:
            result = {
                "storage": "memory",
                "total_requests": app.state.total_requests,
                # Cumulative newly accepted observations; after eviction,
                # previously seen IDs can count again if replayed.
                "unique_events": app.state.accepted_new,
                "duplicates": app.state.duplicates,
                "last_5_events": list(app.state.last_five),
                "cached_ids": len(app.state.seen_ids),
                "max_cached_ids": app.state.memory_max_seen_ids,
                "evicted_ids": app.state.evicted_ids,
            }
        return jsonable_encoder(result)

    try:
        counts = app.state.stats.find_one({"_id": "global"}) or {}
        last_five = list(
            app.state.events.find({}, {"_id": 0})
            .sort([("received_at", DESCENDING), ("observation_id", ASCENDING)])
            .limit(5)
        )
        result = {
            "storage": "mongodb",
            "total_requests": counts.get("total_requests", 0),
            "unique_events": app.state.events.count_documents({}),
            "duplicates": counts.get("duplicates", 0),
            "last_5_events": last_five,
        }
        return jsonable_encoder(result)
    except PyMongoError as exc:
        raise HTTPException(503, "MongoDB unavailable") from exc
