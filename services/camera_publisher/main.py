import asyncio
import hashlib
import hmac
import logging
import os
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx
import re
import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.encoders import jsonable_encoder
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

LOG = logging.getLogger("camera_publisher")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

ADMIN_KEY = os.getenv("PUBLISHER_ADMIN_KEY", "")
ALLOWED_HOSTS = {h.strip().lower() for h in os.getenv("PUBLISHER_ALLOWED_HOSTS", "").split(",") if h.strip()}
ALLOW_HTTP = os.getenv("PUBLISHER_ALLOW_HTTP", "false").lower() in {"true", "1", "yes"}
TARGET_BEARER_TOKEN = os.getenv("PUBLISHER_TARGET_BEARER_TOKEN", "")
MAX_REQUESTS_PER_SECOND = 500
MAX_RECORDS_PER_REQUEST = 100
MAX_IN_FLIGHT = 25
MAX_RETRIES = 3

# Explicit Source contract: never forward GT columns or future DB metadata columns.
SOURCE_COLS = """
    observation_id, camera_id, location_code, camera_name, road_name,
    province_name, latitude, longitude, observed_at, detected_plate_number,
    detected_plate_color, detected_vehicle_type, confidence_score, speed_kph,
    lane_number, image_snapshot_path, observation_direction,
    camera_location_address, camera_managing_agency, source_updated_at,
    plate_crop_image_path
"""
REQUIRED_COLUMNS = {c.strip() for c in SOURCE_COLS.split(",") if c.strip()}


def normalize_plate(plate: str | None) -> str:
    """Normalize vehicle license plate to uppercase alphanumeric characters only."""
    if not plate or not isinstance(plate, str):
        return ""
    return re.sub(r"[^A-Z0-9]", "", str(plate).upper())


def db():
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "postgres"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "synthetic_db"),
        user=os.getenv("POSTGRES_USER", "synthetic_user"),
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=5,
        row_factory=dict_row,
    )


def check_data_source_readiness() -> dict:
    """Check if public.camera_observations exists and has the required schema.

    Returns a status dict:
      - ready (bool): whether the table is fully ready for querying/publishing
      - table_exists (bool)
      - columns_valid (bool)
      - total_rows (int)
      - missing_columns (list[str])
      - message (str)
    """
    try:
        with db() as conn, conn.cursor() as cur:
            # 1. Check table existence
            cur.execute("""
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.tables
                    WHERE table_schema = 'public'
                      AND table_name = 'camera_observations'
                ) AS table_exists
            """)
            row = cur.fetchone()
            if not row or not row["table_exists"]:
                return {
                    "ready": False,
                    "table_exists": False,
                    "columns_valid": False,
                    "total_rows": 0,
                    "missing_columns": [],
                    "message": "Table 'public.camera_observations' does not exist. Run database/loaders/load_camera_observation.ipynb first.",
                }

            # 2. Check required columns
            cur.execute("""
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'camera_observations'
            """)
            existing_cols = {r["column_name"] for r in cur.fetchall()}
            missing = sorted(REQUIRED_COLUMNS - existing_cols)
            if missing:
                return {
                    "ready": False,
                    "table_exists": True,
                    "columns_valid": False,
                    "total_rows": 0,
                    "missing_columns": missing,
                    "message": f"Table 'public.camera_observations' is missing required columns: {missing}",
                }

            # 3. Check null source_updated_at and count rows safely
            cur.execute("""
                SELECT COUNT(*) AS total_count,
                       COUNT(*) FILTER (WHERE source_updated_at IS NULL) AS null_count
                FROM public.camera_observations
            """)
            stats = cur.fetchone()
            total_count = stats["total_count"]
            null_count = stats["null_count"]

            if null_count > 0:
                return {
                    "ready": False,
                    "table_exists": True,
                    "columns_valid": True,
                    "total_rows": total_count,
                    "missing_columns": [],
                    "message": f"Camera source contains {null_count} rows with NULL source_updated_at",
                }

            return {
                "ready": True,
                "table_exists": True,
                "columns_valid": True,
                "total_rows": total_count,
                "missing_columns": [],
                "message": f"Data source is ready with {total_count:,} records",
            }
    except Exception as exc:
        return {
            "ready": False,
            "table_exists": False,
            "columns_valid": False,
            "total_rows": 0,
            "missing_columns": [],
            "message": f"Failed to check data source readiness: {type(exc).__name__}: {exc}",
        }


