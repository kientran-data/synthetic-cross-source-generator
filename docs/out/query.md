# out-runner query

## Description

Thực thi job truy vấn dữ liệu phân trang từ Query API (`BHXH` hoặc `Camera`), hỗ trợ điều tiết tốc độ (`--target-rps`), phân trang `offset`/`cursor`, tùy chọn lưu vào MongoDB hoặc file NDJSON, và tự động xuất bộ 6 file báo cáo.

## Command Syntax

```text
out-runner [--log-level LOG_LEVEL] query
  --url URL
  [--source-name SOURCE_NAME]
  [--token-env TOKEN_ENV]
  [--param KEY=VALUE ...]
  [--pagination {offset,cursor,none}]
  [--page-size PAGE_SIZE]
  [--max-pages MAX_PAGES]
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
| `--url` | string | Yes | — | URL đầy đủ của Query API | `http://host.docker.internal:8001/api/v1/bhxh` |
| `--source-name` | string | No | `generic_query` | Tên logic của nguồn dữ liệu (ghi vào report và MongoDB) | `bhxh` |
| `--token-env` | string | No | `None` | Tên biến môi trường chứa Bearer Token | `BHXH_API_TOKEN` |
| `--param` | string | No | `[]` | Tham số filter dạng `KEY=VALUE` (truyền nhiều lần) | `from_date=2020-01-01` |
| `--pagination` | enum | No | `offset` | Chế độ phân trang: `offset`, `cursor`, hoặc `none` | `cursor` |
| `--page-size` | integer | No | `100` | Số bản ghi mỗi trang | `50` |
| `--max-pages` | integer | No | `None` | Giới hạn số trang tối đa (bỏ trống để lấy hết) | `5` |
| `--target-rps` | float | No | `None` | Giới hạn tốc độ tối đa (requests/giây) | `10` |
| `--timeout` | float | No | `30.0` | HTTP timeout (giây) | `30` |
| `--job-id` | string | No | auto | Mã định danh job (tên thư mục report) | `query_bhxh_01` |
| `--output-dir` | string | No | `OUT_REPORTS_DIR` | Thư mục gốc lưu report | `/data/reports` |
| `--save-data` | boolean | No | `false` | Bật/tắt lưu dữ liệu nhận về (`true` / `false`) | `true` |
| `--sink` | enum | No | `none` | Đích lưu khi `--save-data true`: `mongo` hoặc `file` (mặc định `file` nếu để `none`) | `mongo` |
| `--mongo-uri-env` | string | No | `MONGO_URI` | Tên biến môi trường chứa MongoDB URI | `MONGO_URI` |
| `--mongo-db` | string | No | `MONGO_DB` / `out_sink` | Ghi đè tên MongoDB database | `out_sink` |
| `--mongo-collection` | string | No | `MONGO_COLLECTION` / `query_records` | Ghi đè tên MongoDB collection | `bhxh_records` |
| `--mongo-mode` | enum | No | `record` | Kiểu lưu MongoDB: `record` (1 bản ghi/doc) hoặc `response` (1 trang/doc) | `record` |
| `--mongo-batch-size` | integer | No | `500` | Số document mỗi đợt `insert_many` (`1` – `5000`) | `500` |

## Environment Variables

| Variable | Description | Required |
|---|---|---|
| `<TOKEN_ENV>` (VD `BHXH_API_TOKEN`, `CAMERA_API_TOKEN`) | Bearer Token gọi API | Khi truyền `--token-env` |
| `OUT_REPORTS_DIR` | Thư mục lưu report mặc định (`/data/reports`) | No |
| `MONGO_URI` (hoặc `--mongo-uri-env`) | MongoDB connection string | Khi `--save-data true --sink mongo` |
| `MONGO_DB` | Tên database MongoDB mặc định | No |
| `MONGO_COLLECTION` | Tên collection MongoDB mặc định | No |

## Examples

### 1. Query BHXH (Không lưu dữ liệu)

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner query \
  --url http://host.docker.internal:8001/api/v1/bhxh \
  --source-name bhxh \
  --token-env BHXH_API_TOKEN \
  --param from_date=2015-01-01 \
  --param to_date=2026-12-31 \
  --pagination offset \
  --page-size 50 \
  --max-pages 3 \
  --save-data false \
  --job-id query_bhxh_nosave
