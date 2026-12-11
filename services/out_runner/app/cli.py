"""CLI entry point for Generic OUT Job Runner (docker exec friendly)."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import sys
from typing import Sequence

from app.adapters import (
    run_benchmark_job,
    run_health_job,
    run_http_batch_job,
    run_query_job,
    run_s3_job,
)
from app.config import (
    MongoSettings,
    generate_job_id,
    parse_bool_flag,
    parse_kv_params,
    resolve_output_dir,
    resolve_token_from_env,
)
from app.k6_runner import run_k6_job
from app.reporting import render_report_from_dir


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _add_sink_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--save-data", default="false", help="Persist retrieved data (true/false, default: false)")
    parser.add_argument("--sink", choices=["none", "mongo", "file"], default="none", help="Sink when --save-data=true")
    parser.add_argument("--mongo-uri-env", default="MONGO_URI", help="Env var holding MongoDB URI")
    parser.add_argument("--mongo-db", default=None, help="MongoDB database name override")
    parser.add_argument("--mongo-collection", default=None, help="MongoDB collection name override")
    parser.add_argument("--mongo-mode", choices=["record", "response"], default="record", help="MongoDB write mode")
    parser.add_argument("--mongo-batch-size", type=int, default=500, help="MongoDB bulk insert batch size")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="out-runner",
        description="Synthetic Cross-Source Data Platform V2 — Generic OUT Job Runner",
    )
    parser.add_argument("--log-level", default="INFO", help="Logging level (default: INFO)")
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. query
    p_query = sub.add_parser("query", help="Run paginated Query API retrieval job")
    p_query.add_argument("--url", required=True, help="Target Query API URL")
    p_query.add_argument("--source-name", default="generic_query", help="Logical source name for reports/MongoDB")
    p_query.add_argument("--token-env", default=None, help="Env var name containing Bearer Token")
    p_query.add_argument("--param", action="append", default=[], help="Query filter KEY=VALUE (repeatable)")
    p_query.add_argument("--pagination", choices=["offset", "cursor", "none"], default="offset")
    p_query.add_argument("--page-size", type=int, default=100)
    p_query.add_argument("--max-pages", type=int, default=None)
    p_query.add_argument("--target-rps", type=float, default=None, help="Target throughput in requests/sec")
    p_query.add_argument("--timeout", type=float, default=30.0)
    p_query.add_argument("--job-id", default=None)
    p_query.add_argument("--output-dir", default=None)
    _add_sink_args(p_query)

    # 2. benchmark (Python multi-worker)
    p_bench = sub.add_parser("benchmark", help="Run multi-worker HTTP load benchmark with target RPS")
    p_bench.add_argument("--url", required=True, help="Target Query API URL")
    p_bench.add_argument("--source-name", default="benchmark_target")
    p_bench.add_argument("--token-env", default=None, help="Env var name containing Bearer Token")
    p_bench.add_argument("--param", action="append", default=[], help="Query filter KEY=VALUE (repeatable)")
    p_bench.add_argument("--page-size", type=int, default=50)
    p_bench.add_argument("--duration", type=float, default=15.0, help="Benchmark duration in seconds")
    p_bench.add_argument("--workers", type=int, default=4, help="Concurrent worker threads")
    p_bench.add_argument("--target-rps", type=float, default=None, help="Target throughput in req/sec")
    p_bench.add_argument("--timeout", type=float, default=30.0)
    p_bench.add_argument("--job-id", default=None)
    p_bench.add_argument("--output-dir", default=None)
    _add_sink_args(p_bench)

    # 3. k6 (bundled Grafana k6 benchmark)
    p_k6 = sub.add_parser("k6", help="Run bundled Grafana k6 benchmark and build offline HTML report")
    p_k6.add_argument("--url", required=True, help="Target Query API URL")
    p_k6.add_argument("--token-env", default=None, help="Env var name containing Bearer Token")
    p_k6.add_argument("--param", action="append", default=[], help="Query filter KEY=VALUE (repeatable)")
    p_k6.add_argument("--vus", type=int, default=4)
    p_k6.add_argument("--duration", default="10s", help="k6 finite duration (e.g., 10s, 1m)")
    p_k6.add_argument("--target-rps", type=float, default=None)
    p_k6.add_argument("--script", default=None, help="Optional custom k6 script path")
    p_k6.add_argument("--job-id", default=None)
    p_k6.add_argument("--output-dir", default=None)

    # 4. batch (HTTP streaming download)
    p_batch = sub.add_parser("batch", help="Download a batch payload via HTTP streaming with SHA-256 check")
    p_batch.add_argument("--url", required=True, help="Batch download URL")
    p_batch.add_argument("--token-env", default=None, help="Env var name containing Bearer Token")
    p_batch.add_argument("--save-data", default="true", help="Save downloaded file to disk (true/false)")
    p_batch.add_argument("--save-path", default=None, help="Destination path when --save-data=true")
    p_batch.add_argument("--expected-sha256", default=None)
    p_batch.add_argument("--timeout", type=float, default=300.0)
    p_batch.add_argument("--job-id", default=None)
    p_batch.add_argument("--output-dir", default=None)

    # 5. s3 (Direct RustFS / S3 adapter)
    p_s3 = sub.add_parser("s3", help="Direct S3/RustFS operations (init-bucket, list, upload, download)")
    p_s3.add_argument("--action", choices=["init-bucket", "list", "upload", "download"], required=True)
    p_s3.add_argument("--endpoint-url", required=True, help="S3/RustFS endpoint URL (e.g., http://rustfs:9000)")
    p_s3.add_argument("--bucket", required=True)
    p_s3.add_argument("--key", default=None)
    p_s3.add_argument("--prefix", default=None)
    p_s3.add_argument("--file", default=None, help="Local file path (source for upload, destination for download)")
    p_s3.add_argument("--save-data", default="true", help="Write downloaded bytes to disk (true/false)")
    p_s3.add_argument("--expected-sha256", default=None)
    p_s3.add_argument("--access-key-env", default="S3_ACCESS_KEY")
    p_s3.add_argument("--secret-key-env", default="S3_SECRET_KEY")
    p_s3.add_argument("--region", default="us-east-1")
    p_s3.add_argument("--job-id", default=None)
    p_s3.add_argument("--output-dir", default=None)

    # 6. report (regenerate offline HTML from existing report folder)
    p_rep = sub.add_parser("report", help="Generate/regenerate standalone offline report.html from a job directory")
    p_rep.add_argument("--dir", required=True, help="Path to job report directory containing summary.json")

    # 7. health
    p_health = sub.add_parser("health", help="Probe target HTTP health endpoints")
    p_health.add_argument("--url", action="append", required=True, help="Health URL to check (repeatable)")
    p_health.add_argument("--timeout", type=float, default=5.0)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.log_level)

    try:
        if args.command == "query":
            job_id = args.job_id or generate_job_id("query")
            save_data = parse_bool_flag(args.save_data)
            sink = args.sink if save_data else "none"
            if save_data and sink == "none":
                sink = "file"
            mongo_settings = MongoSettings.from_args(
                save_data=save_data,
                sink=sink,
                mongo_uri_env=args.mongo_uri_env,
                mongo_db=args.mongo_db,
                mongo_collection=args.mongo_collection,
                mongo_mode=args.mongo_mode,
                mongo_batch_size=args.mongo_batch_size,
            )
            summary = run_query_job(
                job_id=job_id,
                source_name=args.source_name,
                url=args.url,
                token=resolve_token_from_env(args.token_env),
                params=parse_kv_params(args.param),
                pagination=args.pagination,
                page_size=args.page_size,
                max_pages=args.max_pages,
                target_rps=args.target_rps,
                timeout_sec=args.timeout,
                save_data=save_data,
                sink=sink,
                mongo_settings=mongo_settings,
                output_dir=resolve_output_dir(args.output_dir, job_id),
            )
            print(json.dumps(summary, indent=2, ensure_ascii=False))
            return 0 if summary["failed_requests"] == 0 else 1

        if args.command == "benchmark":
            job_id = args.job_id or generate_job_id("bench")
            save_data = parse_bool_flag(args.save_data)
            sink = args.sink if save_data else "none"
            mongo_settings = MongoSettings.from_args(
                save_data=save_data,
                sink=sink,
                mongo_uri_env=args.mongo_uri_env,
                mongo_db=args.mongo_db,
                mongo_collection=args.mongo_collection,
                mongo_mode=args.mongo_mode,
                mongo_batch_size=args.mongo_batch_size,
            )
            summary = run_benchmark_job(
                job_id=job_id,
                source_name=args.source_name,
                url=args.url,
                token=resolve_token_from_env(args.token_env),
                params=parse_kv_params(args.param),
                page_size=args.page_size,
                duration_sec=args.duration,
                workers=args.workers,
                target_rps=args.target_rps,
                timeout_sec=args.timeout,
                save_data=save_data,
                sink=sink,
                mongo_settings=mongo_settings,
                output_dir=resolve_output_dir(args.output_dir, job_id),
            )
            print(json.dumps(summary, indent=2, ensure_ascii=False))
            return 0 if summary["failed_requests"] == 0 else 1

        if args.command == "k6":
            job_id = args.job_id or generate_job_id("k6")
            summary = run_k6_job(
                job_id=job_id,
                url=args.url,
                token=resolve_token_from_env(args.token_env),
                params=parse_kv_params(args.param),
                vus=args.vus,
                duration=args.duration,
                target_rps=args.target_rps,
                output_dir=resolve_output_dir(args.output_dir, job_id),
                script_path=Path(args.script) if args.script else None,
            )
            print(json.dumps(summary, indent=2, ensure_ascii=False))
            return 0 if summary.get("k6_exit_code", 1) == 0 else 1

        if args.command == "batch":
            job_id = args.job_id or generate_job_id("batch")
            save_data = parse_bool_flag(args.save_data)
            summary = run_http_batch_job(
                job_id=job_id,
                url=args.url,
                token=resolve_token_from_env(args.token_env),
                save_data=save_data,
                save_path=Path(args.save_path) if args.save_path else None,
                expected_sha256=args.expected_sha256,
                timeout_sec=args.timeout,
                output_dir=resolve_output_dir(args.output_dir, job_id),
            )
            print(json.dumps(summary, indent=2, ensure_ascii=False))
            return 0 if summary["failed_requests"] == 0 else 1

        if args.command == "s3":
            job_id = args.job_id or generate_job_id(f"s3_{args.action}")
            save_data = parse_bool_flag(args.save_data)
            summary = run_s3_job(
                job_id=job_id,
                action=args.action,
                endpoint_url=args.endpoint_url,
                bucket=args.bucket,
                key=args.key,
                prefix=args.prefix,
                local_file=Path(args.file) if args.file else None,
                save_data=save_data,
                expected_sha256=args.expected_sha256,
                access_key_env=args.access_key_env,
                secret_key_env=args.secret_key_env,
                region=args.region,
                output_dir=resolve_output_dir(args.output_dir, job_id),
            )
            print(json.dumps(summary, indent=2, ensure_ascii=False))
            return 0 if summary["failed_requests"] == 0 else 1

        if args.command == "report":
            html_path = render_report_from_dir(Path(args.dir))
            print(json.dumps({"status": "ok", "report_html": str(html_path)}, indent=2))
            return 0

        if args.command == "health":
            res = run_health_job(urls=args.url, timeout_sec=args.timeout)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0 if res["healthy"] else 1

        parser.error(f"Unknown command: {args.command}")
        return 2
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, indent=2), file=sys.stderr)
        return 1