def initialize():
    if len(ADMIN_KEY) < 16:
        raise RuntimeError("Set PUBLISHER_ADMIN_KEY (at least 16 characters)")
    if not ALLOWED_HOSTS:
        raise RuntimeError("PUBLISHER_ALLOWED_HOSTS must explicitly allow recipient hostnames")

    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS public.camera_publisher_state (
                id SMALLINT PRIMARY KEY CHECK (id = 1),
                target_url TEXT,
                requests_per_second INTEGER NOT NULL DEFAULT 1
                    CHECK (requests_per_second BETWEEN 1 AND 500),
                records_per_request INTEGER NOT NULL DEFAULT 1
                    CHECK (records_per_request BETWEEN 1 AND 100),
                status TEXT NOT NULL DEFAULT 'idle'
                    CHECK (status IN ('idle','running','paused','error','completed')),
                cursor_updated_at TIMESTAMPTZ,
                cursor_observation_id TEXT,
                sent_count BIGINT NOT NULL DEFAULT 0,
                failure_count BIGINT NOT NULL DEFAULT 0,
                last_error TEXT,
                epoch BIGINT NOT NULL DEFAULT 0,
                modified_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)

        # Migrate the OLD state table without deleting the checkpoint/counters.
        cur.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'camera_publisher_state'
        """)
        existing_columns = {r["column_name"] for r in cur.fetchall()}
        if "requests_per_second" not in existing_columns:
            cur.execute("""
                ALTER TABLE public.camera_publisher_state
                ADD COLUMN requests_per_second INTEGER NOT NULL DEFAULT 1
                    CHECK (requests_per_second BETWEEN 1 AND 500)
            """)
            if "records_per_second" in existing_columns:
                # Legacy mode: one HTTP request per record.
                cur.execute("""
                    UPDATE public.camera_publisher_state
                    SET requests_per_second = records_per_second
                """)
        if "records_per_request" not in existing_columns:
            cur.execute("""
                ALTER TABLE public.camera_publisher_state
                ADD COLUMN records_per_request INTEGER NOT NULL DEFAULT 1
                    CHECK (records_per_request BETWEEN 1 AND 100)
            """)
        if "records_per_second" in existing_columns:
            cur.execute("""
                ALTER TABLE public.camera_publisher_state
                DROP COLUMN records_per_second
            """)

        cur.execute("""
            INSERT INTO public.camera_publisher_state (id) VALUES (1)
            ON CONFLICT (id) DO NOTHING
        """)

    # Check data source readiness and log status, but DO NOT crash on startup if missing.
    ds_status = check_data_source_readiness()
    if ds_status["ready"]:
        LOG.info("Camera observations data source is ready (%d rows)", ds_status["total_rows"])
    else:
        LOG.warning("Camera observations data source not ready yet: %s", ds_status["message"])


def get_state():
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM public.camera_publisher_state WHERE id = 1")
        return cur.fetchone()


def get_rows(state):
    # Small, bounded reads: at most 25 batches in one cycle, never all 1M events.
    batch_count = min(state["requests_per_second"], MAX_IN_FLIGHT)
    row_limit = batch_count * state["records_per_request"]
    with db() as conn, conn.cursor() as cur:
        if state["cursor_updated_at"] is None:
            cur.execute(f"""
                SELECT {SOURCE_COLS} FROM public.camera_observations
                WHERE source_updated_at IS NOT NULL
                ORDER BY source_updated_at, observation_id
                LIMIT %s
            """, (row_limit,))
        else:
            cur.execute(f"""
                SELECT {SOURCE_COLS} FROM public.camera_observations
                WHERE (source_updated_at, observation_id) > (%s, %s)
                ORDER BY source_updated_at, observation_id
                LIMIT %s
            """, (
                state["cursor_updated_at"],
                state["cursor_observation_id"],
                row_limit,
            ))
        return cur.fetchall()


def make_batches(rows, records_per_request):
    return [rows[i:i + records_per_request]
            for i in range(0, len(rows), records_per_request)]


def build_payload(batch, batch_mode=False):
    """Keep single-record compatibility. Batch requests use {'events': [...]}.

    Idempotency-Key identifies the HTTP request. Receivers must additionally
    deduplicate *each* observation_id for at-least-once delivery semantics.
    """
    if not batch:
        raise ValueError("Cannot send an empty batch")
    encoded = []
    ids = []
    for row in batch:
        item = dict(row)
        ids.append(str(item["observation_id"]))
        if item.get("detected_plate_number"):
            item["detected_plate_number"] = normalize_plate(item["detected_plate_number"])
        encoded.append(jsonable_encoder(item))

    if not batch_mode:
        if len(encoded) != 1:
            raise ValueError("Single-event mode requires exactly one observation")
        return encoded[0], ids[0]
    digest = hashlib.sha256("\x1f".join(ids).encode("utf-8")).hexdigest()
    return {"events": encoded}, f"batch-{digest}"


def update_progress(state, last_row, advanced):
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            UPDATE public.camera_publisher_state
            SET cursor_updated_at = %s,
                cursor_observation_id = %s,
                sent_count = sent_count + %s,
                modified_at = NOW()
            WHERE id = 1 AND epoch = %s AND status = 'running'
        """, (
            last_row["source_updated_at"],
            last_row["observation_id"], advanced, state["epoch"],
        ))


