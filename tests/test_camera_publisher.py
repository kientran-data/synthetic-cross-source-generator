import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

# Ensure test environment variables are set before importing app
os.environ["POSTGRES_PASSWORD"] = "testpass"
os.environ["PUBLISHER_ADMIN_KEY"] = "test_admin_key_16_chars_long"
os.environ["PUBLISHER_ALLOWED_HOSTS"] = "localhost,127.0.0.1,camera-webhook-api"
os.environ["PUBLISHER_ALLOW_HTTP"] = "true"

from services.camera_publisher.main import (
    app,
    check_data_source_readiness,
    initialize,
    REQUIRED_COLUMNS,
)

ADMIN_HEADER = {"X-Admin-Key": "test_admin_key_16_chars_long"}


class TestCameraPublisherDataSource(unittest.TestCase):
    """Tests for Issue 1: Camera Publisher startup and data readiness checks."""

    @patch("services.camera_publisher.main.db")
    def test_readiness_table_missing(self, mock_db):
        """When table does not exist, returns ready=False with descriptive message."""
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_db.return_value.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        mock_cur.fetchone.return_value = {"table_exists": False}

        status = check_data_source_readiness()
        self.assertFalse(status["ready"])
        self.assertFalse(status["table_exists"])
        self.assertIn("does not exist", status["message"])
        self.assertIn("load_camera_observation.ipynb", status["message"])

    @patch("services.camera_publisher.main.db")
    def test_readiness_missing_columns(self, mock_db):
        """When table exists but lacks required columns, reports missing columns."""
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_db.return_value.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        # 1. table exists
        mock_cur.fetchone.side_effect = [{"table_exists": True}]
        # 2. columns only return a subset (missing source_updated_at, etc.)
        mock_cur.fetchall.return_value = [
            {"column_name": "observation_id"},
            {"column_name": "camera_id"},
        ]

        status = check_data_source_readiness()
        self.assertFalse(status["ready"])
        self.assertTrue(status["table_exists"])
        self.assertFalse(status["columns_valid"])
        self.assertIn("source_updated_at", status["missing_columns"])

    @patch("services.camera_publisher.main.db")
    def test_readiness_null_source_updated_at(self, mock_db):
        """When table exists and columns valid but rows have NULL source_updated_at."""
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_db.return_value.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        mock_cur.fetchone.side_effect = [
            {"table_exists": True},
            {"total_count": 100, "null_count": 5},
        ]
        mock_cur.fetchall.return_value = [{"column_name": col} for col in REQUIRED_COLUMNS]

        status = check_data_source_readiness()
        self.assertFalse(status["ready"])
        self.assertIn("NULL source_updated_at", status["message"])

    @patch("services.camera_publisher.main.db")
    def test_readiness_ready_with_data(self, mock_db):
        """When table exists, all columns present and zero nulls, reports ready=True."""
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_db.return_value.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        mock_cur.fetchone.side_effect = [
            {"table_exists": True},
            {"total_count": 50000, "null_count": 0},
        ]
        mock_cur.fetchall.return_value = [{"column_name": col} for col in REQUIRED_COLUMNS]

        status = check_data_source_readiness()
        self.assertTrue(status["ready"])
        self.assertEqual(status["total_rows"], 50000)

    @patch("services.camera_publisher.main.check_data_source_readiness")
    @patch("services.camera_publisher.main.db")
    def test_initialize_does_not_crash_when_table_missing(self, mock_db, mock_readiness):
        """Publisher initialization succeeds even on fresh PostgreSQL without camera table."""
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_db.return_value.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_cur.fetchall.return_value = [
            {"column_name": "requests_per_second"},
            {"column_name": "records_per_request"},
        ]
        mock_readiness.return_value = {
            "ready": False,
            "table_exists": False,
            "message": "Table missing",
        }

        # Must not raise RuntimeError
        try:
            initialize()
        except RuntimeError as e:
            self.fail(f"initialize() raised RuntimeError unexpectedly: {e}")


