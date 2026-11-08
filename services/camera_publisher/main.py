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
        cur.execute("""
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'camera_observations'
              AND column_name = 'source_updated_at'
        """)
        if not cur.fetchone():
            raise RuntimeError("camera_observations.source_updated_at not found")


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


async def post_batch(client, semaphore, target, batch, delay, batch_mode):
    await asyncio.sleep(delay)
    payload, key = build_payload(batch, batch_mode=batch_mode)
    headers = {"Idempotency-Key": key}
    if TARGET_BEARER_TOKEN:
        headers["Authorization"] = "Bearer " + TARGET_BEARER_TOKEN

    async with semaphore:
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = await client.post(target, json=payload, headers=headers)
                if 200 <= response.status_code < 300 and response.status_code != 207:
                    # If the receiver reports an accepted count, don't silently
                    # acknowledge a partially accepted batch.
                    if batch_mode:
                        try:
                            receipt = response.json()
                        except ValueError:
                            receipt = None
                        if (isinstance(receipt, dict)
                                and "accepted_count" in receipt
                                and receipt["accepted_count"] != len(batch)):
                            return f"Partial batch acknowledgement: {receipt['accepted_count']}/{len(batch)}"
                    return None

                error = f"HTTP {response.status_code} for batch starting {batch[0]['observation_id']}"
                retryable = response.status_code == 429 or response.status_code >= 500
            except httpx.RequestError as exc:
                error = f"{type(exc).__name__} for batch starting {batch[0]['observation_id']}"
                retryable = True

            if not retryable or attempt == MAX_RETRIES:
                return error
            await asyncio.sleep(min(2 ** (attempt - 1), 4))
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
            SELECT EXISTS (
                SELECT 1 FROM public.camera_observations
                WHERE source_updated_at IS NULL
                LIMIT 1
            ) AS has_null
        """)
        if cur.fetchone()["has_null"]:
            raise HTTPException(422, "Camera source contains NULL source_updated_at")
        cur.execute("""
            UPDATE public.camera_publisher_state
            SET status='running', last_error=NULL, epoch=epoch+1, modified_at=NOW()
            WHERE id=1
        """)
    return {"status": "running"}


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