def set_error(state, message):
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            UPDATE public.camera_publisher_state
            SET status = 'error', failure_count = failure_count + 1,
                last_error = %s, modified_at = NOW()
            WHERE id = 1 AND epoch = %s AND status = 'running'
        """, (message[:1000], state["epoch"]))


def set_completed(state):
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            UPDATE public.camera_publisher_state
            SET status = 'completed', modified_at = NOW()
            WHERE id = 1 AND epoch = %s AND status = 'running'
        """, (state["epoch"],))


def verify_target(url: str):
    if not url or len(url) > 2048:
        raise HTTPException(422, "Invalid target URL length")
    try:
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        raise HTTPException(422, "Invalid target URL") from None
    if (parsed.scheme not in {"http", "https"} or not hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.fragment or parsed.query):
        raise HTTPException(422, "URL must be http(s) without credentials, query or fragment")
    if hostname not in ALLOWED_HOSTS:
        raise HTTPException(422, f"Target host '{hostname}' not in PUBLISHER_ALLOWED_HOSTS")
    if parsed.scheme == "http" and not ALLOW_HTTP:
        raise HTTPException(422, "HTTP disabled; use HTTPS or enable dev HTTP explicitly")
    if port is not None and not 1 <= port <= 65535:
        raise HTTPException(422, "Invalid target port")
    return url


