# out-runner benchmark

## Description

Chạy bài kiểm thử tải đa luồng (multi-worker Python) tới Query API với thời lượng cố định, hỗ trợ điều tiết chính xác tốc độ `--target-rps`, tùy chọn lưu dữ liệu vào MongoDB và sinh báo cáo hiệu năng `report.html`.

## Command Syntax

```text
out-runner [--log-level LOG_LEVEL] benchmark
  --url URL
  [--source-name SOURCE_NAME]
  [--token-env TOKEN_ENV]
  [--param KEY=VALUE ...]
  [--page-size PAGE_SIZE]
  [--duration DURATION]
  [--workers WORKERS]
  [--target-rps TARGET_RPS]
  [--timeout TIMEOUT]
  [--job-id JOB_ID]
  [--output-dir OUTPUT_DIR]
  [--save-data {true,false}]
  [--sink {none,mongo,file}]
  [--mongo-uri-env MONGO_URI_ENV]
  [--mongo-db MONGO_DB]
  [--mongo-collection MONGO_COLLECTION]
  [--mongo-mode {record,response}]
  [--mongo-batch-size MONGO_BATCH_SIZE]
```

## Parameters

| Parameter | Type | Required | Default | Description | Example |
|---|---|---|---|---|---|
| `--url` | string | Yes | — | URL của Query API mục tiêu | `http://host.docker.internal:8001/api/v1/bhxh` |
| `--source-name` | string | No | `benchmark_target` | Tên nguồn dữ liệu | `bhxh` |
| `--token-env` | string | No | `None` | Tên biến môi trường chứa Bearer Token | `BHXH_API_TOKEN` |
| `--param` | string | No | `[]` | Filter `KEY=VALUE` (truyền nhiều lần) | `from_date=2015-01-01` |
| `--page-size` | integer | No | `50` | Số bản ghi mỗi request | `50` |
| `--duration` | float | No | `15.0` | Thời lượng chạy benchmark (giây) | `20` |
| `--workers` | integer | No | `4` | Số worker threads chạy song song | `12` |
| `--target-rps` | float | No | `None` | Mục tiêu requests/giây (bỏ trống để chạy tối đa theo `--workers`) | `100` |
| `--timeout` | float | No | `30.0` | Timeout mỗi request (giây) | `30` |
| `--job-id` | string | No | auto | Mã job | `bench_bhxh_100rps` |
| `--output-dir` | string | No | `OUT_REPORTS_DIR` | Thư mục lưu report | `/data/reports` |
| `--save-data` | boolean | No | `false` | Bật/tắt lưu dữ liệu vào sink | `false` |
| `--sink` | enum | No | `none` | Đích lưu khi `--save-data true` (`mongo`) | `mongo` |
| `--mongo-uri-env` | string | No | `MONGO_URI` | Biến môi trường chứa MongoDB URI | `MONGO_URI` |
| `--mongo-db` | string | No | `MONGO_DB` / `out_sink` | Ghi đè database MongoDB | `out_sink` |
| `--mongo-collection` | string | No | `MONGO_COLLECTION` / `query_records` | Ghi đè collection MongoDB | `bench_records` |
| `--mongo-mode` | enum | No | `record` | `record` hoặc `response` | `record` |
| `--mongo-batch-size` | integer | No | `500` | Kích thước bulk insert (`1` – `5000`) | `500` |

## Environment Variables

| Variable | Description | Required |
|---|---|---|
| `<TOKEN_ENV>` (VD `BHXH_API_TOKEN`, `CAMERA_API_TOKEN`) | Bearer Token gọi API | Khi truyền `--token-env` |
| `OUT_REPORTS_DIR` | Thư mục lưu report mặc định (`/data/reports`) | No |
| `MONGO_URI` | MongoDB connection string | Khi `--save-data true --sink mongo` |

## Examples

### 1. Target Throughput Benchmark (100 RPS, 12 workers, 20s, không lưu dữ liệu)

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner benchmark \
  --url http://host.docker.internal:8001/api/v1/bhxh \
  --source-name bhxh \
  --token-env BHXH_API_TOKEN \
  --param from_date=2015-01-01 \
  --param to_date=2026-12-31 \
  --page-size 50 \
  --workers 12 \
  --target-rps 100 \
  --duration 20 \
  --save-data false \
  --job-id bench_bhxh_100rps
```

### 2. Benchmark có ghi MongoDB (`--save-data true --sink mongo`)

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner benchmark \
  --url http://host.docker.internal:8001/api/v1/bhxh \
  --source-name bhxh \
  --token-env BHXH_API_TOKEN \
  --param from_date=2015-01-01 \
  --page-size 50 \
  --workers 4 \
  --duration 15 \
  --save-data true \
  --sink mongo \
  --mongo-mode record \
  --mongo-collection bench_bhxh_records \
  --job-id bench_bhxh_mongo
```

## Output Example

```json
{
  "job_id": "p11_throughput_bhxh_100rps",
  "job_type": "benchmark",
  "duration_sec": 20.008,
  "target_rps": 100.0,
  "total_requests": 1994,
  "succeeded_requests": 1994,
  "failed_requests": 0,
  "error_rate_pct": 0.0,
  "actual_rps": 99.66,
  "total_records": 99700,
  "records_per_sec": 4982.992,
  "total_bytes": 118644994,
  "mb_per_sec": 5.6552,
  "latency_ms": {
    "min": 9.383,
    "avg": 13.906,
    "p50": 10.824,
    "p95": 27.494,
    "p99": 57.29,
    "max": 89.435
  },
  "status_counts": { "200": 1994 },
  "source_name": "bhxh",
  "workers": 12,
  "save_data": false
}
```

### Generated Files (`./out_reports/<job_id>/`)

- `report.html` — Dashboard hiệu năng offline (biểu đồ Target vs Actual RPS, Latency P50/P95/P99, Error Rate, Transfer MB/s)
- `summary.json`, `metrics.csv`, `job_config.json`, `errors.jsonl`, `execution.log`
