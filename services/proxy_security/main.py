import asyncio
import hmac
import json
import logging
import time

from contextlib import asynccontextmanager

import httpx

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response, JSONResponse

from config import Settings
from schemas import validate_payload, valid_ack


LOG = logging.getLogger("uvicorn.error")


def reject_constant(value):
    raise ValueError("Non-finite JSON constant")


def unique_object(pairs):
    result = {}

    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON property")

        result[key] = value

    return result


def create_app(settings=None, transport=None):

    # ==========================================
    # APPLICATION LIFECYCLE
    # ==========================================

    @asynccontextmanager
    async def lifespan(app):

        app.state.settings = (
            settings or Settings.from_env()
        )

        async with httpx.AsyncClient(
            timeout=app.state.settings.timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            limits=httpx.Limits(
                max_connections=50,
                max_keepalive_connections=25,
            ),
        ) as client:

            app.state.client = client

            yield

    app = FastAPI(
        title="Proxy Security Service",
        version="1.0.0",
        lifespan=lifespan,
    )

    # ==========================================
    # HEALTH CHECK
    # ==========================================

    @app.get("/live")
    async def live():
        return {
            "status": "ok",
            "service": "proxy-security",
        }

    @app.get("/health")
    async def health(request: Request):

        cfg = request.app.state.settings

        url = cfg.downstream_url.rsplit(
            "/api/camera/events", 1
        )[0] + "/health"

        try:
            async with asyncio.timeout(3):
                result = await request.app.state.client.get(
                    url
                )
                data = result.json()

        except (
            TimeoutError,
            httpx.RequestError,
            ValueError,
        ):
            raise HTTPException(
                503, "Receiver health unavailable"
            ) from None

        if (
            result.status_code != 200
            or not isinstance(data, dict)
            or data.get("status") != "ok"
            or data.get("storage") not in ("memory", "mongodb")
        ):
            raise HTTPException(
                503, "Receiver not ready"
            )

        return {
            "status": "ok",
            "service": "proxy-security",
            "storage": data["storage"],
        }

    # ==========================================
    # CAMERA EVENTS ENDPOINT
    # ==========================================

    @app.post("/api/camera/events")
    async def receive(request: Request):

        cfg = request.app.state.settings

        started = time.monotonic()
        status = 500
        count = 0
        outcome = "internal_error"

        try:

            # ==================================
            # 1. AUTHENTICATION
            # ==================================

            auth = request.headers.getlist(
                "authorization"
            )

            expected = "Bearer " + cfg.inbound_token

            if (
                len(auth) != 1
                or not hmac.compare_digest(
                    auth[0].encode(),
                    expected.encode()
                )
            ):
                raise HTTPException(
                    401,
                    "Missing or invalid Bearer token",
                    headers={
                        "WWW-Authenticate": "Bearer"
                    },
                )

            # ==================================
            # 2. HEADER VALIDATION
            # ==================================

            keys = request.headers.getlist(
                "idempotency-key"
            )

            if len(keys) != 1 or not keys[0]:
                raise HTTPException(
                    422,
                    "Exactly one Idempotency-Key is required"
                )

            content_type = request.headers.get(
                "content-type", ""
            ).split(";", 1)[0].strip().lower()

            if content_type != "application/json":
                raise HTTPException(
                    415,
                    "Content-Type must be application/json"
                )

            if request.headers.get(
                "content-encoding", "identity"
            ).lower() != "identity":
                raise HTTPException(
                    415,
                    "Compressed request bodies are not supported"
                )

            # ==================================
            # 3. READ AND VALIDATE PAYLOAD
            # ==================================

            raw = bytearray()

            async for chunk in request.stream():

                if (
                    len(raw) + len(chunk)
                    > cfg.max_body_bytes
                ):
                    raise HTTPException(
                        413, "Request body too large"
                    )

                raw.extend(chunk)

            try:
                payload = json.loads(
                    raw,
                    parse_constant=reject_constant,
                    object_pairs_hook=unique_object,
                )

            except (
                ValueError,
                UnicodeError,
                RecursionError,
            ):
                raise HTTPException(
                    422, "Invalid JSON payload"
                ) from None

            count = validate_payload(
                payload, keys[0]
            )

            # ==================================
            # FUTURE: SECURITY POLICY ENGINE
            # ==================================

            # HMAC
            # AES-256-GCM
            # Data Masking
            # Policy configuration

            # ==================================
            # 4. REQUEST FORWARDING
            # ==================================

            try:
                async with asyncio.timeout(
                    cfg.timeout_seconds
                ):
                    downstream = await (
                        request.app.state.client.post(
                            cfg.downstream_url,
                            content=bytes(raw),
                            headers={
                                "Content-Type":
                                    "application/json",

                                "Authorization":
                                    "Bearer " + cfg.outbound_token,

                                "Idempotency-Key":
                                    keys[0],
                            },
                        )
                    )

            except (
                TimeoutError,
                httpx.TimeoutException,
            ):
                raise HTTPException(
                    504,
                    "Downstream timeout; retry with the same key"
                ) from None

            except httpx.RequestError:
                raise HTTPException(
                    502,
                    "Downstream unavailable; retry with the same key"
                ) from None

            # ==================================
            # 5. ACK PROCESSING
            # ==================================

            code = downstream.status_code

            if code == 200:

                try:
                    ack = json.loads(
                        downstream.content,
                        parse_constant=reject_constant,
                        object_pairs_hook=unique_object,
                    )
                except (ValueError, RecursionError):
                    ack = None

                if not valid_ack(ack, count):
                    raise HTTPException(
                        502,
                        "Invalid downstream ACK; retry with the same key"
                    )

                status = 200
                outcome = "acknowledged"

                return Response(
                    content=downstream.content,
                    status_code=200,
                    media_type="application/json",
                )

            # ==================================
            # 6. DOWNSTREAM ERROR HANDLING
            # ==================================

            if code in (409, 422):

                try:
                    body = downstream.json()
                except ValueError:
                    body = None

                status = code
                outcome = "downstream_rejected"

                return JSONResponse(
                    body
                    if isinstance(body, dict) and "detail" in body
                    else {
                        "detail": "Downstream rejected event"
                    },
                    status_code=code,
                )

            if code == 429 or 500 <= code <= 599:

                status = code
                outcome = "downstream_retryable"

                return JSONResponse(
                    {
                        "detail":
                            "Downstream could not confirm delivery"
                    },
                    status_code=code,
                )

            if code in (401, 403) or 200 <= code < 400:
                raise HTTPException(
                    502, "Unexpected downstream response"
                )

            if 400 <= code <= 499:

                status = code
                outcome = "downstream_rejected"

                return JSONResponse(
                    {
                        "detail": "Downstream rejected request"
                    },
                    status_code=code,
                )

            raise HTTPException(
                502, "Unexpected downstream response"
            )

        except HTTPException as exc:

            status = exc.status_code

            outcome = (
                "rejected"
                if exc.status_code < 500
                else "delivery_unconfirmed"
            )

            raise

        # ======================================
        # 7. AUDIT LOGGING
        # ======================================

        finally:

            LOG.info(
                "camera_proxy status=%d events=%d "
                "outcome=%s elapsed_ms=%.1f",
                status,
                count,
                outcome,
                (time.monotonic() - started) * 1000,
            )

    return app


app = create_app()