def authenticate(x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")):
    if not x_admin_key or not hmac.compare_digest(x_admin_key, ADMIN_KEY):
        raise HTTPException(401, "Invalid admin key")


class PublisherConfig(BaseModel):
    target_url: str
    requests_per_second: int = Field(ge=1, le=MAX_REQUESTS_PER_SECOND)
    records_per_request: int = Field(ge=1, le=MAX_RECORDS_PER_REQUEST)
    reset_checkpoint: bool = False


class ReplayConfig(BaseModel):
    confirm: bool = Field(..., description="Must be true to confirm replaying all events from the beginning")
    target_url: str | None = None
    requests_per_second: int | None = Field(default=None, ge=1, le=MAX_REQUESTS_PER_SECOND)
    records_per_request: int | None = Field(default=None, ge=1, le=MAX_RECORDS_PER_REQUEST)


async def post_batch(
    client, semaphore, target, batch, delay, batch_mode
):
    await asyncio.sleep(delay)

    payload, key = build_payload(
        batch, batch_mode=batch_mode
    )

    headers = {"Idempotency-Key": key}

    if TARGET_BEARER_TOKEN:
        headers["Authorization"] = (
            "Bearer " + TARGET_BEARER_TOKEN
        )

    async with semaphore:
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = await client.post(
                    target,
                    json=payload,
                    headers=headers,
                )

                # Only accept a confirmed success response.
                if response.status_code == 200:
                    try:
                        receipt = response.json()
                    except ValueError:
                        return "Invalid ACK: response is not JSON"

                    # ACK must explicitly confirm success.
                    if (
                        not isinstance(receipt, dict)
                        or receipt.get("ok") is not True
                    ):
                        return "Invalid ACK: ok must be true"

                    # All counters are mandatory.
                    counts = [
                        receipt.get(k)
                        for k in (
                            "accepted_count",
                            "inserted_count",
                            "duplicates",
                        )
                    ]

                    # Reject missing, negative, boolean,
                    # string and floating-point counters.
                    if any(
                        type(n) is not int or n < 0
                        for n in counts
                    ):
                        return (
                            "Invalid ACK: counts must be "
                            "non-negative integers"
                        )

                    accepted, inserted, duplicates = counts

                    # Ensure all sent events are acknowledged.
                    if (
                        accepted != len(batch)
                        or inserted + duplicates != accepted
                    ):
                        return (
                            "Invalid ACK: "
                            "inconsistent event counts"
                        )

                    return None

                error = (
                    f"HTTP {response.status_code} "
                    f"for batch starting "
                    f"{batch[0]['observation_id']}"
                )

                retryable = (
                    response.status_code == 429
                    or response.status_code >= 500
                )

            except httpx.RequestError as exc:
                error = (
                    f"{type(exc).__name__} "
                    f"for batch starting "
                    f"{batch[0]['observation_id']}"
                )

                retryable = True

            if not retryable or attempt == MAX_RETRIES:
                return error

            await asyncio.sleep(
                min(2 ** (attempt - 1), 4)
            )

    return "Unexpected send failure"


async def worker_loop():
    limits = httpx.Limits(max_connections=MAX_IN_FLIGHT, max_keepalive_connections=MAX_IN_FLIGHT)
    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0), limits=limits, follow_redirects=False) as client:
        while True:
            state = None
            try:
                state = await asyncio.to_thread(get_state)

                if state["status"] != "running":
                    await asyncio.sleep(0.5)
                    continue

                # Validate persisted target before sending data.
                verify_target(state["target_url"])

                rows = await asyncio.to_thread(get_rows, state)
                if not rows:
                    await asyncio.to_thread(set_completed, state)
                    LOG.info("Publisher completed: %s events", state["sent_count"])
                    continue

                batches = make_batches(rows, state["records_per_request"])
                t0 = time.monotonic()
                semaphore = asyncio.Semaphore(MAX_IN_FLIGHT)

                # Schedule HTTP requests, not individual records.
                errors = await asyncio.gather(*[
                    post_batch(client, semaphore, state["target_url"], batch,
                               i / state["requests_per_second"],
                               state["records_per_request"] > 1)
                    for i, batch in enumerate(batches)
                ])

                # Checkpoint advances through the contiguous fully-accepted
                # batches only; later successful batches might be sent again.
                prefix = next((i for i, err in enumerate(errors) if err is not None), len(batches))
                if prefix:
                    successful = batches[:prefix]
                    successful_records = sum(len(b) for b in successful)
                    await asyncio.to_thread(
                        update_progress, state, successful[-1][-1], successful_records
                    )
                if prefix != len(batches):
                    message = errors[prefix]
                    LOG.error("Publisher stopped after batch delivery failure: %s", message)
                    await asyncio.to_thread(set_error, state, message)

                # Keep mean request initiation rate <= requests_per_second.
                remaining = len(batches) / state["requests_per_second"] - (time.monotonic() - t0)
                if remaining > 0:
                    await asyncio.sleep(remaining)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                LOG.exception("Publisher worker error")
                if state is not None and state["status"] == "running":
                    try:
                        await asyncio.to_thread(set_error, state, type(exc).__name__ + ": " + str(exc))
                    except Exception:
                        LOG.exception("Could not persist worker error")
                await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(initialize)
    task = asyncio.create_task(worker_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="Camera Publisher", version="1.0.0", lifespan=lifespan)


@app.get("/health")
def health():
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1")
        return {"status": "ok", "postgres": "connected"}


@app.get("/publisher/status", dependencies=[Depends(authenticate)])
def status():
    state = get_state()
    state["target_records_per_second"] = (
        state["requests_per_second"] * state["records_per_request"]
    )
    state["data_source"] = check_data_source_readiness()
    return state


@app.post("/publisher/config", dependencies=[Depends(authenticate)])
def config(body: PublisherConfig):
    url = verify_target(body.target_url)
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM public.camera_publisher_state WHERE id = 1 FOR UPDATE")
        old = cur.fetchone()
        if old["status"] == "running":
            raise HTTPException(409, "Stop publisher before changing config")
        target_changed = old["target_url"] is not None and old["target_url"] != url
        if target_changed and old["sent_count"] > 0 and not body.reset_checkpoint:
            raise HTTPException(409, "Changing target requires reset_checkpoint=true")
        reset = body.reset_checkpoint
        cur.execute("""
            UPDATE public.camera_publisher_state
            SET target_url=%s, requests_per_second=%s, records_per_request=%s, status='idle',
                cursor_updated_at=CASE WHEN %s THEN NULL ELSE cursor_updated_at END,
                cursor_observation_id=CASE WHEN %s THEN NULL ELSE cursor_observation_id END,
                sent_count=CASE WHEN %s THEN 0 ELSE sent_count END,
                failure_count=CASE WHEN %s THEN 0 ELSE failure_count END,
                last_error=NULL, epoch=epoch+1, modified_at=NOW()
            WHERE id=1
        """, (url, body.requests_per_second, body.records_per_request, reset, reset, reset, reset))
    return {
        "status": "configured",
        "target_url": url,
        "requests_per_second": body.requests_per_second,
        "records_per_request": body.records_per_request,
        "target_records_per_second": body.requests_per_second * body.records_per_request,
    }


