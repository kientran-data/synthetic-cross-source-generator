"""Camera AI webhook receiver backed by MongoDB.

Compatible with Camera Publisher:
  - POST /api/camera/events: one 21-field event, or {"events": [..]}.
  - Idempotency-Key: observation_id for single; batch-<sha256(join(ids, '\\x1f'))> for batch.
  - Optional Bearer auth configured with CAMERA_WEBHOOK_BEARER_TOKEN.
  - POST response still exposes accepted_count and duplicates.
  - GET /received statistics are persisted in MongoDB (not RAM).

MongoDB uses observation_id as _id for durable event-level deduplication.
"""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import os
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.encoders import jsonable_encoder
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import BulkWriteError, PyMongoError

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")

SOURCE_FIELDS = {
    "observation_id", "camera_id", "location_code", "camera_name", "road_name",
    "province_name", "latitude", "longitude", "observed_at", "detected_plate_number",
    "detected_plate_color", "detected_vehicle_type", "confidence_score", "speed_kph",
    "lane_number", "image_snapshot_path", "observation_direction",
    "camera_location_address", "camera_managing_agency", "source_updated_at",
    "plate_crop_image_path",
}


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


def validate_and_normalize(payload: dict, idempotency_key: str):
    batch = "events" in payload
    if batch:
        if set(payload) != {"events"} or not isinstance(payload["events"], list):
            raise HTTPException(422, "Batch body must contain only an events list")
        rows = payload["events"]
    else:
        rows = [payload]

    if not rows:
        raise HTTPException(422, "Empty batch is not allowed")
    if len(rows) > 1000:
        raise HTTPException(422, "Maximum 1000 events per request")

    ids = []
    normalized = []
    now = datetime.now(timezone.utc)
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise HTTPException(422, f"Event {index}: expected a JSON object")
        if set(row) != SOURCE_FIELDS:
            missing = sorted(SOURCE_FIELDS - set(row))
            extra = sorted(set(row) - SOURCE_FIELDS)
            raise HTTPException(422, {"event_index": index, "missing": missing, "extra": extra})

        oid = row.get("observation_id")
        if not isinstance(oid, str) or not oid.strip():
            raise HTTPException(422, f"Event {index}: observation_id is required")
        if not isinstance(row.get("camera_id"), str) or not row["camera_id"].strip():
            raise HTTPException(422, f"Event {index}: camera_id is required")

        ids.append(oid)
        record = dict(row)
        record["observed_at"] = parse_timestamp(row["observed_at"], "observed_at")
        record["source_updated_at"] = parse_timestamp(row["source_updated_at"], "source_updated_at")
        record["_id"] = oid  # Mongo's built-in unique key, durable across restarts.
        record["received_at"] = now
        normalized.append(record)

    if batch:
        digest = hashlib.sha256("\x1f".join(ids).encode("utf-8")).hexdigest()
        expected_key = "batch-" + digest
    else:
        expected_key = ids[0]
    if not hmac.compare_digest(idempotency_key, expected_key):
        raise HTTPException(422, "Incorrect Idempotency-Key")
    return normalized


@asynccontextmanager
async def lifespan(app: FastAPI):
    uri = build_mongo_uri()
    client = MongoClient(uri, tz_aware=True, serverSelectionTimeoutMS=5000)
    try:
        client.admin.command("ping")
        database = client[os.getenv("MONGO_DB", "synthetic_camera")]
        app.state.events = database[os.getenv("MONGO_COLLECTION", "camera_events")]
        app.state.stats = database["webhook_stats"]
        app.state.events.create_index(
            [("camera_id", ASCENDING), ("observed_at", DESCENDING)],
            name="idx_camera_observed_at",
        )
        yield
    finally:
        client.close()


app = FastAPI(title="Camera AI Webhook API (MongoDB)", lifespan=lifespan)


def check_auth(authorization: str) -> None:
    token = os.getenv("CAMERA_WEBHOOK_BEARER_TOKEN", "")
    if token:
        expected = "Bearer " + token
        if not hmac.compare_digest(authorization, expected):
            raise HTTPException(401, "Missing or invalid Bearer token")


@app.get("/health")
def health():
    try:
        app.state.events.database.client.admin.command("ping")
    except PyMongoError:
        raise HTTPException(503, "MongoDB unavailable")
    return {"status": "ok", "storage": "mongodb"}


@app.post("/api/camera/events")
def receive(
    payload: dict = Body(...),
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    authorization: str = Header(default="", alias="Authorization"),
):
    check_auth(authorization)
    docs = validate_and_normalize(payload, idempotency_key)

    try:
        try:
            result = app.state.events.insert_many(docs, ordered=False)
            inserted_count = len(result.inserted_ids)
        except BulkWriteError as exc:
            details = exc.details or {}
            errors = details.get("writeErrors", [])
            # Duplicate _id is expected when Publisher retries a batch.
            # Any other error (including write concern errors) must be retried.
            if (not errors or any(err.get("code") != 11000 for err in errors)
                    or details.get("writeConcernErrors")):
                raise HTTPException(503, "MongoDB write not confirmed; retry") from exc
            inserted_count = int(details.get("nInserted", 0))

        duplicates = len(docs) - inserted_count
        # Statistics are separate, best-effort operational counters; event
        # uniqueness is enforced by Mongo _id, not by these counters.
        app.state.stats.update_one(
            {"_id": "global"},
            {"$inc": {"total_requests": 1, "duplicates": duplicates}},
            upsert=True,
        )
    except HTTPException:
        raise
    except PyMongoError as exc:
        raise HTTPException(503, "MongoDB unavailable or write not confirmed; retry") from exc

    return {
        "ok": True,
        "accepted_count": len(docs),
        "inserted_count": inserted_count,
        "duplicates": duplicates,
    }


@app.get("/received")
def received():
    """Backward-compatible inspection endpoint, now backed by MongoDB."""
    try:
        counts = app.state.stats.find_one({"_id": "global"}) or {}
        last_five = list(
            app.state.events.find({}, {"_id": 0})
            .sort([("received_at", DESCENDING), ("observation_id", ASCENDING)])
            .limit(5)
        )
        result = {
            "total_requests": counts.get("total_requests", 0),
            "unique_events": app.state.events.count_documents({}),
            "duplicates": counts.get("duplicates", 0),
            "last_5_events": last_five,
        }
        return jsonable_encoder(result)
    except PyMongoError as exc:
        raise HTTPException(503, "MongoDB unavailable") from exc
