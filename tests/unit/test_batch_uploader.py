"""Unit tests for Batch Uploader (UT-006): CSV contract validation, SHA-256, manifest, overwrite protection, failures."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import pathlib
import sys
import tempfile
from typing import Any
import unittest
from unittest.mock import patch

from botocore.exceptions import ClientError

TESTS_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from _service_loader import ensure_service_package_root  # noqa: E402

ensure_service_package_root("batch_uploader")

from batch_uploader import cli as uploader_cli  # noqa: E402
from batch_uploader.config import UploaderSettings  # noqa: E402
from batch_uploader.contracts import TELECOM_CONTRACT, VEHICLE_CONTRACT  # noqa: E402
from batch_uploader.uploader import (  # noqa: E402
    BatchPublishError,
    BatchValidationError,
    publish_batch,
    validate_and_measure_csv,
)


def _uploader_settings(sources_dir: pathlib.Path) -> UploaderSettings:
    return UploaderSettings(
        s3_endpoint_url="http://object-storage:9000",
        s3_region="us-east-1",
        s3_addressing_style="path",
        access_key="uploader_key",
        secret_key="UploaderSecretPassword_987654!",
        telecom_bucket="telecom-batches",
        vehicle_bucket="vehicle-batches",
        sources_dir=sources_dir,
    )


def _write_valid_csv(
    path: pathlib.Path,
    columns: tuple[str, ...],
    rows: int = 2,
    *,
    with_bom: bool = False,
) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(list(columns))
    for i in range(rows):
        writer.writerow([f"val_{i}_{j}" for j in range(len(columns))])
    raw = buf.getvalue().encode("utf-8")
    if with_bom:
        raw = b"\xef\xbb\xbf" + raw
    path.write_bytes(raw)
    return raw


class FakeUploaderS3Client:
    """In-memory S3 mock tracking operation sequence, overwrite checks, and upload failures."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.call_order: list[str] = []
        self.override_head_size: int | None = None
        self.fail_upload: Exception | None = None
        self.fail_put: Exception | None = None

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self.call_order.append(f"head:{Key}")
        if (Bucket, Key) not in self.objects:
            raise ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                "HeadObject",
            )
        size = self.override_head_size if self.override_head_size is not None else len(self.objects[(Bucket, Key)])
        return {"ContentLength": size}

    def upload_fileobj(self, fileobj: Any, bucket: str, key: str, ExtraArgs: Any = None, Config: Any = None) -> None:
        self.call_order.append(f"upload:{key}")
        if self.fail_upload is not None:
            raise self.fail_upload
        self.objects[(bucket, key)] = fileobj.read()

    def put_object(self, *, Bucket: str, Key: str, Body: Any, ContentLength: int, ContentType: str) -> None:
        self.call_order.append(f"put:{Key}")
        if self.fail_put is not None:
            raise self.fail_put
        self.objects[(Bucket, Key)] = Body.read()


