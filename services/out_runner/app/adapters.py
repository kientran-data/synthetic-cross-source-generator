"""Job execution adapters: HTTP Query, Benchmark, HTTP Batch, Direct S3/RustFS, and Health."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import logging
import os
from pathlib import Path
import threading
import time
from typing import Any

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.config import Config as BotoConfig
import httpx

from app.config import MongoSettings, validate_url
from app.mongo_sink import MongoSink
from app.rate_limiter import TokenBucketRateLimiter
from app.reporting import MetricsCollector, write_job_artifacts

LOGGER = logging.getLogger("out_runner.adapters")


def _auth_headers(token: str | None) -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def run_query_job(
    *,
    job_id: str,
    source_name: str,
    url: str,
    token: str | None,
    params: dict[str, str],
    pagination: str,
    page_size: int,
    max_pages: int | None,
    target_rps: float | None,
    timeout_sec: float,
    save_data: bool,
    sink: str,
    mongo_settings: MongoSettings,
    output_dir: Path,
    client_override: httpx.Client | None = None,
    mongo_client_override: Any | None = None,
) -> dict[str, Any]:
    """Execute paginated query retrieval with optional MongoDB or NDJSON file sink."""
    clean_url = validate_url(url)
    collector = MetricsCollector(job_id=job_id, job_type="query", target_rps=target_rps)
    limiter = TokenBucketRateLimiter(target_rps)

    mongo_sink = MongoSink(
        mongo_settings,
        job_id=job_id,
        source_name=source_name,
        client_override=mongo_client_override,
    )
    file_sink_path: Path | None = None
    file_handle: Any = None
    file_records_written = 0

    if save_data and sink == "mongo":
        mongo_sink.connect()
    elif save_data and sink == "file":
        file_sink_path = output_dir / f"{source_name}_records.ndjson"
        file_handle = file_sink_path.open("w", encoding="utf-8")

    headers = _auth_headers(token)
    t0 = time.monotonic()
    pages_fetched = 0
    page_num = 1
    next_cursor: str | None = None
    owns_client = client_override is None
    client = client_override or httpx.Client(timeout=timeout_sec)

    try:
        while True:
            if max_pages is not None and pages_fetched >= max_pages:
                break
            if not limiter.acquire():
                break

            req_params = dict(params)
            if pagination == "offset":
                req_params["page"] = str(page_num)
                req_params["page_size"] = str(page_size)
            elif pagination == "cursor":
                req_params["page_size"] = str(page_size)
                if next_cursor is not None:
                    req_params["cursor"] = next_cursor
                else:
                    req_params["page"] = "1"
            elif pagination == "none":
                pass
            else:
                raise ValueError(f"Unsupported pagination mode: {pagination!r}")

            req_start = time.monotonic()
            offset_sec = req_start - t0
            try:
                resp = client.get(clean_url, params=req_params, headers=headers)
                lat_ms = (time.monotonic() - req_start) * 1000.0
                raw_bytes = resp.content
                if resp.status_code != 200:
                    collector.record(
                        ts_offset_sec=offset_sec,
                        status_code=resp.status_code,
                        latency_ms=lat_ms,
                        bytes_received=len(raw_bytes),
                        error=f"HTTP {resp.status_code}",
                    )
                    break

                payload = resp.json()
                data = payload.get("data") if isinstance(payload, dict) else []
                if not isinstance(data, list):
                    data = []
                collector.record(
                    ts_offset_sec=offset_sec,
                    status_code=200,
                    latency_ms=lat_ms,
                    records=len(data),
                    bytes_received=len(raw_bytes),
                )
                pages_fetched += 1

                if save_data and sink == "mongo":
                    mongo_sink.write_page(page_index=pages_fetched, request_url=str(resp.url), payload=payload)
                elif save_data and sink == "file" and file_handle is not None:
                    for rec in data:
                        file_handle.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        file_records_written += 1

                if pagination == "none":
                    break
                has_next = bool(payload.get("has_next")) if isinstance(payload, dict) else False
                if not has_next:
                    break
                if pagination == "cursor":
                    next_cursor = payload.get("next_cursor")
                    if not next_cursor:
                        break
                else:
                    page_num += 1

            except Exception as exc:
                lat_ms = (time.monotonic() - req_start) * 1000.0
                collector.record(
                    ts_offset_sec=offset_sec,
                    status_code=0,
                    latency_ms=lat_ms,
                    error=type(exc).__name__,
                )
                break
    finally:
        if file_handle is not None:
            file_handle.close()
        mongo_sink.close()
        if owns_client:
            client.close()

    duration = time.monotonic() - t0
    job_config = {
        "job_id": job_id,
        "job_type": "query",
        "source_name": source_name,
        "url": clean_url,
        "params": params,
        "pagination": pagination,
        "page_size": page_size,
        "max_pages": max_pages,
        "target_rps": target_rps,
        "save_data": save_data,
        "sink": sink if save_data else "none",
        "mongo": mongo_settings.sanitized_dict(),
    }
    extra: dict[str, Any] = {
        "source_name": source_name,
        "pages_fetched": pages_fetched,
        "save_data": save_data,
        "sink": sink if save_data else "none",
        "mongo_sink": mongo_sink.summary(),
    }
    if file_sink_path is not None:
        extra["file_sink"] = {"path": str(file_sink_path), "records_written": file_records_written}

    summary, timeseries, errors = collector.finalize(duration_sec=duration, extra=extra)
    artifacts = write_job_artifacts(
        output_dir, job_config=job_config, summary=summary, timeseries=timeseries, errors=errors
    )
    summary["artifacts"] = artifacts
    return summary


def run_benchmark_job(
    *,
    job_id: str,
    source_name: str,
    url: str,
    token: str | None,
    params: dict[str, str],
    page_size: int,
    duration_sec: float,
    workers: int,
    target_rps: float | None,
    timeout_sec: float,
    save_data: bool,
    sink: str,
    mongo_settings: MongoSettings,
    output_dir: Path,
) -> dict[str, Any]:
    """Run multi-worker HTTP load benchmark with target RPS control and live metrics."""
    clean_url = validate_url(url)
    if duration_sec <= 0 or duration_sec > 3600:
        raise ValueError("duration_sec must be between 1 and 3600")
    if workers < 1 or workers > 128:
        raise ValueError("workers must be between 1 and 128")

    collector = MetricsCollector(job_id=job_id, job_type="benchmark", target_rps=target_rps)
    limiter = TokenBucketRateLimiter(target_rps)
    stop_event = threading.Event()
    headers = _auth_headers(token)
    req_params = dict(params)
    req_params.setdefault("page", "1")
    req_params.setdefault("page_size", str(page_size))

    mongo_lock = threading.Lock()
    mongo_sink = MongoSink(mongo_settings, job_id=job_id, source_name=source_name)
    if save_data and sink == "mongo":
        mongo_sink.connect()

    t0 = time.monotonic()
    deadline = t0 + duration_sec
    page_counter = 0

    def _worker() -> None:
        nonlocal page_counter
        with httpx.Client(timeout=timeout_sec) as client:
            while not stop_event.is_set() and time.monotonic() < deadline:
                if not limiter.acquire(stop_event):
                    break
                if time.monotonic() >= deadline:
                    break
                req_start = time.monotonic()
                offset_sec = req_start - t0
                try:
                    resp = client.get(clean_url, params=req_params, headers=headers)
                    lat_ms = (time.monotonic() - req_start) * 1000.0
                    raw = resp.content
                    if resp.status_code == 200:
                        payload = resp.json()
                        data = payload.get("data") if isinstance(payload, dict) else []
                        rec_count = len(data) if isinstance(data, list) else 0
                        collector.record(
                            ts_offset_sec=offset_sec,
                            status_code=200,
                            latency_ms=lat_ms,
                            records=rec_count,
                            bytes_received=len(raw),
                        )
                        if save_data and sink == "mongo":
                            with mongo_lock:
                                page_counter += 1
                                mongo_sink.write_page(
                                    page_index=page_counter,
                                    request_url=str(resp.url),
                                    payload=payload,
                                )
                    else:
                        collector.record(
                            ts_offset_sec=offset_sec,
                            status_code=resp.status_code,
                            latency_ms=lat_ms,
                            bytes_received=len(raw),
                            error=f"HTTP {resp.status_code}",
                        )
                except Exception as exc:
                    lat_ms = (time.monotonic() - req_start) * 1000.0
                    collector.record(
                        ts_offset_sec=offset_sec,
                        status_code=0,
                        latency_ms=lat_ms,
                        error=type(exc).__name__,
                    )

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_worker) for _ in range(workers)]
            remaining = max(0.0, deadline - time.monotonic())
            time.sleep(remaining)
            stop_event.set()
            for fut in as_completed(futs):
                fut.result()
    finally:
        mongo_sink.close()

    actual_duration = time.monotonic() - t0
    job_config = {
        "job_id": job_id,
        "job_type": "benchmark",
        "source_name": source_name,
        "url": clean_url,
        "params": req_params,
        "duration_sec": duration_sec,
        "workers": workers,
        "target_rps": target_rps,
        "save_data": save_data,
        "sink": sink if save_data else "none",
        "mongo": mongo_settings.sanitized_dict(),
    }
    summary, timeseries, errors = collector.finalize(
        duration_sec=actual_duration,
        extra={
            "source_name": source_name,
            "workers": workers,
            "save_data": save_data,
            "mongo_sink": mongo_sink.summary(),
        },
    )
    artifacts = write_job_artifacts(
        output_dir, job_config=job_config, summary=summary, timeseries=timeseries, errors=errors
    )
    summary["artifacts"] = artifacts
    return summary


def run_http_batch_job(
    *,
    job_id: str,
    url: str,
    token: str | None,
    save_data: bool,
    save_path: Path | None,
    expected_sha256: str | None,
    timeout_sec: float,
    output_dir: Path,
) -> dict[str, Any]:
    """Stream-download a batch file over HTTP with SHA-256 verification and speed telemetry."""
    clean_url = validate_url(url)
    collector = MetricsCollector(job_id=job_id, job_type="batch")
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    t0 = time.monotonic()
    hasher = hashlib.sha256()
    total_bytes = 0
    header_sha256: str | None = None
    status_code = 0
    error_msg: str | None = None

    dest_file: Path | None = None
    if save_data:
        dest_file = save_path or (output_dir / "downloaded_batch.bin")
        dest_file.parent.mkdir(parents=True, exist_ok=True)

    try:
        with httpx.Client(timeout=timeout_sec) as client:
            with client.stream("GET", clean_url, headers=headers) as resp:
                status_code = resp.status_code
                header_sha256 = resp.headers.get("X-Content-SHA256")
                if status_code != 200:
                    error_msg = f"HTTP {status_code}"
                else:
                    fh = dest_file.open("wb") if dest_file else None
                    try:
                        for chunk in resp.iter_bytes(chunk_size=65536):
                            if not chunk:
                                continue
                            hasher.update(chunk)
                            if fh is not None:
                                fh.write(chunk)
                            total_bytes += len(chunk)
                    finally:
                        if fh is not None:
                            fh.close()
    except Exception as exc:
        error_msg = type(exc).__name__

    duration = time.monotonic() - t0
    computed_sha256 = hasher.hexdigest() if status_code == 200 and error_msg is None else None
    target_sha = expected_sha256 or header_sha256
    sha_verified: bool | None = None
    if target_sha and computed_sha256:
        sha_verified = computed_sha256.lower() == target_sha.lower()
        if not sha_verified:
            error_msg = "SHA256_MISMATCH"

    collector.record(
        ts_offset_sec=0.0,
        status_code=status_code,
        latency_ms=duration * 1000.0,
        bytes_received=total_bytes,
        error=error_msg,
    )

    job_config = {
        "job_id": job_id,
        "job_type": "batch",
        "url": clean_url,
        "save_data": save_data,
        "save_path": str(dest_file) if dest_file else None,
    }
    summary, timeseries, errors = collector.finalize(
        duration_sec=duration,
        extra={
            "save_data": save_data,
            "saved_path": str(dest_file) if dest_file and error_msg is None else None,
            "sha256": computed_sha256,
            "expected_sha256": target_sha,
            "sha256_verified": sha_verified,
        },
    )
    artifacts = write_job_artifacts(
        output_dir, job_config=job_config, summary=summary, timeseries=timeseries, errors=errors
    )
    summary["artifacts"] = artifacts
    return summary


def _make_s3_client(
    *,
    endpoint_url: str,
    access_key: str,
    secret_key: str,
    region: str = "us-east-1",
) -> Any:
    return boto3.client(
        "s3",
        endpoint_url=validate_url(endpoint_url),
        region_name=region,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=BotoConfig(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=120,
            retries={"max_attempts": 2, "mode": "standard"},
        ),
    )


def run_s3_job(
    *,
    job_id: str,
    action: str,
    endpoint_url: str,
    bucket: str,
    key: str | None,
    prefix: str | None,
    local_file: Path | None,
    save_data: bool,
    expected_sha256: str | None,
    access_key_env: str,
    secret_key_env: str,
    region: str,
    output_dir: Path,
) -> dict[str, Any]:
    """Direct S3/RustFS adapter supporting init-bucket, list, upload (multipart), and streaming download."""
    access_key = os.environ.get(access_key_env, "")
    secret_key = os.environ.get(secret_key_env, "")
    if not access_key or not secret_key:
        raise ValueError(f"Missing S3 credentials in env vars {access_key_env} / {secret_key_env}")

    s3 = _make_s3_client(endpoint_url=endpoint_url, access_key=access_key, secret_key=secret_key, region=region)
    collector = MetricsCollector(job_id=job_id, job_type=f"s3_{action}")
    t0 = time.monotonic()
    extra: dict[str, Any] = {"action": action, "endpoint_url": endpoint_url, "bucket": bucket}

    if action == "init-bucket":
        try:
            s3.head_bucket(Bucket=bucket)
            extra["bucket_status"] = "already_exists"
        except Exception:
            s3.create_bucket(Bucket=bucket)
            extra["bucket_status"] = "created"
        collector.record(ts_offset_sec=0.0, status_code=200, latency_ms=(time.monotonic() - t0) * 1000.0)

    elif action == "list":
        objs: list[dict[str, Any]] = []
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix or ""):
            for obj in page.get("Contents", []):
                objs.append(
                    {
                        "key": obj["Key"],
                        "size": obj["Size"],
                        "etag": str(obj.get("ETag", "")).strip('"'),
                    }
                )
        extra["prefix"] = prefix or ""
        extra["object_count"] = len(objs)
        extra["objects"] = objs[:100]
        collector.record(
            ts_offset_sec=0.0,
            status_code=200,
            latency_ms=(time.monotonic() - t0) * 1000.0,
            records=len(objs),
        )

    elif action == "upload":
        if not key or not local_file or not local_file.is_file():
            raise ValueError("s3 upload requires --key and an existing --file")
        # Compute SHA-256 while reading and use multipart transfer for large files
        hasher = hashlib.sha256()
        total_bytes = 0
        with local_file.open("rb") as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
                total_bytes += len(chunk)
        sha256_hex = hasher.hexdigest()
        transfer_cfg = TransferConfig(
            multipart_threshold=8 * 1024 * 1024,
            multipart_chunksize=8 * 1024 * 1024,
            max_concurrency=4,
        )
        s3.upload_file(
            str(local_file),
            bucket,
            key,
            ExtraArgs={"Metadata": {"sha256": sha256_hex}},
            Config=transfer_cfg,
        )
        extra.update({"key": key, "file": str(local_file), "bytes_uploaded": total_bytes, "sha256": sha256_hex})
        collector.record(
            ts_offset_sec=0.0,
            status_code=200,
            latency_ms=(time.monotonic() - t0) * 1000.0,
            bytes_received=total_bytes,
        )

    elif action == "download":
        if not key:
            raise ValueError("s3 download requires --key")
        obj = s3.get_object(Bucket=bucket, Key=key)
        meta_sha = (obj.get("Metadata") or {}).get("sha256")
        dest_file: Path | None = None
        if save_data:
            dest_file = local_file or (output_dir / Path(key).name)
            dest_file.parent.mkdir(parents=True, exist_ok=True)

        body = obj["Body"]
        hasher = hashlib.sha256()
        total_bytes = 0
        fh = dest_file.open("wb") if dest_file else None
        try:
            while True:
                chunk = body.read(256 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
                if fh is not None:
                    fh.write(chunk)
                total_bytes += len(chunk)
        finally:
            body.close()
            if fh is not None:
                fh.close()

        computed_sha = hasher.hexdigest()
        target_sha = expected_sha256 or meta_sha
        sha_ok = (computed_sha.lower() == target_sha.lower()) if target_sha else None
        err = "SHA256_MISMATCH" if sha_ok is False else None
        extra.update(
            {
                "key": key,
                "save_data": save_data,
                "saved_path": str(dest_file) if dest_file else None,
                "sha256": computed_sha,
                "expected_sha256": target_sha,
                "sha256_verified": sha_ok,
            }
        )
        collector.record(
            ts_offset_sec=0.0,
            status_code=200 if err is None else 500,
            latency_ms=(time.monotonic() - t0) * 1000.0,
            bytes_received=total_bytes,
            error=err,
        )
    else:
        raise ValueError(f"Unsupported S3 action: {action!r}")

    duration = time.monotonic() - t0
    job_config = {
        "job_id": job_id,
        "job_type": f"s3_{action}",
        "endpoint_url": endpoint_url,
        "bucket": bucket,
        "key": key,
        "prefix": prefix,
        "save_data": save_data,
    }
    summary, timeseries, errors = collector.finalize(duration_sec=duration, extra=extra)
    artifacts = write_job_artifacts(
        output_dir, job_config=job_config, summary=summary, timeseries=timeseries, errors=errors
    )
    summary["artifacts"] = artifacts
    return summary


def run_health_job(
    *,
    urls: list[str],
    timeout_sec: float = 5.0,
) -> dict[str, Any]:
    """Probe target HTTP health URLs and return structured status."""
    results: list[dict[str, Any]] = []
    all_ok = True
    with httpx.Client(timeout=timeout_sec) as client:
        for raw_url in urls:
            clean = validate_url(raw_url)
            t0 = time.monotonic()
            try:
                resp = client.get(clean)
                lat = round((time.monotonic() - t0) * 1000.0, 2)
                ok = resp.status_code == 200
                if not ok:
                    all_ok = False
                results.append({"url": clean, "status_code": resp.status_code, "healthy": ok, "latency_ms": lat})
            except Exception as exc:
                all_ok = False
                results.append(
                    {
                        "url": clean,
                        "status_code": 0,
                        "healthy": False,
                        "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
                        "error": type(exc).__name__,
                    }
                )
    return {"healthy": all_ok, "checks": results}
