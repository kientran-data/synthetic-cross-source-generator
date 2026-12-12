# out-runner batch

## Description

Tải file batch dữ liệu (`Telecom` hoặc `Vehicle`) qua HTTP streaming từ Batch API, tự động tính và đối chiếu mã băm SHA-256 (với `--expected-sha256` hoặc header `X-Content-SHA256`), đo tốc độ truyền tải (MB/s) và sinh báo cáo job.

## Command Syntax

```text
out-runner [--log-level LOG_LEVEL] batch
  --url URL
  [--token-env TOKEN_ENV]
  [--save-data {true,false}]
  [--save-path SAVE_PATH]
  [--expected-sha256 EXPECTED_SHA256]
  [--timeout TIMEOUT]
  [--job-id JOB_ID]
  [--output-dir OUTPUT_DIR]
```

## Parameters

| Parameter | Type | Required | Default | Description | Example |
|---|---|---|---|---|---|
| `--url` | string | Yes | — | URL endpoint `/api/v1/batches/{batch_id}/download` | `http://host.docker.internal:8003/api/v1/batches/v2-test-001/download` |
| `--token-env` | string | No | `None` | Tên biến môi trường chứa Bearer Token | `BATCH_API_TOKEN` |
| `--save-data` | boolean | No | `true` | Có ghi file tải về ra đĩa hay chỉ benchmark streaming (`true`/`false`) | `true` |
| `--save-path` | string | No | `/data/reports/<job_id>/downloaded_batch.bin` | Đường dẫn lưu file trong container khi `--save-data true` | `/data/downloads/src_telecom_customers.csv` |
| `--expected-sha256` | string | No | header `X-Content-SHA256` | SHA-256 kỳ vọng (nếu không truyền sẽ tự lấy từ header response) | `c3ca69ba...` |
| `--timeout` | float | No | `300.0` | Timeout download (giây) | `300` |
| `--job-id` | string | No | auto | Mã job | `batch_telecom_dl` |
| `--output-dir` | string | No | `OUT_REPORTS_DIR` | Thư mục gốc lưu report | `/data/reports` |

## Environment Variables

| Variable | Description | Required |
|---|---|---|
| `BATCH_API_TOKEN` (hoặc tên truyền ở `--token-env`) | Bearer Token gọi HTTP Batch API | Khi truyền `--token-env` |
| `OUT_REPORTS_DIR` | Thư mục lưu report mặc định (`/data/reports`) | No |

## Examples

### 1. Download Telecom Batch (Lưu vào `/data/downloads/`)

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner batch \
  --url http://host.docker.internal:8003/api/v1/batches/v2-test-001/download \
  --token-env BATCH_API_TOKEN \
  --save-data true \
  --save-path /data/downloads/src_telecom_customers.csv \
  --job-id batch_telecom_download
```

### 2. Download Vehicle Batch (Chế độ đo tốc độ không ghi đĩa `--save-data false`)

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner batch \
  --url http://host.docker.internal:8004/api/v1/batches/v2-test-001/download \
  --token-env BATCH_API_TOKEN \
  --save-data false \
  --job-id batch_vehicle_benchmark
```

## Output Example

```json
{
  "job_id": "handover_smoke_veh_batch",
  "job_type": "batch",
  "duration_sec": 1.03,
  "total_requests": 1,
  "succeeded_requests": 1,
  "failed_requests": 0,
  "error_rate_pct": 0.0,
  "total_bytes": 31946771,
  "mb_per_sec": 29.5867,
  "status_counts": { "200": 1 },
  "save_data": false,
  "saved_path": null,
  "sha256": "067cb36ea38355f8e2ffcbfc2dddcd47fccb95aa19e37b8bbc884e7d865b8bba",
  "expected_sha256": "067cb36ea38355f8e2ffcbfc2dddcd47fccb95aa19e37b8bbc884e7d865b8bba",
  "sha256_verified": true,
  "artifacts": {
    "job_config": "/data/reports/handover_smoke_veh_batch/job_config.json",
    "summary": "/data/reports/handover_smoke_veh_batch/summary.json",
    "metrics_csv": "/data/reports/handover_smoke_veh_batch/metrics.csv",
    "errors_jsonl": "/data/reports/handover_smoke_veh_batch/errors.jsonl",
    "execution_log": "/data/reports/handover_smoke_veh_batch/execution.log",
    "report_html": "/data/reports/handover_smoke_veh_batch/report.html"
  }
}
```

### Output File Location

- Payload lưu tại đường dẫn `--save-path` (khuyến nghị `/data/downloads/<filename>` thuộc Docker volume `out_downloads_data`).
- Bộ 6 file báo cáo lưu tại `./out_reports/<job_id>/`.
