"""Reusable NODE Gateway HTTP client with bounded retries, strict TLS, and zero credential leaks."""

from __future__ import annotations

from collections.abc import Callable
import json
import logging
import time
from typing import Any

import httpx

from .config import OutSettings

LOGGER = logging.getLogger("out_consumer.gateway")

RETRYABLE_HTTP_STATUSES = frozenset({502, 503, 504})


class GatewayClientError(RuntimeError):
    """Sanitized Gateway request failure preserving Gateway error code when available."""

    def __init__(self, message: str, *, status_code: int | None = None, error_code: str = "GATEWAY_ERROR") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code


def _extract_gateway_error(response: httpx.Response) -> tuple[str, str]:
    try:
        body = response.json()
        if isinstance(body, dict) and isinstance(body.get("detail"), dict):
            code = str(body["detail"].get("code") or f"HTTP_{response.status_code}")
            msg = str(body["detail"].get("message") or "Gateway request failed")
            return code, msg
    except Exception:
        pass
    return f"HTTP_{response.status_code}", f"Gateway returned HTTP {response.status_code}"


class NodeGatewayClient:
    """Shared synchronous HTTPX client communicating exclusively with NODE Gateway."""

    def __init__(
        self,
        settings: OutSettings,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._base_url = settings.gateway_url.rstrip("/")
        self._client = httpx.Client(
            base_url=self._base_url,
            follow_redirects=False,
            trust_env=False,
            verify=True,
            transport=transport,
            timeout=httpx.Timeout(
                connect=settings.connect_timeout,
                read=settings.query_timeout,
                write=settings.connect_timeout,
                pool=settings.connect_timeout,
            ),
        )

    def __enter__(self) -> NodeGatewayClient:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _auth_headers(self, *, accept: str = "application/json") -> dict[str, str]:
        token = self._settings.gateway_bearer_token
        if not token:
            raise GatewayClientError(
                "OUT_GATEWAY_BEARER_TOKEN is required for authenticated Gateway requests",
                status_code=401,
                error_code="UNAUTHORIZED",
            )
        return {
            "Authorization": f"Bearer {token}",
            "Accept": accept,
        }

    def check_health(self) -> tuple[int, dict[str, Any]]:
        """Inspect Gateway readiness via unauthenticated GET /health."""
        timeout = httpx.Timeout(
            connect=self._settings.connect_timeout,
            read=self._settings.metadata_timeout,
            write=self._settings.connect_timeout,
            pool=self._settings.connect_timeout,
        )
        try:
            resp = self._client.get("/health", headers={"Accept": "application/json"}, timeout=timeout)
        except httpx.HTTPError as exc:
            raise GatewayClientError(
                f"Unable to reach NODE Gateway ({type(exc).__name__})",
                error_code="GATEWAY_UNREACHABLE",
            ) from None
        try:
            payload = resp.json()
        except Exception as exc:
            raise GatewayClientError(
                "Gateway /health returned non-JSON response",
                status_code=resp.status_code,
                error_code="INVALID_GATEWAY_RESPONSE",
            ) from exc
        if not isinstance(payload, dict):
            raise GatewayClientError(
                "Gateway /health returned unexpected JSON payload",
                status_code=resp.status_code,
                error_code="INVALID_GATEWAY_RESPONSE",
            )
        return resp.status_code, payload

    def get_json(
        self,
        path: str,
        *,
        params: list[tuple[str, str]] | None = None,
        read_timeout: float | None = None,
    ) -> dict[str, Any]:
        """Execute an authenticated GET request with bounded retries for transient failures only."""
        headers = self._auth_headers(accept="application/json")
        timeout = httpx.Timeout(
            connect=self._settings.connect_timeout,
            read=self._settings.query_timeout if read_timeout is None else read_timeout,
            write=self._settings.connect_timeout,
            pool=self._settings.connect_timeout,
        )
        attempts = self._settings.max_retries + 1

        for attempt in range(1, attempts + 1):
            try:
                resp = self._client.get(path, params=params, headers=headers, timeout=timeout)
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError) as exc:
                if attempt < attempts:
                    delay = self._settings.retry_backoff_seconds * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "Transient Gateway error on %s (attempt %d/%d, error_type=%s); retrying in %.1fs",
                        path,
                        attempt,
                        attempts,
                        type(exc).__name__,
                        delay,
                    )
                    time.sleep(delay)
                    continue
                raise GatewayClientError(
                    f"Gateway request failed after {attempts} attempts ({type(exc).__name__})",
                    error_code="GATEWAY_UNAVAILABLE",
                ) from None
            except httpx.HTTPError as exc:
                raise GatewayClientError(
                    f"Gateway HTTP error ({type(exc).__name__})",
                    error_code="GATEWAY_ERROR",
                ) from None

            if resp.status_code == 200:
                try:
                    data = resp.json()
                except Exception:
                    raise GatewayClientError(
                        "Gateway returned malformed JSON response",
                        status_code=200,
                        error_code="INVALID_GATEWAY_RESPONSE",
                    ) from None
                if not isinstance(data, dict):
                    raise GatewayClientError(
                        "Gateway returned unexpected JSON root type",
                        status_code=200,
                        error_code="INVALID_GATEWAY_RESPONSE",
                    )
                return data

            err_code, err_msg = _extract_gateway_error(resp)
            if resp.status_code in RETRYABLE_HTTP_STATUSES and attempt < attempts:
                delay = self._settings.retry_backoff_seconds * (2 ** (attempt - 1))
                LOGGER.warning(
                    "Retryable Gateway status=%d code=%s on %s (attempt %d/%d); retrying in %.1fs",
                    resp.status_code,
                    err_code,
                    path,
                    attempt,
                    attempts,
                    delay,
                )
                time.sleep(delay)
                continue

            raise GatewayClientError(err_msg, status_code=resp.status_code, error_code=err_code)

        raise GatewayClientError("Gateway request exhausted retries", error_code="GATEWAY_UNAVAILABLE")

    def stream_download(
        self,
        path: str,
        *,
        on_open: Callable[[httpx.Response], None],
        on_chunk: Callable[[bytes], None],
        on_retry_reset: Callable[[], None],
    ) -> dict[str, str]:
        """Stream raw CSV bytes from NODE Gateway with overall download deadline and safe restart-on-retry."""
        headers = self._auth_headers(accept="text/csv, application/json")
        headers["Accept-Encoding"] = "identity"
        timeout = httpx.Timeout(
            connect=self._settings.connect_timeout,
            read=self._settings.download_read_timeout,
            write=self._settings.connect_timeout,
            pool=self._settings.connect_timeout,
        )
        attempts = self._settings.max_retries + 1

        for attempt in range(1, attempts + 1):
            deadline = time.monotonic() + self._settings.download_total_timeout
            try:
                with self._client.stream("GET", path, headers=headers, timeout=timeout) as resp:
                    if resp.status_code != 200:
                        resp.read()
                        err_code, err_msg = _extract_gateway_error(resp)
                        if resp.status_code in RETRYABLE_HTTP_STATUSES and attempt < attempts:
                            on_retry_reset()
                            delay = self._settings.retry_backoff_seconds * (2 ** (attempt - 1))
                            LOGGER.warning(
                                "Retryable download status=%d code=%s (attempt %d/%d); restarting in %.1fs",
                                resp.status_code,
                                err_code,
                                attempt,
                                attempts,
                                delay,
                            )
                            time.sleep(delay)
                            continue
                        raise GatewayClientError(err_msg, status_code=resp.status_code, error_code=err_code)

                    content_encoding = resp.headers.get("content-encoding", "").strip().lower()
                    if content_encoding and content_encoding != "identity":
                        raise GatewayClientError(
                            f"Unexpected Content-Encoding on raw batch download: {content_encoding}",
                            status_code=200,
                            error_code="UNEXPECTED_CONTENT_ENCODING",
                        )

                    on_open(resp)
                    for chunk in resp.iter_bytes(chunk_size=self._settings.download_chunk_bytes):
                        if time.monotonic() > deadline:
                            raise httpx.ReadTimeout("Overall batch download timeout exceeded")
                        if chunk:
                            on_chunk(chunk)

                    return {k.lower(): v for k, v in resp.headers.items()}

            except (httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError) as exc:
                on_retry_reset()
                if attempt < attempts:
                    delay = self._settings.retry_backoff_seconds * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "Interrupted download stream (attempt %d/%d, error_type=%s); restarting in %.1fs",
                        attempt,
                        attempts,
                        type(exc).__name__,
                        delay,
                    )
                    time.sleep(delay)
                    continue
                raise GatewayClientError(
                    f"Download failed after {attempts} attempts ({type(exc).__name__})",
                    error_code="DOWNLOAD_FAILED",
                ) from None
            except GatewayClientError:
                on_retry_reset()
                raise
            except Exception as exc:
                on_retry_reset()
                raise GatewayClientError(
                    f"Unexpected download error ({type(exc).__name__})",
                    error_code="DOWNLOAD_FAILED",
                ) from None

        raise GatewayClientError("Download exhausted retries", error_code="DOWNLOAD_FAILED")