class TestBatchUploaderConfigAndValidation(unittest.TestCase):
    def test_settings_validation_and_secret_masking(self) -> None:
        env = {
            "S3_ENDPOINT_URL": "http://object-storage:9000",
            "S3_UPLOADER_ACCESS_KEY": "uploader_user",
            "S3_UPLOADER_SECRET_KEY": "VerySecretUploaderKey_123456!",
            "S3_TELECOM_BUCKET": "telecom-batches",
            "S3_VEHICLE_BUCKET": "vehicle-batches",
        }
        cfg = UploaderSettings.from_env(env)
        self.assertEqual(cfg.bucket_for("telecom"), "telecom-batches")
        self.assertEqual(cfg.bucket_for("vehicle"), "vehicle-batches")
        self.assertNotIn("VerySecretUploaderKey_123456!", repr(cfg))
        self.assertNotIn("uploader_user", repr(cfg))

        with self.assertRaises(ValueError):
            UploaderSettings.from_env({**env, "S3_TELECOM_BUCKET": "dup-bucket", "S3_VEHICLE_BUCKET": "dup-bucket"})
        with self.assertRaises(ValueError):
            UploaderSettings.from_env({**env, "S3_ENDPOINT_URL": "ftp://invalid"})
        with self.assertRaises(ValueError):
            cfg.bucket_for("bhxh")

    def test_csv_schema_row_column_count_and_raw_sha256_including_bom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            telecom_path = tmp_dir / TELECOM_CONTRACT.filename
            raw_telecom = _write_valid_csv(telecom_path, TELECOM_CONTRACT.expected_columns, rows=3, with_bom=True)

            metrics = validate_and_measure_csv(telecom_path, TELECOM_CONTRACT)
            self.assertEqual(metrics.row_count, 3)
            self.assertEqual(metrics.column_count, 32)
            self.assertEqual(metrics.size_bytes, len(raw_telecom))
            self.assertEqual(metrics.sha256, hashlib.sha256(raw_telecom).hexdigest())

            # Vehicle 28-column CSV without BOM
            vehicle_path = tmp_dir / VEHICLE_CONTRACT.filename
            raw_vehicle = _write_valid_csv(vehicle_path, VEHICLE_CONTRACT.expected_columns, rows=5, with_bom=False)
            v_metrics = validate_and_measure_csv(vehicle_path, VEHICLE_CONTRACT)
            self.assertEqual(v_metrics.row_count, 5)
            self.assertEqual(v_metrics.column_count, 28)
            self.assertEqual(v_metrics.sha256, hashlib.sha256(raw_vehicle).hexdigest())

    def test_csv_validation_rejects_missing_empty_gt_wrong_header_and_bad_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)

            # Missing file
            with self.assertRaises(BatchValidationError):
                validate_and_measure_csv(tmp_dir / "missing.csv", TELECOM_CONTRACT)

            # Empty file
            empty_p = tmp_dir / "empty.csv"
            empty_p.write_bytes(b"")
            with self.assertRaises(BatchValidationError):
                validate_and_measure_csv(empty_p, TELECOM_CONTRACT)

            # Forbidden Ground Truth column
            gt_p = tmp_dir / "gt.csv"
            _write_valid_csv(gt_p, (*VEHICLE_CONTRACT.expected_columns[:-1], "person_id"), rows=1)
            with self.assertRaises(BatchValidationError) as ctx_gt:
                validate_and_measure_csv(gt_p, VEHICLE_CONTRACT)
            self.assertIn("Ground Truth", str(ctx_gt.exception))

            # Wrong column order / missing column
            bad_hdr = tmp_dir / "bad_hdr.csv"
            _write_valid_csv(bad_hdr, VEHICLE_CONTRACT.expected_columns[:-1], rows=1)
            with self.assertRaises(BatchValidationError):
                validate_and_measure_csv(bad_hdr, VEHICLE_CONTRACT)

            # Malformed row width
            bad_row = tmp_dir / "bad_row.csv"
            bad_row.write_text(
                ",".join(VEHICLE_CONTRACT.expected_columns) + "\nonly_one_col\n",
                encoding="utf-8",
            )
            with self.assertRaises(BatchValidationError):
                validate_and_measure_csv(bad_row, VEHICLE_CONTRACT)

            # Invalid UTF-8 bytes
            bad_utf8 = tmp_dir / "bad_utf8.csv"
            bad_utf8.write_bytes(b"\xff\xfe\x80\x81")
            with self.assertRaises(BatchValidationError):
                validate_and_measure_csv(bad_utf8, VEHICLE_CONTRACT)


