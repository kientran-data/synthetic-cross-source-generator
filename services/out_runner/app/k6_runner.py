"""Wrapper invoking bundled pinned Grafana k6 binary and generating standalone HTML reports."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any
from urllib.parse import urlencode

from app.config import validate_url
from app.reporting import write_job_artifacts

DEFAULT_K6_SCRIPT = Path(__file__).resolve().parent.parent / "performance" / "query_benchmark.js"


def run_k6_job(
    *,
    job_id: str,
    url: str,
    token: str | None,
    params: dict[str, str],
    vus: int,
    duration: str,
    target_rps: float | None,
    output_dir: Path,
    script_path: Path | None = None,
) -> dict[str, Any]:
    """Execute pinned k6 binary with finite duration and convert output to summary + report.html."""
    clean_url = validate_url(url)
    k6_bin = shutil.which("k6")
    if not k6_bin:
        raise RuntimeError("k6 binary not found in PATH")

    script = script_path or DEFAULT_K6_SCRIPT
    if not script.is_file():
        raise FileNotFoundError(f"k6 script not found: {script}")

    output_dir.mkdir(parents=True, exist_ok=True)
    k6_summary_path = output_dir / "k6_summary.json"
    full_url = f"{clean_url}?{urlencode(params)}" if params else clean_url

    env = os.environ.copy()
    env["TARGET_URL"] = full_url
    env["TARGET_VUS"] = str(vus)
    env["TARGET_DURATION"] = duration
    if target_rps and target_rps > 0:
        env["TARGET_RPS"] = str(target_rps)
    else:
        env.pop("TARGET_RPS", None)
    if token:
        env["TARGET_BEARER_TOKEN"] = token
    else:
        env.pop("TARGET_BEARER_TOKEN", None)

    cmd = [k6_bin, "run", "--summary-export", str(k6_summary_path), str(script)]
    started_at = datetime.now(timezone.utc)
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
    finished_at = datetime.now(timezone.utc)

    # Write sanitized execution log (never write env or tokens)
    (output_dir / "execution.log").write_text(
        f"exit_code={proc.returncode}\n--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}\n",
        encoding="utf-8",
    )

    k6_raw: dict[str, Any] = {}
    if k6_summary_path.is_file():
        k6_raw = json.loads(k6_summary_path.read_text(encoding="utf-8"))

    metrics = k6_raw.get("metrics", {})
    req_metric = metrics.get("http_reqs", {})
    dur_metric = metrics.get("http_req_duration", {})
    fail_metric = metrics.get("http_req_failed", {})
    bytes_metric = metrics.get("data_received", {})

    total_reqs = int(req_metric.get("count", 0))
    actual_rps = round(float(req_metric.get("rate", 0.0)), 3)
    fail_rate = float(fail_metric.get("value", 0.0))
    failed_reqs = int(fail_metric.get("passes", 0))
    total_bytes = int(bytes_metric.get("count", 0))
    elapsed = max((finished_at - started_at).total_seconds(), 0.001)

    summary = {
        "job_id": job_id,
        "job_type": "k6",
        "k6_exit_code": proc.returncode,
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "duration_sec": round(elapsed, 3),
        "target_rps": target_rps,
        "vus": vus,
        "k6_duration": duration,
        "total_requests": total_reqs,
        "succeeded_requests": max(0, total_reqs - failed_reqs),
        "failed_requests": failed_reqs,
        "error_rate_pct": round(fail_rate * 100.0, 4),
        "actual_rps": actual_rps,
        "total_records": 0,
        "records_per_sec": 0.0,
        "total_bytes": total_bytes,
        "bytes_per_sec": round(total_bytes / elapsed, 2),
        "mb_per_sec": round((total_bytes / (1024 * 1024)) / elapsed, 4),
        "latency_ms": {
            "min": round(float(dur_metric.get("min", 0.0)), 3),
            "avg": round(float(dur_metric.get("avg", 0.0)), 3),
            "p50": round(float(dur_metric.get("med", 0.0)), 3),
            "p95": round(float(dur_metric.get("p(95)", 0.0)), 3),
            "p99": round(float(dur_metric.get("p(99)", dur_metric.get("max", 0.0))), 3),
            "max": round(float(dur_metric.get("max", 0.0)), 3),
        },
        "status_counts": {},
    }

    # Build a synthetic uniform timeseries from k6 summary so offline HTML charts render cleanly
    n_secs = max(1, int(round(elapsed)))
    timeseries = [
        {
            "second": sec,
            "requests": round(actual_rps, 2),
            "errors": round(actual_rps * fail_rate, 3),
            "error_rate_pct": round(fail_rate * 100.0, 2),
            "avg_latency_ms": summary["latency_ms"]["avg"],
            "p95_latency_ms": summary["latency_ms"]["p95"],
            "records": 0,
            "bytes": int(total_bytes / n_secs),
            "mb_per_sec": summary["mb_per_sec"],
        }
        for sec in range(n_secs)
    ]

    job_config = {
        "job_id": job_id,
        "job_type": "k6",
        "url": clean_url,
        "params": params,
        "vus": vus,
        "duration": duration,
        "target_rps": target_rps,
    }
    artifacts = write_job_artifacts(
        output_dir, job_config=job_config, summary=summary, timeseries=timeseries, errors=[]
    )
    artifacts["k6_summary"] = str(k6_summary_path)
    summary["artifacts"] = artifacts
    return summary