class TestCameraPublisherEndpoints(unittest.TestCase):
    """Tests for Publisher API status, start, and replay endpoints."""

    def setUp(self):
        self.client = TestClient(app)

    @patch("services.camera_publisher.main.check_data_source_readiness")
    @patch("services.camera_publisher.main.get_state")
    def test_status_endpoint_includes_data_source(self, mock_get_state, mock_readiness):
        mock_get_state.return_value = {
            "id": 1,
            "target_url": "http://camera-webhook-api:8080/api/camera/events",
            "requests_per_second": 5,
            "records_per_request": 20,
            "status": "idle",
            "cursor_updated_at": None,
            "cursor_observation_id": None,
            "sent_count": 0,
            "failure_count": 0,
            "last_error": None,
            "epoch": 1,
        }
        mock_readiness.return_value = {
            "ready": False,
            "table_exists": False,
            "message": "Table missing",
        }

        resp = self.client.get("/publisher/status", headers=ADMIN_HEADER)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("data_source", data)
        self.assertFalse(data["data_source"]["ready"])
        self.assertEqual(data["target_records_per_second"], 100)

    @patch("services.camera_publisher.main.check_data_source_readiness")
    def test_start_fails_safely_when_source_not_ready(self, mock_readiness):
        mock_readiness.return_value = {
            "ready": False,
            "table_exists": False,
            "message": "Table 'public.camera_observations' does not exist.",
        }

        resp = self.client.post("/publisher/start", headers=ADMIN_HEADER)
        self.assertEqual(resp.status_code, 503)
        self.assertIn("Cannot start publisher", resp.json()["detail"])
        self.assertIn("Table 'public.camera_observations' does not exist", resp.json()["detail"])

    @patch("services.camera_publisher.main.check_data_source_readiness")
    @patch("services.camera_publisher.main.get_state")
    def test_replay_unconfirmed_rejected(self, mock_get_state, mock_readiness):
        """Calling replay with confirm=false returns HTTP 400 with warning."""
        resp = self.client.post(
            "/publisher/replay",
            headers=ADMIN_HEADER,
            json={"confirm": False},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Pass confirm=true", resp.json()["detail"])

    @patch("httpx.AsyncClient.get")
    @patch("services.camera_publisher.main.db")
    @patch("services.camera_publisher.main.get_state")
    @patch("services.camera_publisher.main.check_data_source_readiness")
    def test_replay_rejects_when_webhook_in_memory_mode(
        self, mock_readiness, mock_get_state, mock_db, mock_http_get
    ):
        """Replay to MongoDB fails if webhook is running in memory mode."""
        mock_readiness.return_value = {"ready": True, "total_rows": 1000}
        mock_get_state.return_value = {
            "status": "idle",
            "target_url": "http://camera-webhook-api:8080/api/camera/events",
            "requests_per_second": 5,
            "records_per_request": 20,
        }
        # Webhook health returns storage: memory
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "ok", "storage": "memory"}
        mock_http_get.return_value = mock_resp

        resp = self.client.post(
            "/publisher/replay",
            headers=ADMIN_HEADER,
            json={"confirm": True},
        )
        self.assertEqual(resp.status_code, 409)
        self.assertIn("Target webhook storage mode is 'memory'", resp.json()["detail"])
        self.assertIn("switch the webhook to Mongo mode", resp.json()["detail"])

    @patch("httpx.AsyncClient.get")
    @patch("services.camera_publisher.main.db")
    @patch("services.camera_publisher.main.get_state")
    @patch("services.camera_publisher.main.check_data_source_readiness")
    def test_replay_succeeds_when_webhook_in_mongo_mode(
        self, mock_readiness, mock_get_state, mock_db, mock_http_get
    ):
        """Replay resets checkpoint and starts publisher when webhook is in mongo mode."""
        mock_readiness.return_value = {"ready": True, "total_rows": 1000}
        mock_get_state.return_value = {
            "status": "idle",
            "target_url": "http://camera-webhook-api:8080/api/camera/events",
            "requests_per_second": 5,
            "records_per_request": 20,
        }
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "ok", "storage": "mongodb"}
        mock_http_get.return_value = mock_resp

        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_db.return_value.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        resp = self.client.post(
            "/publisher/replay",
            headers=ADMIN_HEADER,
            json={"confirm": True},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "running")
        self.assertEqual(data["mode"], "replay")
        self.assertEqual(data["target_storage"], "mongodb")


if __name__ == "__main__":
    unittest.main()
