"""Regression test for BUG-03: invalid HTTP 200 ACK must not advance publisher checkpoint.

Verifies that when the target webhook responds with HTTP 200 and an invalid/empty
JSON acknowledgement (`{}`), `camera_publisher.worker_loop()` does NOT call
`update_progress()` and DOES invoke `set_error()` after hitting the HTTP client.

Fully mocked (no PostgreSQL or live HTTP server required).
"""

from __future__ import annotations

import asyncio
import pathlib
import sys
import unittest
from unittest.mock import patch

import httpx

TESTS_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from _service_loader import load_service_modules  # noqa: E402

publisher = load_service_modules("camera_publisher")["main"]


class TestCameraPublisherCheckpointAckRegression(unittest.TestCase):
    def test_invalid_http_200_ack_does_not_advance_checkpoint(self) -> None:
        async def scenario() -> None:
            state = {
                "status": "running",
                "target_url": "http://mock-webhook/events",
                "requests_per_second": 1,
                "records_per_request": 2,
                "epoch": 1,
                "sent_count": 100,
                "cursor_observation_id": "OBS0000100",
            }
            rows = [
                {"observation_id": "OBS0000101"},
                {"observation_id": "OBS0000102"},
            ]

            requests_seen: list[httpx.Request] = []

            def handler(request: httpx.Request) -> httpx.Response:
                requests_seen.append(request)
                return httpx.Response(200, json={})

            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

            with (
                patch.object(publisher, "ALLOW_HTTP", True),
                patch.object(publisher, "ALLOWED_HOSTS", {"mock-webhook"}),
                patch.object(publisher.httpx, "AsyncClient", return_value=client),
                patch.object(
                    publisher,
                    "get_state",
                    side_effect=[state, asyncio.CancelledError()],
                ),
                patch.object(publisher, "get_rows", return_value=rows),
                patch.object(publisher, "update_progress") as update_progress,
                patch.object(publisher, "set_error") as set_error,
            ):
                try:
                    await publisher.worker_loop()
                except asyncio.CancelledError:
                    pass

                self.assertGreaterEqual(len(requests_seen), 1)
                update_progress.assert_not_called()
                set_error.assert_called_once()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main(verbosity=2)
