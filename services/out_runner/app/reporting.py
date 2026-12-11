"""Metrics aggregation, JSON/CSV/JSONL output, and standalone offline HTML SVG report generator."""

from __future__ import annotations

from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import html
import json
import math
from pathlib import Path
import threading
from typing import Any


@dataclass(frozen=True)
class RequestSample:
    ts_offset_sec: float
    status_code: int
    latency_ms: float
    records: int
    bytes_received: int
    error: str | None = None


def percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 3)
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(sorted_vals[int(k)], 3)
    val = sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)
    return round(val, 3)


class MetricsCollector:
    """Thread-safe collector for request samples and error events."""

    def __init__(self, *, job_id: str, job_type: str, target_rps: float | None = None) -> None:
        self.job_id = job_id
        self.job_type = job_type
        self.target_rps = target_rps
        self.started_at = datetime.now(timezone.utc)
        self._lock = threading.Lock()
        self._samples: list[RequestSample] = []
        self._errors: list[dict[str, Any]] = []

    def record(
        self,
        *,
        ts_offset_sec: float,
        status_code: int,
        latency_ms: float,
        records: int = 0,
        bytes_received: int = 0,
        error: str | None = None,
    ) -> None:
        sample = RequestSample(
            ts_offset_sec=max(0.0, ts_offset_sec),
            status_code=status_code,
            latency_ms=max(0.0, latency_ms),
            records=max(0, records),
            bytes_received=max(0, bytes_received),
            error=error,
        )
        with self._lock:
            self._samples.append(sample)
            if error is not None or status_code >= 400 or status_code == 0:
                self._errors.append(
                    {
                        "ts_offset_sec": round(sample.ts_offset_sec, 3),
                        "status_code": status_code,
                        "latency_ms": round(sample.latency_ms, 3),
                        "error": error or f"HTTP {status_code}",
                    }
                )

    def finalize(
        self,
        *,
        duration_sec: float,
        extra: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        """Compute summary dict, per-second time-series rows, and error list."""
        finished_at = datetime.now(timezone.utc)
        dur = max(duration_sec, 0.001)

        with self._lock:
            samples = list(self._samples)
            errors = list(self._errors)

        total = len(samples)
        failed = sum(1 for s in samples if s.error is not None or s.status_code >= 400 or s.status_code == 0)
        succeeded = total - failed
        total_records = sum(s.records for s in samples)
        total_bytes = sum(s.bytes_received for s in samples)
        latencies = sorted(s.latency_ms for s in samples)
        status_counts = Counter(str(s.status_code) for s in samples)

        # Build 1-second buckets for charts
        buckets: dict[int, list[RequestSample]] = defaultdict(list)
        for s in samples:
            buckets[int(s.ts_offset_sec)].append(s)
        max_sec = max(buckets.keys(), default=0)
        timeseries: list[dict[str, Any]] = []
        for sec in range(0, max_sec + 1):
            b = buckets.get(sec, [])
            b_lat = sorted(x.latency_ms for x in b)
            b_err = sum(1 for x in b if x.error is not None or x.status_code >= 400 or x.status_code == 0)
            b_bytes = sum(x.bytes_received for x in b)
            b_recs = sum(x.records for x in b)
            timeseries.append(
                {
                    "second": sec,
                    "requests": len(b),
                    "errors": b_err,
                    "error_rate_pct": round((b_err / len(b) * 100.0) if b else 0.0, 2),
                    "avg_latency_ms": round((sum(b_lat) / len(b_lat)) if b_lat else 0.0, 3),
                    "p95_latency_ms": percentile(b_lat, 95.0) if b_lat else 0.0,
                    "records": b_recs,
                    "bytes": b_bytes,
                    "mb_per_sec": round(b_bytes / (1024 * 1024), 4),
                }
            )

        summary: dict[str, Any] = {
            "job_id": self.job_id,
            "job_type": self.job_type,
            "started_at": self.started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "duration_sec": round(dur, 3),
            "target_rps": self.target_rps,
            "total_requests": total,
            "succeeded_requests": succeeded,
            "failed_requests": failed,
            "error_rate_pct": round((failed / total * 100.0) if total else 0.0, 4),
            "actual_rps": round(total / dur, 3),
            "total_records": total_records,
            "records_per_sec": round(total_records / dur, 3),
            "total_bytes": total_bytes,
            "bytes_per_sec": round(total_bytes / dur, 2),
            "mb_per_sec": round((total_bytes / (1024 * 1024)) / dur, 4),
            "latency_ms": {
                "min": round(latencies[0], 3) if latencies else 0.0,
                "avg": round(sum(latencies) / len(latencies), 3) if latencies else 0.0,
                "p50": percentile(latencies, 50.0),
                "p95": percentile(latencies, 95.0),
                "p99": percentile(latencies, 99.0),
                "max": round(latencies[-1], 3) if latencies else 0.0,
            },
            "status_counts": dict(status_counts),
        }
        if extra:
            summary.update(extra)
        return summary, timeseries, errors


def write_job_artifacts(
    output_dir: Path,
    *,
    job_config: dict[str, Any],
    summary: dict[str, Any],
    timeseries: list[dict[str, Any]],
    errors: list[dict[str, Any]],
) -> dict[str, str]:
    """Write job_config.json, summary.json, metrics.csv, errors.jsonl, and standalone report.html."""
    output_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = output_dir / "job_config.json"
    sum_path = output_dir / "summary.json"
    csv_path = output_dir / "metrics.csv"
    err_path = output_dir / "errors.jsonl"
    html_path = output_dir / "report.html"

    cfg_path.write_text(json.dumps(job_config, indent=2, ensure_ascii=False), encoding="utf-8")
    sum_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    fieldnames = [
        "second",
        "requests",
        "errors",
        "error_rate_pct",
        "avg_latency_ms",
        "p95_latency_ms",
        "records",
        "bytes",
        "mb_per_sec",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in timeseries:
            writer.writerow(row)

    with err_path.open("w", encoding="utf-8") as f:
        for err in errors:
            f.write(json.dumps(err, ensure_ascii=False) + "\n")

    html_content = build_offline_html_report(job_config=job_config, summary=summary, timeseries=timeseries)
    html_path.write_text(html_content, encoding="utf-8")

    log_path = output_dir / "execution.log"
    if not log_path.exists():
        lat = summary.get("latency_ms", {})
        log_lines = [
            f"job_id={summary.get('job_id')}",
            f"job_type={summary.get('job_type')}",
            f"started_at={summary.get('started_at')}",
            f"finished_at={summary.get('finished_at')}",
            f"duration_sec={summary.get('duration_sec')}",
            f"total_requests={summary.get('total_requests')}",
            f"failed_requests={summary.get('failed_requests')}",
            f"actual_rps={summary.get('actual_rps')}",
            f"total_records={summary.get('total_records')}",
            f"total_bytes={summary.get('total_bytes')}",
            f"latency_ms_p50={lat.get('p50')} p95={lat.get('p95')} p99={lat.get('p99')}",
        ]
        log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    return {
        "job_config": str(cfg_path),
        "summary": str(sum_path),
        "metrics_csv": str(csv_path),
        "errors_jsonl": str(err_path),
        "execution_log": str(log_path),
        "report_html": str(html_path),
    }


def render_report_from_dir(report_dir: Path) -> Path:
    """Regenerate standalone offline report.html from an existing job output directory."""
    sum_path = report_dir / "summary.json"
    cfg_path = report_dir / "job_config.json"
    csv_path = report_dir / "metrics.csv"
    if not sum_path.is_file():
        raise FileNotFoundError(f"summary.json not found in {report_dir}")

    summary = json.loads(sum_path.read_text(encoding="utf-8"))
    job_config = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    timeseries: list[dict[str, Any]] = []
    if csv_path.is_file():
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                timeseries.append(
                    {
                        "second": int(float(row.get("second", 0))),
                        "requests": int(float(row.get("requests", 0))),
                        "errors": int(float(row.get("errors", 0))),
                        "error_rate_pct": float(row.get("error_rate_pct", 0)),
                        "avg_latency_ms": float(row.get("avg_latency_ms", 0)),
                        "p95_latency_ms": float(row.get("p95_latency_ms", 0)),
                        "records": int(float(row.get("records", 0))),
                        "bytes": int(float(row.get("bytes", 0))),
                        "mb_per_sec": float(row.get("mb_per_sec", 0)),
                    }
                )
    html_path = report_dir / "report.html"
    html_path.write_text(
        build_offline_html_report(job_config=job_config, summary=summary, timeseries=timeseries),
        encoding="utf-8",
    )
    return html_path


def _svg_line_chart(
    *,
    title: str,
    x_vals: list[float],
    series: list[tuple[str, str, list[float]]],
    y_unit: str,
    reference_line: tuple[str, float] | None = None,
) -> str:
    w, h = 640, 230
    pad_l, pad_r, pad_t, pad_b = 58, 20, 34, 34
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    all_y = [v for _, _, vals in series for v in vals]
    if reference_line is not None:
        all_y.append(reference_line[1])
    y_max = max(all_y) if all_y else 1.0
    if y_max <= 0:
        y_max = 1.0
    y_max *= 1.12
    x_max = max(x_vals) if x_vals else 1.0
    if x_max <= 0:
        x_max = 1.0

    def sx(x: float) -> float:
        if len(x_vals) <= 1:
            return pad_l + plot_w / 2.0
        return pad_l + (x / x_max) * plot_w

    def sy(y: float) -> float:
        return pad_t + plot_h - (max(0.0, y) / y_max) * plot_h

    lines: list[str] = [
        f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="{html.escape(title)}">',
        f'<rect x="0" y="0" width="{w}" height="{h}" rx="8" fill="#0f172a"/>',
        f'<text x="{pad_l}" y="22" fill="#e2e8f0" font-size="13" font-weight="600">{html.escape(title)}</text>',
    ]
    # Grid lines
    for i in range(5):
        gy = pad_t + (plot_h * i / 4.0)
        gval = y_max * (1.0 - i / 4.0)
        lines.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="#1e293b" stroke-width="1"/>')
        lines.append(
            f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" fill="#94a3b8" font-size="10" text-anchor="end">{gval:.1f}</text>'
        )
    lines.append(f'<text x="{pad_l}" y="{h - 8}" fill="#94a3b8" font-size="10">0s</text>')
    lines.append(
        f'<text x="{w - pad_r}" y="{h - 8}" fill="#94a3b8" font-size="10" text-anchor="end">{x_max:.0f}s ({html.escape(y_unit)})</text>'
    )

    if reference_line is not None:
        ry = sy(reference_line[1])
        lines.append(
            f'<line x1="{pad_l}" y1="{ry:.1f}" x2="{w - pad_r}" y2="{ry:.1f}" '
            f'stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="5,4"/>'
        )
        lines.append(
            f'<text x="{w - pad_r - 4}" y="{ry - 4:.1f}" fill="#f59e0b" font-size="10" text-anchor="end">'
            f'{html.escape(reference_line[0])}: {reference_line[1]:.1f}</text>'
        )

    legend_x = w - pad_r
    for name, color, vals in reversed(series):
        if x_vals and vals:
            pts = " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in zip(x_vals, vals))
            if len(vals) == 1:
                lines.append(f'<circle cx="{sx(x_vals[0]):.1f}" cy="{sy(vals[0]):.1f}" r="4" fill="{color}"/>')
            else:
                lines.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{pts}"/>')
        lines.append(
            f'<text x="{legend_x}" y="22" fill="{color}" font-size="10" text-anchor="end">■ {html.escape(name)}</text>'
        )
        legend_x -= max(85, len(name) * 7 + 20)

    lines.append("</svg>")
    return "\n".join(lines)


def _svg_bar_chart(*, title: str, bars: list[tuple[str, float, str]], unit: str) -> str:
    w, h = 640, 220
    pad_l, pad_r, pad_t, pad_b = 58, 20, 34, 34
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    y_max = max((v for _, v, _ in bars), default=1.0)
    if y_max <= 0:
        y_max = 1.0
    y_max *= 1.18

    lines: list[str] = [
        f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="{html.escape(title)}">',
        f'<rect x="0" y="0" width="{w}" height="{h}" rx="8" fill="#0f172a"/>',
        f'<text x="{pad_l}" y="22" fill="#e2e8f0" font-size="13" font-weight="600">{html.escape(title)}</text>',
    ]
    n = max(len(bars), 1)
    slot = plot_w / n
    bar_w = min(64.0, slot * 0.58)
    for idx, (label, val, color) in enumerate(bars):
        bh = (max(0.0, val) / y_max) * plot_h
        bx = pad_l + idx * slot + (slot - bar_w) / 2.0
        by = pad_t + plot_h - bh
        lines.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="4" fill="{color}"/>')
        lines.append(
            f'<text x="{bx + bar_w / 2:.1f}" y="{by - 6:.1f}" fill="#e2e8f0" font-size="10" text-anchor="middle">'
            f'{val:.2f} {html.escape(unit)}</text>'
        )
        lines.append(
            f'<text x="{bx + bar_w / 2:.1f}" y="{h - 12}" fill="#94a3b8" font-size="11" text-anchor="middle">'
            f'{html.escape(label)}</text>'
        )
    lines.append("</svg>")
    return "\n".join(lines)


def build_offline_html_report(
    *,
    job_config: dict[str, Any],
    summary: dict[str, Any],
    timeseries: list[dict[str, Any]],
) -> str:
    """Render a completely offline standalone HTML report with inline SVG charts."""
    lat = summary.get("latency_ms", {})
    x_vals = [float(r["second"]) for r in timeseries]
    rps_vals = [float(r["requests"]) for r in timeseries]
    avg_lat_vals = [float(r["avg_latency_ms"]) for r in timeseries]
    p95_lat_vals = [float(r["p95_latency_ms"]) for r in timeseries]
    err_rate_vals = [float(r["error_rate_pct"]) for r in timeseries]
    mbps_vals = [float(r["mb_per_sec"]) for r in timeseries]

    target_rps = summary.get("target_rps")
    ref_line = ("Target RPS", float(target_rps)) if target_rps else None

    chart_rps = _svg_line_chart(
        title="Throughput Over Time (Requests/sec)",
        x_vals=x_vals,
        series=[("Actual req/s", "#38bdf8", rps_vals)],
        y_unit="req/s",
        reference_line=ref_line,
    )
    chart_lat = _svg_line_chart(
        title="Latency Over Time (ms)",
        x_vals=x_vals,
        series=[("Avg ms", "#34d399", avg_lat_vals), ("P95 ms", "#f472b6", p95_lat_vals)],
        y_unit="ms",
    )
    chart_pct = _svg_bar_chart(
        title="Latency Distribution (ms)",
        bars=[
            ("Min", float(lat.get("min", 0.0)), "#22c55e"),
            ("Avg", float(lat.get("avg", 0.0)), "#38bdf8"),
            ("P50", float(lat.get("p50", 0.0)), "#818cf8"),
            ("P95", float(lat.get("p95", 0.0)), "#f59e0b"),
            ("P99", float(lat.get("p99", 0.0)), "#fb7185"),
            ("Max", float(lat.get("max", 0.0)), "#ef4444"),
        ],
        unit="ms",
    )
    chart_err = _svg_line_chart(
        title="Error Rate Over Time (%)",
        x_vals=x_vals,
        series=[("Error %", "#ef4444", err_rate_vals)],
        y_unit="%",
    )

    extra_chart = ""
    if summary.get("total_bytes", 0) > 0:
        extra_chart = (
            '<div class="card">'
            + _svg_line_chart(
                title="Download / Transfer Throughput (MB/s)",
                x_vals=x_vals,
                series=[("MB/s", "#a78bfa", mbps_vals)],
                y_unit="MB/s",
            )
            + "</div>"
        )

    cards = [
        ("Job ID", str(summary.get("job_id", ""))),
        ("Job Type", str(summary.get("job_type", ""))),
        ("Duration", f"{summary.get('duration_sec', 0)} s"),
        ("Total Requests", f"{summary.get('total_requests', 0):,}"),
        ("Actual Throughput", f"{summary.get('actual_rps', 0)} req/s"),
        ("Error Rate", f"{summary.get('error_rate_pct', 0)} %"),
        ("Records Fetched", f"{summary.get('total_records', 0):,}"),
        ("Data Transferred", f"{summary.get('total_bytes', 0) / (1024 * 1024):.2f} MiB ({summary.get('mb_per_sec', 0)} MB/s)"),
        ("Latency P50 / P95 / P99", f"{lat.get('p50', 0)} / {lat.get('p95', 0)} / {lat.get('p99', 0)} ms"),
    ]
    kpi_html = "\n".join(
        f'<div class="kpi"><div class="kpi-label">{html.escape(k)}</div><div class="kpi-val">{html.escape(v)}</div></div>'
        for k, v in cards
    )

    pretty_cfg = html.escape(json.dumps(job_config, indent=2, ensure_ascii=False))
    pretty_sum = html.escape(json.dumps(summary, indent=2, ensure_ascii=False))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>OUT Runner Report — {html.escape(str(summary.get('job_id', 'report')))}</title>
  <style>
    body {{ margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: #020617; color: #e2e8f0; }}
    .wrap {{ max-width: 1320px; margin: 0 auto; padding: 24px; }}
    h1 {{ margin: 0 0 6px 0; font-size: 22px; color: #f8fafc; }}
    .sub {{ color: #94a3b8; font-size: 13px; margin-bottom: 20px; }}
    .kpis {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .kpi {{ background: #0f172a; border: 1px solid #1e293b; border-radius: 8px; padding: 12px 14px; }}
    .kpi-label {{ font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.04em; }}
    .kpi-val {{ font-size: 16px; font-weight: 600; color: #f8fafc; margin-top: 4px; word-break: break-word; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(560px, 1fr)); gap: 16px; margin-bottom: 20px; }}
    .card {{ background: #0f172a; border: 1px solid #1e293b; border-radius: 10px; padding: 12px; }}
    .chart {{ width: 100%; height: auto; display: block; }}
    details {{ background: #0f172a; border: 1px solid #1e293b; border-radius: 8px; padding: 12px; margin-bottom: 12px; }}
    summary {{ cursor: pointer; font-weight: 600; color: #38bdf8; }}
    pre {{ overflow-x: auto; font-size: 12px; color: #cbd5e1; margin: 10px 0 0 0; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>Synthetic Data Platform V2 — OUT Runner Performance Report</h1>
    <div class="sub">Offline self-contained report (zero external CDN dependencies). Generated UTC: {html.escape(str(summary.get('finished_at', '')))}</div>
    <div class="kpis">{kpi_html}</div>
    <div class="grid">
      <div class="card">{chart_rps}</div>
      <div class="card">{chart_lat}</div>
      <div class="card">{chart_pct}</div>
      <div class="card">{chart_err}</div>
      {extra_chart}
    </div>
    <details open>
      <summary>Summary JSON</summary>
      <pre>{pretty_sum}</pre>
    </details>
    <details>
      <summary>Sanitized Job Configuration</summary>
      <pre>{pretty_cfg}</pre>
    </details>
  </div>
</body>
</html>
"""
