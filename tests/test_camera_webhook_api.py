import hashlib
import os
import unittest
from fastapi.testclient import TestClient

os.environ["WEBHOOK_STORAGE_MODE"] = "memory"
os.environ["MEMORY_MAX_SEEN_IDS"] = "5"
os.environ["CAMERA_WEBHOOK_BEARER_TOKEN"] = "test_bearer_token_16_chars"

from services.camera_webhook_api.main import app, SOURCE_FIELDS

AUTH_HEADER = {"Authorization": "Bearer test_bearer_token_16_chars"}


def make_valid_event(obs_id="OBS0000001", cam_id="CAM001"):
    return {
        "observation_id": obs_id,
        "camera_id": cam_id,
        "location_code": "LOC001",
        "camera_name": "Test Camera",
        "road_name": "Test Road",
        "province_name": "Hà Nội",
        "latitude": 21.0,
        "longitude": 105.8,
        "observed_at": "20-10-2026 06:00:02",
        "detected_plate_number": "30A12345",
        "detected_plate_color": "Trắng",
        "detected_vehicle_type": "Ô tô",
        "confidence_score": 0.99,
        "speed_kph": 50.0,
        "lane_number": 1,
        "image_snapshot_path": "synthetic://camera/1.jpg",
        "observation_direction": "Bắc → Nam",
        "camera_location_address": "Test Address",
        "camera_managing_agency": "Công an Hà Nội",
        "source_updated_at": "20-10-2026 06:00:50",
        "plate_crop_image_path": "synthetic://camera/crop1.jpg",
    }


class TestCameraWebhookMemoryMode(unittest.TestCase):
    """Tests for Webhook in RAM mode with FIFO eviction and stats inspection."""

    def setUp(self):
        self._ctx = TestClient(app)
        self.client = self._ctx.__enter__()

    def tearDown(self):
        self._ctx.__exit__(None, None, None)

    def test_health_returns_memory_mode(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok", "storage": "memory"})

    def test_single_event_ingestion(self):
        event = make_valid_event("OBS_SINGLE_1")
        resp = self.client.post(
            "/api/camera/events",
            headers={**AUTH_HEADER, "Idempotency-Key": "OBS_SINGLE_1"},
            json=event,
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["accepted_count"], 1)
        self.assertEqual(data["inserted_count"], 1)

    def test_fifo_eviction_when_cap_exceeded(self):
        """When more than MEMORY_MAX_SEEN_IDS (5) events arrive, oldest are evicted."""
        # Send 7 distinct events
        for i in range(1, 8):
            oid = f"OBS_FIFO_{i}"
            event = make_valid_event(oid)
            resp = self.client.post(
                "/api/camera/events",
                headers={**AUTH_HEADER, "Idempotency-Key": oid},
                json=event,
            )
            self.assertEqual(resp.status_code, 200)

        # Inspect /received
        resp = self.client.get("/received")
        self.assertEqual(resp.status_code, 200)
        stats = resp.json()
        self.assertEqual(stats["storage"], "memory")
        self.assertEqual(stats["max_cached_ids"], 5)
        self.assertEqual(stats["cached_ids"], 5)
        self.assertGreaterEqual(stats["evicted_ids"], 2)
        # Verify last_5_events has at most 5 items
        self.assertLessEqual(len(stats["last_5_events"]), 5)

    def test_batch_event_ingestion_with_idempotency_key(self):
        events = [make_valid_event(f"OBS_BATCH_{i}") for i in range(3)]
        ids = [e["observation_id"] for e in events]
        digest = hashlib.sha256("\x1f".join(ids).encode("utf-8")).hexdigest()
        batch_key = f"batch-{digest}"

        resp = self.client.post(
            "/api/camera/events",
            headers={**AUTH_HEADER, "Idempotency-Key": batch_key},
            json={"events": events},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["accepted_count"], 3)


if __name__ == "__main__":
    unittest.main()
