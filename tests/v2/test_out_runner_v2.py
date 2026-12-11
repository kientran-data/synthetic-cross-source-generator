"""Unit tests for Generic OUT Job Runner, MongoDB Sink, Rate Limiter, and Offline HTML Reporting (V2)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time
from typing import Any

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_RUNNER_DIR = str(REPO_ROOT / "services" / "out_runner")
if OUT_RUNNER_DIR not in sys.path:
    sys.path.insert(0, OUT_RUNNER_DIR)

for mod_name in list(sys.modules):
    if mod_name == "app" or mod_name.startswith("app."):
        del sys.modules[mod_name]

from app.adapters import run_query_job  # noqa: E402
from app.config import MongoSettings, parse_bool_flag, parse_kv_params, resolve_token_from_env, validate_url  # noqa: E402
from app.mongo_sink import MongoSink  # noqa: E402
from app.rate_limiter import TokenBucketRateLimiter  # noqa: E402
from app.reporting import render_report_from_dir  # noqa: E402


class FakeInsertResult:
    def __init__(self, count: int) -> None:
        self.inserted_ids = list(range(count))


class FakeCollection:
    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []
        self.indexes: list[Any] = []

    def create_index(self, keys: Any) -> str:
        self.indexes.append(keys)
        return "idx"

    def insert_many(self, docs: list[dict[str, Any]], ordered: bool = False) -> FakeInsertResult:
        self.docs.extend(docs)
        return FakeInsertResult(len(docs))


class FakeAdmin:
    def command(self, name: str) -> dict[str, int]:
        return {"ok": 1}


class FakeMongoClient:
    def __init__(self) -> None:
        self.admin = FakeAdmin()
        self.collections: dict[tuple[str, str], FakeCollection] = {}
        self.closed = False

    def __getitem__(self, db_name: str) -> dict[str, FakeCollection]:
        client = self

        class _DB:
            def __getitem__(self, coll_name: str) -> FakeCollection:
                key = (db_name, coll_name)
                if key not in client.collections:
                    client.collections[key] = FakeCollection()
                return client.collections[key]

        return _DB()  # type: ignore[return-value]

    def close(self) -> None:
        self.closed = True


def test_config_validation_and_token_env(monkeypatch: pytest.MonkeyPatch) -> None:
    assert validate_url("http://bhxh-api:8000/api/v1/bhxh") == "http://bhxh-api:8000/api/v1/bhxh"
    with pytest.raises(ValueError):
        validate_url("ftp://bad-scheme/file")

    monkeypatch.setenv("TEST_V2_TOKEN", "my-secret-token-value-123456")
    assert resolve_token_from_env("TEST_V2_TOKEN") == "my-secret-token-value-123456"
    with pytest.raises(ValueError):
        resolve_token_from_env("MISSING_ENV_VAR_XYZ")

    assert parse_kv_params(["from_date=2026-01-01", "province=Ha Noi"]) == {
        "from_date": "2026-01-01",
        "province": "Ha Noi",
    }
    assert parse_bool_flag("true") is True
    assert parse_bool_flag("false") is False


def test_rate_limiter_enforces_target_rps() -> None:
    limiter = TokenBucketRateLimiter(20.0)  # 50ms per request
    t0 = time.monotonic()
    for _ in range(4):
        assert limiter.acquire() is True
    elapsed = time.monotonic() - t0
    assert elapsed >= 0.12  # 3 intervals of 50ms = ~150ms


def test_query_job_save_data_false_produces_no_mongo_writes_and_offline_html(tmp_path: Path) -> None:
    pages = {
        "1": {"page": 1, "has_next": True, "next_cursor": "cur2", "data": [{"id": 1}, {"id": 2}]},
        "2": {"page": 2, "has_next": False, "next_cursor": None, "data": [{"id": 3}]},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer secret-tok-123456"
        p = request.url.params.get("page", "1")
        return httpx.Response(200, json=pages[p])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    fake_mongo = FakeMongoClient()
    out_dir = tmp_path / "job_nosave"

    summary = run_query_job(
        job_id="job_nosave",
        source_name="bhxh",
        url="http://bhxh-api:8000/api/v1/bhxh",
        token="secret-tok-123456",
        params={"province": "Ha Noi"},
        pagination="offset",
        page_size=2,
        max_pages=None,
        target_rps=None,
        timeout_sec=10.0,
        save_data=False,
        sink="none",
        mongo_settings=MongoSettings(enabled=False),
        output_dir=out_dir,
        client_override=client,
        mongo_client_override=fake_mongo,
    )

    assert summary["total_requests"] == 2
    assert summary["total_records"] == 3
    assert summary["failed_requests"] == 0
    assert summary["mongo_sink"]["enabled"] is False
    assert fake_mongo.collections == {}

    # Verify artifacts & secret hygiene + offline HTML
    cfg_text = (out_dir / "job_config.json").read_text(encoding="utf-8")
    assert "secret-tok-123456" not in cfg_text
    html_text = (out_dir / "report.html").read_text(encoding="utf-8")
    assert "<svg" in html_text
    assert "https://" not in html_text and "http://cdn" not in html_text

    # Re-render report from directory
    rerendered = render_report_from_dir(out_dir)
    assert rerendered.is_file()


def test_query_job_cursor_pagination_with_mongo_sink_record_mode(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        cur = request.url.params.get("cursor")
        if cur is None:
            return httpx.Response(200, json={"has_next": True, "next_cursor": "c_page_2", "data": [{"id": 10}, {"id": 11}]})
        assert cur == "c_page_2"
        return httpx.Response(200, json={"has_next": False, "next_cursor": None, "data": [{"id": 12}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    fake_mongo = FakeMongoClient()
    mongo_cfg = MongoSettings(
        enabled=True,
        uri="mongodb://user:pass@out-mongo:27017/?authSource=admin",
        database="out_sink",
        collection="bhxh_records",
        mode="record",
        batch_size=2,
    )
    out_dir = tmp_path / "job_mongo"

    summary = run_query_job(
        job_id="job_mongo",
        source_name="bhxh",
        url="http://bhxh-api:8000/api/v1/bhxh",
        token="tok-1234567890abcdef",
        params={"from_date": "2026-01-01"},
        pagination="cursor",
        page_size=2,
        max_pages=None,
        target_rps=None,
        timeout_sec=10.0,
        save_data=True,
        sink="mongo",
        mongo_settings=mongo_cfg,
        output_dir=out_dir,
        client_override=client,
        mongo_client_override=fake_mongo,
    )

    assert summary["total_requests"] == 2
    assert summary["total_records"] == 3
    assert summary["mongo_sink"]["documents_written"] == 3
    assert summary["mongo_sink"]["records_persisted"] == 3
    coll = fake_mongo.collections[("out_sink", "bhxh_records")]
    assert len(coll.docs) == 3
    assert len(coll.indexes) == 2
    assert fake_mongo.closed is True

    # Ensure MongoDB URI/password never leaked into job_config.json
    cfg = json.loads((out_dir / "job_config.json").read_text(encoding="utf-8"))
    assert "pass" not in json.dumps(cfg)


def test_mongo_sink_response_mode_writes_single_doc() -> None:
    fake_mongo = FakeMongoClient()
    sink = MongoSink(
        MongoSettings(enabled=True, uri="mongodb://x", database="db1", collection="resp1", mode="response", batch_size=10),
        job_id="j1",
        source_name="camera",
        client_override=fake_mongo,
    )
    sink.connect()
    sink.write_page(page_index=1, request_url="http://camera/query?page=1", payload={"count": 2, "data": [{"a": 1}, {"a": 2}]})
    sink.close()
    assert sink.documents_written == 1
    assert sink.records_persisted == 2
    assert len(fake_mongo.collections[("db1", "resp1")].docs) == 1