class TestBatchUploaderPublishAndFailures(unittest.TestCase):
    def test_two_phase_publish_generates_manifest_after_data_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            csv_path = tmp_dir / TELECOM_CONTRACT.filename
            raw = _write_valid_csv(csv_path, TELECOM_CONTRACT.expected_columns, rows=4)
            settings = _uploader_settings(tmp_dir)
            s3 = FakeUploaderS3Client()

            fixed_uuid = "12345678-1234-4123-8123-123456789abc"
            with patch("batch_uploader.uploader.uuid.uuid4", return_value=fixed_uuid):
                manifest = publish_batch(settings, "telecom", s3_client=s3)

            self.assertEqual(manifest["schema_version"], 1)
            self.assertEqual(manifest["batch_id"], fixed_uuid)
            self.assertEqual(manifest["dataset"], "telecom")
            self.assertEqual(manifest["filename"], "src_telecom_customers.csv")
            self.assertEqual(manifest["row_count"], 4)
            self.assertEqual(manifest["column_count"], 32)
            self.assertEqual(manifest["size_bytes"], len(raw))
            self.assertEqual(manifest["sha256"], hashlib.sha256(raw).hexdigest())

            # Strict two-phase ordering: collision checks -> upload data -> head verify -> put manifest LAST
            self.assertEqual(
                s3.call_order,
                [
                    f"head:batches/{fixed_uuid}/data.csv",
                    f"head:manifests/{fixed_uuid}.json",
                    f"upload:batches/{fixed_uuid}/data.csv",
                    f"head:batches/{fixed_uuid}/data.csv",
                    f"put:manifests/{fixed_uuid}.json",
                ],
            )
            stored_manifest = json.loads(
                s3.objects[("telecom-batches", f"manifests/{fixed_uuid}.json")].decode("utf-8")
            )
            self.assertEqual(stored_manifest, manifest)

    def test_overwrite_protection_aborts_before_upload_on_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            _write_valid_csv(tmp_dir / VEHICLE_CONTRACT.filename, VEHICLE_CONTRACT.expected_columns, rows=1)
            settings = _uploader_settings(tmp_dir)
            s3 = FakeUploaderS3Client()
            fixed_uuid = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
            # Pre-seed existing batch object
            s3.objects[("vehicle-batches", f"batches/{fixed_uuid}/data.csv")] = b"existing"

            with patch("batch_uploader.uploader.uuid.uuid4", return_value=fixed_uuid):
                with self.assertRaises(BatchPublishError) as ctx:
                    publish_batch(settings, "vehicle", s3_client=s3)
            self.assertIn("Collision", str(ctx.exception))
            self.assertNotIn(f"upload:batches/{fixed_uuid}/data.csv", s3.call_order)
            self.assertNotIn(f"put:manifests/{fixed_uuid}.json", s3.call_order)

    def test_upload_size_mismatch_and_transport_error_do_not_publish_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            _write_valid_csv(tmp_dir / VEHICLE_CONTRACT.filename, VEHICLE_CONTRACT.expected_columns, rows=2)
            settings = _uploader_settings(tmp_dir)
            fixed_uuid = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

            # Case 1: Uploaded size disagrees with measured CSV size -> abort before manifest put
            s3_mismatch = FakeUploaderS3Client()
            s3_mismatch.override_head_size = 999999
            with patch("batch_uploader.uploader.uuid.uuid4", return_value=fixed_uuid):
                with self.assertRaises(BatchPublishError):
                    publish_batch(settings, "vehicle", s3_client=s3_mismatch)
            self.assertNotIn(("vehicle-batches", f"manifests/{fixed_uuid}.json"), s3_mismatch.objects)

            # Case 2: S3 upload failure -> abort before manifest put
            s3_err = FakeUploaderS3Client()
            s3_err.fail_upload = RuntimeError("simulated S3 write failure")
            with patch("batch_uploader.uploader.uuid.uuid4", return_value=fixed_uuid):
                with self.assertRaises(RuntimeError):
                    publish_batch(settings, "vehicle", s3_client=s3_err)
            self.assertNotIn(("vehicle-batches", f"manifests/{fixed_uuid}.json"), s3_err.objects)

    def test_cli_exit_codes_for_config_and_validation_errors(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(uploader_cli.main(["upload", "--dataset", "telecom"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
