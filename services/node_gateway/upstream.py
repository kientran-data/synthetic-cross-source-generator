"""Shared asynchronous HTTPX upstream clients for JSON queries and streaming batch downloads."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
import json
import logging
import time
from typing import Any

import httpx

from config import GatewaySettings
from schemas import (
    gateway_error_body,
    validate_backend_error_response,
    validate_batch_list_response,
    validate_batch_manifest_response,
    validate_download_headers,
    validate_paginated_response,
)

LOGGER = logging.getLogger("node_gateway.upstream")


@dataclass(frozen=True)
class UpstreamTarget:
    """Fixed operator-configured upstream service descriptor."""

    service_name: str
    base_url: str
    internal_path: str
    health_path: str
    bearer_token: str


@dataclass(frozen=True)
class ForwardResult:
    """Sanitized JSON upstream response ready to return to the client."""

    status_code: int
    payload: dict[str, Any]
    error_code: str | None = None


@dataclass(frozen=True)
class StreamDownloadOpenResult:
    """Either an open validated CSV stream or a pre-header sanitized error."""

    ok: bool
    status_code: int
    headers: dict[str, str] | None = None
    stream: AsyncIterator[bytes] | None = None
    error_payload: dict[str, Any] | None = None
    error_code: str | None = None


class UpstreamGatewayClient:
    """Manages isolated shared HTTPX clients for JSON APIs and streaming batch downloads."""

    def __init__(self, settings: GatewaySettings) -> None:
        self._settings = settings
        self._client: httpx.AsyncClient | None = None
        self._download_client: httpx.AsyncClient | None = None
        self._download_semaphore: asyncio.Semaphore | None = None
        self._targets: dict[str, UpstreamTarget] = {
            "bhxh": UpstreamTarget(
                service_name="bhxh",
                base_url=settings.bhxh_base_url,
                internal_path="/api/v1/bhxh",
                health_path="/health",
                bearer_token=settings.bhxh_bearer_token,
            ),
            "camera": UpstreamTarget(
                service_name="camera",
                base_url=settings.camera_base_url,
                internal_path="/api/v2/camera/observations",
                health_path="/api/v2/camera/health",
                bearer_token=settings.camera_bearer_token,
            ),
        }
        if settings.batch_enabled and settings.batch_bearer_token:
            self._targets["batch"] = UpstreamTarget(
                service_name="batch",
                base_url=settings.batch_base_url,
                internal_path="/api/v1/batches",
                health_path="/health",
                bearer_token=settings.batch_bearer_token,
            )

    async def start(self) -> None:
        """Initialize the shared JSON client and dedicated streaming download client."""
        if self._client is None:
            timeout = httpx.Timeout(
                connect=self._settings.connect_timeout,
                read=self._settings.read_timeout,
                write=self._settings.write_timeout,
                pool=self._settings.pool_timeout,
            )
            limits = httpx.Limits(
                max_connections=self._settings.max_connections,
                max_keepalive_connections=self._settings.max_keepalive_connections,
            )
            self._client = httpx.AsyncClient(
                timeout=timeout,
                limits=limits,
                follow_redirects=False,
                trust_env=False,
                verify=True,
            )

        if self._settings.batch_enabled and self._download_client is None:
            dl_timeout = httpx.Timeout(
                connect=self._settings.batch_connect_timeout,
                read=self._settings.batch_read_timeout,
                write=self._settings.write_timeout,
                pool=self._settings.pool_timeout,
            )
            dl_limits = httpx.Limits(
                max_connections=max(self._settings.batch_max_concurrent_downloads * 2, 10),
                max_keepalive_connections=min(self._settings.batch_max_concurrent_downloads, 20),
            )
            self._download_client = httpx.AsyncClient(
                timeout=dl_timeout,
                limits=dl_limits,
                follow_redirects=False,
                trust_env=False,
                verify=True,
            )
            self._download_semaphore = asyncio.Semaphore(self._settings.batch_max_concurrent_downloads)

    async def close(self) -> None:
        """Close all shared HTTPX clients and release pooled connections."""
        client = self._client
        self._client = None
        if client is not None:
            await client.aclose()

        dl_client = self._download_client
        self._download_client = None
        self._download_semaphore = None
        if dl_client is not None:
            await dl_client.aclose()

    def _require_client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("Upstream HTTP client is not initialized")
        return self._client

    def _require_download_client(self) -> tuple[httpx.AsyncClient, asyncio.Semaphore]:
        if self._download_client is None or self._download_semaphore is None:
            raise RuntimeError("Batch streaming HTTP client is not initialized")
        return self._download_client, self._download_semaphore

    async def _read_bounded_json(self, response: httpx.Response, *, max_bytes: int | None = None) -> tuple[Any | None, bool]:
        """Stream JSON body up to max_bytes and decode safely."""
        limit = self._settings.max_response_bytes if max_bytes is None else max_bytes
        content_type = response.headers.get("content-type", "").lower()
        if "application/json" not in content_type:
            return None, False

        content_length = response.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > limit:
                    return None, True
            except ValueError:
                return None, False

        chunks: list[bytes] = []
        total_bytes = 0
        async for chunk in response.aiter_bytes():
            total_bytes += len(chunk)
            if total_bytes > limit:
                return None, True
            chunks.append(chunk)

        try:
            return json.loads(b"".join(chunks).decode("utf-8")), False
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, False

    async def _forward_json_request(
        self,
        *,
        target: UpstreamTarget,
        url: str,
        params: list[tuple[str, str]],
        request_id: str,
        success_validator: Any,
    ) -> ForwardResult:
        client = self._require_client()
        upstream_headers = {
            "Authorization": f"Bearer {target.bearer_token}",
            "Accept": "application/json",
            "X-Request-ID": request_id,
        }
        try:
            async with asyncio.timeout(self._settings.total_deadline):
                async with client.stream(
                    "GET",
                    url,
                    params=params,
                    headers=upstream_headers,
                ) as response:
                    status = response.status_code

                    if status in (401, 403):
                        return ForwardResult(
                            status_code=502,
                            payload=gateway_error_body(
                                "UPSTREAM_AUTH_ERROR",
                                "Upstream service authentication failed",
                            ),
                            error_code="UPSTREAM_AUTH_ERROR",
                        )

                    data, oversized = await self._read_bounded_json(response)
                    if oversized or data is None:
                        return ForwardResult(
                            status_code=502,
                            payload=gateway_error_body(
                                "UPSTREAM_ERROR",
                                "Received an invalid response from upstream service",
                            ),
                            error_code="UPSTREAM_ERROR",
                        )

                    if status == 200:
                        validated = success_validator(data)
                        if validated is None:
                            return ForwardResult(
                                status_code=502,
                                payload=gateway_error_body(
                                    "UPSTREAM_ERROR",
                                    "Received an invalid response from upstream service",
                                ),
                                error_code="UPSTREAM_ERROR",
                            )
                        return ForwardResult(status_code=200, payload=validated)

                    backend_err = validate_backend_error_response(status, data)
                    if backend_err is not None:
                        err_code, err_msg = backend_err
                        return ForwardResult(
                            status_code=status,
                            payload=gateway_error_body(err_code, err_msg),
                            error_code=err_code,
                        )

                    return ForwardResult(
                        status_code=502,
                        payload=gateway_error_body(
                            "UPSTREAM_ERROR",
                            "Received an unexpected error from upstream service",
                        ),
                        error_code="UPSTREAM_ERROR",
                    )

        except (httpx.TimeoutException, asyncio.TimeoutError):
            return ForwardResult(
                status_code=504,
                payload=gateway_error_body("UPSTREAM_TIMEOUT", "Requested data service timed out"),
                error_code="UPSTREAM_TIMEOUT",
            )
        except (httpx.ConnectError, httpx.NetworkError, httpx.PoolTimeout, httpx.RemoteProtocolError):
            return ForwardResult(
                status_code=503,
                payload=gateway_error_body("UPSTREAM_UNAVAILABLE", "Requested data service is unavailable"),
                error_code="UPSTREAM_UNAVAILABLE",
            )
        except httpx.HTTPError:
            return ForwardResult(
                status_code=502,
                payload=gateway_error_body("UPSTREAM_ERROR", "Upstream communication error"),
                error_code="UPSTREAM_ERROR",
            )

    async def forward_query(
        self,
        service_name: str,
        *,
        params: list[tuple[str, str]],
        request_id: str,
    ) -> ForwardResult:
        """Forward a validated BHXH or Camera query request."""
        target = self._targets[service_name]
        url = f"{target.base_url}{target.internal_path}"
        return await self._forward_json_request(
            target=target,
            url=url,
            params=params,
            request_id=request_id,
            success_validator=validate_paginated_response,
        )

    async def forward_batch_list(
        self,
        dataset: str,
        *,
        params: list[tuple[str, str]],
        request_id: str,
    ) -> ForwardResult:
        """Forward a validated batch listing request to Batch API."""
        target = self._targets["batch"]
        url = f"{target.base_url}/api/v1/batches/{dataset}"
        return await self._forward_json_request(
            target=target,
            url=url,
            params=params,
            request_id=request_id,
            success_validator=lambda payload: validate_batch_list_response(payload, dataset),
        )

    async def forward_batch_metadata(
        self,
        dataset: str,
        batch_id: str,
        *,
        request_id: str,
    ) -> ForwardResult:
        """Forward a validated batch metadata lookup to Batch API."""
        target = self._targets["batch"]
        url = f"{target.base_url}/api/v1/batches/{dataset}/{batch_id}"
        return await self._forward_json_request(
            target=target,
            url=url,
            params=[],
            request_id=request_id,
            success_validator=lambda payload: validate_batch_manifest_response(payload, dataset, batch_id),
        )

    async def open_batch_download_stream(
        self,
        dataset: str,
        batch_id: str,
        *,
        request_id: str,
    ) -> StreamDownloadOpenResult:
        """Open a dedicated streaming CSV download from Batch API with bounded concurrency and overall deadline.

        Resolves GW-001 (no 10 MiB buffering cap) and GW-002 (dedicated batch total timeout enforced
        across the full streamed response lifetime).
        """
        target = self._targets["batch"]
        client, semaphore = self._require_download_client()

        try:
            await asyncio.wait_for(semaphore.acquire(), timeout=self._settings.pool_timeout)
        except asyncio.TimeoutError:
            return StreamDownloadOpenResult(
                ok=False,
                status_code=503,
                error_payload=gateway_error_body(
                    "UPSTREAM_UNAVAILABLE",
                    "Batch download concurrency limit reached; try again later",
                ),
                error_code="UPSTREAM_UNAVAILABLE",
            )

        url = f"{target.base_url}/api/v1/batches/{dataset}/{batch_id}/download"
        upstream_headers = {
            "Authorization": f"Bearer {target.bearer_token}",
            "Accept": "text/csv, application/json",
            "Accept-Encoding": "identity",
            "X-Request-ID": request_id,
        }

        deadline = time.monotonic() + self._settings.batch_total_timeout
        response: httpx.Response | None = None
        try:
            req = client.build_request("GET", url, headers=upstream_headers)
            async with asyncio.timeout(min(self._settings.batch_read_timeout + self._settings.batch_connect_timeout, self._settings.batch_total_timeout)):
                response = await client.send(req, stream=True)

            status = response.status_code
            if status in (401, 403):
                await response.aclose()
                semaphore.release()
                return StreamDownloadOpenResult(
                    ok=False,
                    status_code=502,
                    error_payload=gateway_error_body(
                        "UPSTREAM_AUTH_ERROR",
                        "Upstream service authentication failed",
                    ),
                    error_code="UPSTREAM_AUTH_ERROR",
                )

            if status != 200:
                err_data, _ = await self._read_bounded_json(response, max_bytes=64 * 1024)
                await response.aclose()
                semaphore.release()
                backend_err = validate_backend_error_response(status, err_data)
                if backend_err is not None:
                    code, msg = backend_err
                    return StreamDownloadOpenResult(
                        ok=False,
                        status_code=status,
                        error_payload=gateway_error_body(code, msg),
                        error_code=code,
                    )
                return StreamDownloadOpenResult(
                    ok=False,
                    status_code=502,
                    error_payload=gateway_error_body(
                        "UPSTREAM_ERROR",
                        "Received an unexpected error from upstream service",
                    ),
                    error_code="UPSTREAM_ERROR",
                )

            safe_headers = validate_download_headers(response.headers)
            if safe_headers is None:
                await response.aclose()
                semaphore.release()
                return StreamDownloadOpenResult(
                    ok=False,
                    status_code=502,
                    error_payload=gateway_error_body(
                        "UPSTREAM_ERROR",
                        "Received invalid download metadata from upstream service",
                    ),
                    error_code="UPSTREAM_ERROR",
                )

            chunk_size = self._settings.batch_stream_chunk_bytes
            active_response = response

            async def _byte_stream() -> AsyncIterator[bytes]:
                iterator = active_response.aiter_raw(chunk_size=chunk_size)
                try:
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            LOGGER.warning(
                                "Batch download exceeded overall deadline request_id=%s",
                                request_id,
                            )
                            break
                        try:
                            chunk = await asyncio.wait_for(iterator.__anext__(), timeout=remaining)
                        except StopAsyncIteration:
                            break
                        except (asyncio.TimeoutError, httpx.HTTPError) as stream_exc:
                            LOGGER.warning(
                                "Batch download stream interrupted request_id=%s error_type=%s",
                                request_id,
                                type(stream_exc).__name__,
                            )
                            break
                        if chunk:
                            yield chunk
                finally:
                    try:
                        await active_response.aclose()
                    finally:
                        semaphore.release()

            return StreamDownloadOpenResult(
                ok=True,
                status_code=200,
                headers=safe_headers,
                stream=_byte_stream(),
            )

        except (httpx.TimeoutException, asyncio.TimeoutError):
            if response is not None:
                await response.aclose()
            semaphore.release()
            return StreamDownloadOpenResult(
                ok=False,
                status_code=504,
                error_payload=gateway_error_body("UPSTREAM_TIMEOUT", "Batch download service timed out"),
                error_code="UPSTREAM_TIMEOUT",
            )
        except (httpx.ConnectError, httpx.NetworkError, httpx.PoolTimeout, httpx.RemoteProtocolError):
            if response is not None:
                await response.aclose()
            semaphore.release()
            return StreamDownloadOpenResult(
                ok=False,
                status_code=503,
                error_payload=gateway_error_body("UPSTREAM_UNAVAILABLE", "Batch download service is unavailable"),
                error_code="UPSTREAM_UNAVAILABLE",
            )
        except Exception:
            if response is not None:
                await response.aclose()
            semaphore.release()
            return StreamDownloadOpenResult(
                ok=False,
                status_code=502,
                error_payload=gateway_error_body("UPSTREAM_ERROR", "Upstream batch download error"),
                error_code="UPSTREAM_ERROR",
            )

    async def _check_single_health(self, target: UpstreamTarget, request_id: str) -> str:
        client = self._require_client()
        url = f"{target.base_url}{target.health_path}"
        health_timeout = httpx.Timeout(
            connect=min(self._settings.connect_timeout, self._settings.health_timeout),
            read=self._settings.health_timeout,
            write=self._settings.health_timeout,
            pool=self._settings.health_timeout,
        )
        try:
            async with asyncio.timeout(self._settings.health_timeout + 0.5):
                resp = await client.get(
                    url,
                    headers={"Accept": "application/json", "X-Request-ID": request_id},
                    timeout=health_timeout,
                )
            if resp.status_code != 200:
                return "unavailable"
            body = resp.json()
            if not isinstance(body, dict) or body.get("status") != "ok":
                return "unavailable"
            if target.service_name == "batch":
                buckets = body.get("buckets")
                if (
                    body.get("storage") == "connected"
                    and isinstance(buckets, dict)
                    and buckets.get("telecom") == "ready"
                    and buckets.get("vehicle") == "ready"
                ):
                    return "ready"
                return "unavailable"
            return "ready" if body.get("schema") == "ready" else "unavailable"
        except Exception:
            return "unavailable"

    async def check_backends_health(self, request_id: str) -> dict[str, str]:
        """Concurrently probe all enabled query and batch backends with bounded timeouts."""
        names = list(self._targets.keys())
        results = await asyncio.gather(
            *(self._check_single_health(self._targets[name], request_id) for name in names)
        )
        return dict(zip(names, results, strict=True))