```

### 2. Query Camera với Cursor Pagination

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner query \
  --url http://host.docker.internal:8002/api/v1/camera/observations \
  --source-name camera \
  --token-env CAMERA_API_TOKEN \
  --param observed_at_from=2026-10-20 \
  --param observed_at_to=2026-10-26 \
  --pagination cursor \
  --page-size 100 \
  --max-pages 5 \
  --save-data false \
  --job-id query_camera_cursor
```

### 3. Query BHXH và lưu vào MongoDB (`record` mode)

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner query \
  --url http://host.docker.internal:8001/api/v1/bhxh \
  --source-name bhxh \
  --token-env BHXH_API_TOKEN \
  --param from_date=2015-01-01 \
  --pagination offset \
  --page-size 25 \
  --max-pages 2 \
  --save-data true \
  --sink mongo \
  --mongo-mode record \
  --mongo-collection bhxh_records \
  --job-id query_bhxh_mongo_record
```

### 4. Query Camera và lưu vào MongoDB (`response` mode)

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner query \
  --url http://host.docker.internal:8002/api/v1/camera/observations \
  --source-name camera \
  --token-env CAMERA_API_TOKEN \
  --param observed_at_from=2026-10-20 \
  --pagination cursor \
  --page-size 25 \
  --max-pages 2 \
  --save-data true \
  --sink mongo \
  --mongo-mode response \
  --mongo-collection camera_responses \
  --job-id query_camera_mongo_response
```

## Output Example

### Terminal JSON Summary

```json
{
  "job_id": "query_bhxh_mongo_record",
  "job_type": "query",
  "started_at": "2026-12-11T16:35:50.695313+00:00",
  "finished_at": "2026-12-11T16:35:51.067440+00:00",
  "duration_sec": 0.059,
  "target_rps": null,
  "total_requests": 2,
  "succeeded_requests": 2,
  "failed_requests": 0,
  "error_rate_pct": 0.0,
  "actual_rps": 34.064,
  "total_records": 50,
  "records_per_sec": 851.588,
  "total_bytes": 59732,
  "bytes_per_sec": 1017341.09,
  "mb_per_sec": 0.9702,
  "latency_ms": {
    "min": 12.359,
    "avg": 12.867,
    "p50": 12.867,
    "p95": 13.324,
    "p99": 13.364,
    "max": 13.375
  },
  "status_counts": { "200": 2 },
  "source_name": "bhxh",
  "pages_fetched": 2,
  "save_data": true,
  "sink": "mongo",
  "mongo_sink": {
    "enabled": true,
    "database": "out_sink",
    "collection": "bhxh_records",
    "mode": "record",
    "documents_written": 50,
    "records_persisted": 50,
    "oversized_chunks_split": 0
  },
  "artifacts": {
    "job_config": "/data/reports/query_bhxh_mongo_record/job_config.json",
    "summary": "/data/reports/query_bhxh_mongo_record/summary.json",
    "metrics_csv": "/data/reports/query_bhxh_mongo_record/metrics.csv",
    "errors_jsonl": "/data/reports/query_bhxh_mongo_record/errors.jsonl",
    "execution_log": "/data/reports/query_bhxh_mongo_record/execution.log",
    "report_html": "/data/reports/query_bhxh_mongo_record/report.html"
  }
}
```

### MongoDB Document Structure

- **`--mongo-mode record`:** mỗi bản ghi là 1 document gồm `job_id`, `source`, `page_index`, `record_index`, `ingested_at`, `record: { ... }`.
- **`--mongo-mode response`:** mỗi trang là 1 document gồm `job_id`, `source`, `page_index`, `request_url`, `ingested_at`, `record_count`, `metadata: { ... }`, `data: [ ... ]` (tự tách chunk nếu vượt 12 MiB).
- **`--sink file`:** ghi thêm file `/data/reports/<job_id>/<source_name>_records.ndjson`.
