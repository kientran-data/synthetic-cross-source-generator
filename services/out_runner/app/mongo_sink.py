"""Optional MongoDB persistence sink (disabled cleanly when save-data=false)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any

from app.config import MongoSettings

LOGGER = logging.getLogger("out_runner.mongo_sink")
MAX_BSON_DOC_BYTES = 12 * 1024 * 1024  # Safe margin below MongoDB 16 MiB document limit


class MongoSink:
    """Bounded bulk-writing MongoDB sink supporting record-level and response-level storage."""

    def __init__(
        self,
        settings: MongoSettings,
        *,
        job_id: str,
        source_name: str,
        client_override: Any | None = None,
    ) -> None:
        self._settings = settings
        self._job_id = job_id
        self._source_name = source_name
        self._client: Any = client_override
        self._collection: Any = None
        self._buffer: list[dict[str, Any]] = []
        self._documents_written = 0
        self._records_persisted = 0
        self._chunks_split = 0

    @property
    def enabled(self) -> bool:
        return self._settings.enabled

    @property
    def documents_written(self) -> int:
        return self._documents_written

    @property
    def records_persisted(self) -> int:
        return self._records_persisted

    def connect(self) -> None:
        if not self._settings.enabled:
            return
        if self._client is None:
            from pymongo import MongoClient

            self._client = MongoClient(
                self._settings.uri,
                connectTimeoutMS=self._settings.connect_timeout_ms,
                serverSelectionTimeoutMS=self._settings.server_selection_timeout_ms,
            )
        # Verify connectivity early
        self._client.admin.command("ping")
        db = self._client[self._settings.database]
        self._collection = db[self._settings.collection]
        self._collection.create_index([("job_id", 1), ("ingested_at", -1)])
        self._collection.create_index([("source", 1), ("job_id", 1)])
        LOGGER.info(
            "MongoDB sink connected (db=%s, collection=%s, mode=%s)",
            self._settings.database,
            self._settings.collection,
            self._settings.mode,
        )

    def write_page(
        self,
        *,
        page_index: int,
        request_url: str,
        payload: dict[str, Any],
    ) -> None:
        if not self._settings.enabled or self._collection is None:
            return
        now = datetime.now(timezone.utc)
        records = payload.get("data")
        if not isinstance(records, list):
            records = []

        if self._settings.mode == "response":
            # Guard against exceeding MongoDB 16 MiB BSON document limit
            encoded_len = len(json.dumps(records, default=str).encode("utf-8"))
            if encoded_len <= MAX_BSON_DOC_BYTES:
                doc = {
                    "job_id": self._job_id,
                    "source": self._source_name,
                    "page_index": page_index,
                    "request_url": request_url,
                    "ingested_at": now,
                    "record_count": len(records),
                    "metadata": {k: v for k, v in payload.items() if k != "data"},
                    "data": records,
                }
                self._buffer.append(doc)
                self._records_persisted += len(records)
            else:
                # Split oversized response safely into bounded chunks
                chunk: list[Any] = []
                chunk_bytes = 0
                part_idx = 0
                for rec in records:
                    rec_len = len(json.dumps(rec, default=str).encode("utf-8"))
                    if chunk and chunk_bytes + rec_len > MAX_BSON_DOC_BYTES:
                        self._buffer.append(
                            {
                                "job_id": self._job_id,
                                "source": self._source_name,
                                "page_index": page_index,
                                "chunk_index": part_idx,
                                "request_url": request_url,
                                "ingested_at": now,
                                "record_count": len(chunk),
                                "data": chunk,
                            }
                        )
                        self._chunks_split += 1
                        self._records_persisted += len(chunk)
                        part_idx += 1
                        chunk = []
                        chunk_bytes = 0
                    chunk.append(rec)
                    chunk_bytes += rec_len
                if chunk:
                    self._buffer.append(
                        {
                            "job_id": self._job_id,
                            "source": self._source_name,
                            "page_index": page_index,
                            "chunk_index": part_idx,
                            "request_url": request_url,
                            "ingested_at": now,
                            "record_count": len(chunk),
                            "data": chunk,
                        }
                    )
                    self._records_persisted += len(chunk)
        else:
            # Record-level documents (bounded by batch_size)
            for idx, rec in enumerate(records):
                self._buffer.append(
                    {
                        "job_id": self._job_id,
                        "source": self._source_name,
                        "page_index": page_index,
                        "record_index": idx,
                        "ingested_at": now,
                        "record": rec,
                    }
                )
                self._records_persisted += 1
                if len(self._buffer) >= self._settings.batch_size:
                    self.flush()

        if len(self._buffer) >= self._settings.batch_size:
            self.flush()

    def flush(self) -> None:
        if not self._settings.enabled or self._collection is None or not self._buffer:
            return
        res = self._collection.insert_many(self._buffer, ordered=False)
        self._documents_written += len(res.inserted_ids)
        self._buffer.clear()

    def close(self) -> None:
        try:
            self.flush()
        finally:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None
                self._collection = None

    def summary(self) -> dict[str, Any]:
        return {
            "enabled": self._settings.enabled,
            "database": self._settings.database if self._settings.enabled else None,
            "collection": self._settings.collection if self._settings.enabled else None,
            "mode": self._settings.mode if self._settings.enabled else None,
            "documents_written": self._documents_written,
            "records_persisted": self._records_persisted,
            "oversized_chunks_split": self._chunks_split,
        }