@app.post("/publisher/start", dependencies=[Depends(authenticate)])
def start():
    # 1. Validate data source readiness before starting
    ds = check_data_source_readiness()
    if not ds["ready"]:
        raise HTTPException(
            status_code=503,
            detail=f"Cannot start publisher: {ds['message']}"
        )

    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM public.camera_publisher_state WHERE id=1 FOR UPDATE")
        state = cur.fetchone()
        if not state["target_url"]:
            raise HTTPException(400, "Configure target URL first")
        if state["status"] == "running":
            return {"status": "running"}
        if state["status"] == "completed":
            raise HTTPException(409, "Completed. Reset checkpoint to replay from start")

        cur.execute("""
            UPDATE public.camera_publisher_state
            SET status='running', last_error=NULL, epoch=epoch+1, modified_at=NOW()
            WHERE id=1
        """)
    return {"status": "running"}


@app.post("/publisher/replay", dependencies=[Depends(authenticate)])
async def replay(body: ReplayConfig):
    if not body.confirm:
        raise HTTPException(
            400,
            "Replaying will reset the publisher checkpoint and re-send all camera events from PostgreSQL. "
            "Pass confirm=true in the request body to confirm."
        )

    # 1. Validate data source readiness
    ds = check_data_source_readiness()
    if not ds["ready"]:
        raise HTTPException(503, f"Cannot replay: {ds['message']}")

    # 2. Check current publisher state
    state = get_state()
    if state["status"] == "running":
        raise HTTPException(409, "Publisher is currently running. Stop publisher before starting replay.")

    target = body.target_url or state["target_url"]
    if not target:
        raise HTTPException(400, "Configure target URL first")
    url = verify_target(target)

    rps = body.requests_per_second or state["requests_per_second"]
    rpr = body.records_per_request or state["records_per_request"]

    # 3. Verify target webhook is running and storage mode is MongoDB
    parsed = urlsplit(url)
    health_url = f"{parsed.scheme}://{parsed.netloc}/health"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0)) as client:
            resp = await client.get(health_url)
            if resp.status_code != 200:
                raise HTTPException(
                    503,
                    f"Target webhook health check failed (HTTP {resp.status_code} at {health_url}). "
                    "Ensure webhook service is running."
                )
            data = resp.json()
            storage_mode = data.get("storage")
            if storage_mode != "mongodb":
                raise HTTPException(
                    409,
                    f"Target webhook storage mode is '{storage_mode}', not 'mongodb'. "
                    "Replaying data to MongoDB requires the webhook to be running in 'mongo' mode. "
                    "Please switch the webhook to Mongo mode before replaying."
                )
    except httpx.RequestError as exc:
        raise HTTPException(
            503,
            f"Could not reach target webhook at {health_url}: {type(exc).__name__}. "
            "Ensure webhook service is running."
        )

    # 4. Reset checkpoint and start replay
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            UPDATE public.camera_publisher_state
            SET target_url=%s, requests_per_second=%s, records_per_request=%s,
                status='running', cursor_updated_at=NULL, cursor_observation_id=NULL,
                sent_count=0, failure_count=0, last_error=NULL,
                epoch=epoch+1, modified_at=NOW()
            WHERE id=1
        """, (url, rps, rpr))

    return {
        "status": "running",
        "mode": "replay",
        "message": "Replay confirmed. Checkpoint reset to beginning and publisher started in Mongo mode.",
        "target_url": url,
        "target_storage": "mongodb",
        "requests_per_second": rps,
        "records_per_request": rpr,
        "total_source_rows": ds.get("total_rows", 0),
    }


@app.post("/publisher/stop", dependencies=[Depends(authenticate)])
def stop():
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            UPDATE public.camera_publisher_state
            SET status='paused', epoch=epoch+1, modified_at=NOW()
            WHERE id=1 AND status='running'
        """)
    return {"status": "paused", "note": "In-flight requests may finish; they can be retried"}


@app.post("/publisher/reset", dependencies=[Depends(authenticate)])
def reset():
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT status FROM public.camera_publisher_state WHERE id=1 FOR UPDATE")
        if cur.fetchone()["status"] == "running":
            raise HTTPException(409, "Stop publisher first")
        cur.execute("""
            UPDATE public.camera_publisher_state
            SET status='idle', cursor_updated_at=NULL, cursor_observation_id=NULL,
                sent_count=0, failure_count=0, last_error=NULL,
                epoch=epoch+1, modified_at=NOW()
            WHERE id=1
        """)
    return {"status": "idle", "checkpoint": "reset"}
