# OUT — CLI Reference

Image: `kientn2003/api-client:v2` · [IN HTTP API Reference](./API_IN.md)

OUT là CLI chạy trong container, không phải HTTP API server. Python xử lý query/benchmark, S3 và MongoDB; k6 là engine kiểm thử hiệu năng tích hợp.

## 1. Command list

| Command | Purpose | Output |
|---|---|---|
| `health` | Kiểm tra kết nối IN | JSON trạng thái |
| `query` | Truy xuất dữ liệu có phân trang | Summary + dữ liệu tùy chọn |
| `benchmark` | Test throughput bằng Python workers | Metrics + dashboard |
| `batch` | Tải file qua HTTP Batch API | File tùy chọn + checksum |
| `s3` | Truy xuất trực tiếp RustFS/S3 | Object list hoặc file |
| `k6` | Kiểm thử hiệu năng bằng k6 | Metrics + k6 summary + dashboard |
| `report` | Tạo lại dashboard từ job đã chạy | `report.html` |

## 2. Quick start

Tạo `.env.out` từ `.env.out.example`, điền cấu hình rồi chạy một trong hai lệnh:

```bash
# Không dùng MongoDB
docker compose -p synthetic-v2-out --env-file .env.out -f docker-compose.out.yml up -d --no-build

# Dùng MongoDB 9.0.9
docker compose -p synthetic-v2-out --env-file .env.out -f docker-compose.out.yml --profile mongo up -d --no-build
```

| ENV | Purpose |
|---|---|
| `BHXH_API_TOKEN`, `CAMERA_API_TOKEN`, `BATCH_API_TOKEN` | Một Bearer Token hợp lệ cho từng nguồn (không truyền list ở OUT) |
| `S3_ACCESS_KEY`, `S3_SECRET_KEY` | Credentials S3 read-only để list/download |
| `MONGO_URI` | Kết nối MongoDB khi cần lưu dữ liệu |
| `MONGO_DB`, `MONGO_COLLECTION` | Database `out_sink`, collection `query_records` theo mặc định |
| `OUT_REPORTS_HOST_DIR` | Thư mục reports trên host, mặc định `./out_reports` |

Ví dụ dùng Bash từ máy host. Đặt biến sau để các lệnh ngắn và dễ đọc:

```bash
OUT=synthetic-v2-out-out-runner-1
IN_HOST=host.docker.internal
BHXH_URL="http://$IN_HOST:8001/api/v1/bhxh"
CAMERA_URL="http://$IN_HOST:8002/api/v1/camera/observations"
TELECOM_URL="http://$IN_HOST:8003/api/v1/batches"
VEHICLE_URL="http://$IN_HOST:8004/api/v1/batches"
S3_URL="http://$IN_HOST:9000"
```

Nếu IN và OUT ở hai máy khác nhau, dùng IP/domain của IN truy cập được từ OUT (HTTPS nếu đã cấu hình). Port lấy theo `.env.in` thực tế; các ví dụ dùng mặc định 8001–8004 và 9000 của bộ tài liệu gốc. Khi dùng cổng local 18001–18004/19000, đổi URL tương ứng. Không dùng `127.0.0.1` từ OUT container để gọi IN trên host.

Xem đầy đủ tham số được hỗ trợ bằng `--help`:

```bash
docker exec "$OUT" out-runner --help
docker exec "$OUT" out-runner query --help
```

## 3. Health — kiểm tra kết nối

```bash
docker exec "$OUT" out-runner health \
  --url "http://$IN_HOST:8001/health" \
  --url "http://$IN_HOST:8002/health"
```

| Parameter | Default | Purpose |
|---|---|---|
| `--url` | Required | URL `/health` hoặc `/live`; lặp lại để kiểm tra nhiều endpoint |
| `--timeout` | `5.0` | Timeout/request (giây) |

Output mẫu (trích một check):

```json
{
  "healthy": true,
  "checks": [
    {
      "url": "http://host.docker.internal:8001/health",
      "status_code": 200,
      "healthy": true,
      "latency_ms": 13.79
    }
  ]
}
```

Exit code `0` nếu tất cả healthy, `1` nếu không. Chỉ in JSON, không tạo report.

## 4. Query — lấy dữ liệu từ IN

### BHXH, không lưu dữ liệu

```bash
docker exec "$OUT" out-runner query \
  --url "$BHXH_URL" --source-name bhxh --token-env BHXH_API_TOKEN \
  --param from_date=2015-01-01 --param to_date=2026-12-31 \
  --pagination offset --page-size 50 --max-pages 3 \
  --save-data false --job-id query_bhxh_nosave
```

### Camera, lưu vào MongoDB

```bash
docker exec "$OUT" out-runner query \
  --url "$CAMERA_URL" --source-name camera --token-env CAMERA_API_TOKEN \
  --param observed_at_from=2026-10-20 --param observed_at_to=2026-10-26 \
  --pagination cursor --page-size 25 --max-pages 2 \
  --save-data true --sink mongo --mongo-mode response \
  --mongo-collection camera_responses --job-id query_camera_mongo_response
```

| Parameter | Default | Purpose |
|---|---|---|
| `--url` | Required | Full API URL |
| `--source-name` | `generic_query` | Tên nguồn trong report/sink |
| `--token-env` | — | Tên biến ENV chứa Bearer Token |
| `--param` | `[]` | Filter `KEY=VALUE`; có thể truyền nhiều lần |
| `--pagination` | `offset` | `offset`, `cursor`, `none` |
| `--page-size` | `100` | Records/trang (tuân theo giới hạn của IN) |
| `--max-pages` | — | Giới hạn số trang; bỏ trống để lấy hết |
| `--target-rps` | — | Giới hạn requests/giây |
| `--timeout` | `30.0` | Timeout/request (giây) |

Các tùy chọn lưu dữ liệu và report dùng chung ở mục 9–10. Filter hợp lệ xem [IN Reference](./API_IN.md).

Output mẫu (trích từ job query lưu BHXH vào MongoDB, không phải output của lệnh Camera ở trên):

```json
{
  "job_id": "query_bhxh_mongo_record",
  "job_type": "query",
  "total_requests": 2,
  "succeeded_requests": 2,
  "failed_requests": 0,
  "total_records": 50,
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
  }
}
```

## 5. Benchmark — đo throughput bằng Python

Test 100 requests/giây, 12 workers, 20 giây, không ghi MongoDB:

```bash
docker exec "$OUT" out-runner benchmark \
  --url "$BHXH_URL" --source-name bhxh --token-env BHXH_API_TOKEN \
  --param from_date=2015-01-01 --param to_date=2026-12-31 \
  --page-size 50 --workers 12 --target-rps 100 --duration 20 \
  --save-data false --job-id bench_bhxh_100rps
```

| Parameter | Default | Purpose |
|---|---|---|
| `--url`, `--token-env`, `--param` | URL required | Endpoint, token ENV và filters như query |
| `--source-name` | `benchmark_target` | Tên workload |
| `--page-size` | `50` | Records/request |
| `--workers` | `4` | Số worker đồng thời |
| `--target-rps` | — | RPS mục tiêu; bỏ trống để chạy tối đa theo workers |
| `--duration` | `15.0` | Thời lượng (giây) |
| `--timeout` | `30.0` | Timeout/request (giây) |

Muốn đo khi ghi MongoDB, thêm `--save-data true --sink mongo --mongo-mode record --mongo-collection bench_records` thay cho `--save-data false` (chỉ test trên môi trường được phép).

Output mẫu (trích summary từ bài test 100 RPS được cung cấp):

```json
{
  "job_id": "p11_throughput_bhxh_100rps",
  "job_type": "benchmark",
  "duration_sec": 20.008,
  "target_rps": 100.0,
  "actual_rps": 99.66,
  "total_requests": 1994,
  "failed_requests": 0,
  "error_rate_pct": 0.0,
  "total_records": 99700,
  "records_per_sec": 4982.992,
  "latency_ms": {
    "min": 9.383,
    "avg": 13.906,
    "p50": 10.824,
    "p95": 27.494,
    "p99": 57.29,
    "max": 89.435
  }
}
```

## 6. Batch — tải file qua HTTP

Lấy `batch_id` bằng List API ở tài liệu IN, rồi tải file:

```bash
BATCH_ID=v2-test-001 # Thay bằng ID thật của batch Telecom

docker exec "$OUT" out-runner batch \
  --url "$TELECOM_URL/$BATCH_ID/download" --token-env BATCH_API_TOKEN \
  --save-data true --save-path /data/downloads/src_telecom_customers.csv \
  --job-id batch_telecom_download
```

Vehicle: đổi sang `$VEHICLE_URL`, dùng batch ID và tên file tương ứng. Đặt `--save-data false` để chỉ đo download throughput mà không ghi file.

| Parameter | Default | Purpose |
|---|---|---|
| `--url` | Required | URL download đầy đủ |
| `--token-env` | — | Tên ENV chứa token |
| `--save-data` | `true` | Có ghi file hay không |
| `--save-path` | `/data/reports/<job_id>/downloaded_batch.bin` | File đích trong container |
| `--expected-sha256` | Header `X-Content-SHA256` | Checksum kỳ vọng nếu có |
| `--timeout` | `300.0` | Timeout (giây) |

Output mẫu (trích summary của một job Vehicle không lưu file):

```json
{
  "job_id": "handover_smoke_veh_batch",
  "job_type": "batch",
  "total_requests": 1,
  "failed_requests": 0,
  "total_bytes": 31946771,
  "mb_per_sec": 29.5867,
  "save_data": false,
  "saved_path": null,
  "sha256_verified": true
}
```

## 7. S3 — truy xuất RustFS trực tiếp

Không cần đi qua HTTP Batch API. Dùng S3 credentials read-only cho OUT.

### List objects

```bash
docker exec "$OUT" out-runner s3 \
  --action list --endpoint-url "$S3_URL" \
  --bucket synthetic-batches --prefix batches/ --job-id s3_list_batches
```

### Download object

```bash
docker exec "$OUT" out-runner s3 \
  --action download --endpoint-url "$S3_URL" --bucket synthetic-batches \
  --key batches/telecom/v2-test-001/src_telecom_customers.csv \
  --save-data true --file /data/downloads/src_telecom_customers.csv \
  --job-id s3_download_telecom
```

Thay `--key` bằng object key thực tế (Telecom hoặc Vehicle), giữ đúng phần mở rộng file.

| Parameter | Default | Purpose |
|---|---|---|
| `--action` | Required | `list`, `download`, `init-bucket`, `upload` |
| `--endpoint-url`, `--bucket` | Required | S3 endpoint và bucket |
| `--key` | — | Object key; bắt buộc khi upload/download |
| `--prefix` | `""` | Lọc object khi list |
| `--file` | `/data/reports/<job_id>/<basename>` (download) | File nguồn upload hoặc file đích download |
| `--save-data` | `true` | Ghi file khi download |
| `--expected-sha256` | Object metadata `sha256` | Checksum kỳ vọng |
| `--access-key-env` | `S3_ACCESS_KEY` | Tên ENV access key |
| `--secret-key-env` | `S3_SECRET_KEY` | Tên ENV secret key |
| `--region` | `us-east-1` | S3 region |

`init-bucket` và `upload` là thao tác quản trị/ghi dữ liệu; cần credentials có quyền tương ứng, không dùng credential read-only của OUT. Upload cần file nguồn có sẵn trong container (`--file`). Xem `out-runner s3 --help` trước khi thực hiện.

Output mẫu (trích một object từ kết quả list):

```json
{
  "job_id": "handover_smoke_s3_list",
  "job_type": "s3_list",
  "action": "list",
  "bucket": "synthetic-batches",
  "object_count": 4,
  "objects": [
    {
      "key": "batches/telecom/v2-test-001/manifest.json",
      "size": 360,
      "etag": "16a02d952fefd1484e5a32db5e527743"
    }
  ]
}
```

Khi download, xem `sha256`, `expected_sha256`, `sha256_verified` và `mb_per_sec` trong `summary.json`. File lưu ở `--file` nếu bật save-data.

## 8. k6 — performance testing

Test 10 virtual users trong 120 giây:

```bash
docker exec "$OUT" out-runner k6 \
  --url "$BHXH_URL" --token-env BHXH_API_TOKEN \
  --param from_date=2015-01-01 --param to_date=2026-12-31 \
  --param page_size=50 --vus 10 --duration 120s \
  --job-id k6_load_bhxh_10vu_120s
```

Baseline: đổi thành `--vus 1 --duration 30s` và dùng job ID mới.

| Parameter | Default | Purpose |
|---|---|---|
| `--url` | Required | Query API cần test |
| `--token-env` | — | Tên ENV chứa token |
| `--param` | `[]` | Filter/query params; lặp lại nếu cần |
| `--vus` | `4` | Virtual users |
| `--duration` | `10s` | Thời lượng k6, ví dụ `30s`, `2m` |
| `--target-rps` | — | Mục tiêu RPS cho workload arrival-rate |
| `--script` | `/app/performance/query_benchmark.js` | Script k6 tùy chỉnh trong container |

Output mẫu (trích summary từ job load được cung cấp):

```json
{
  "job_id": "p11_load_bhxh_10vu_120s",
  "job_type": "k6",
  "k6_exit_code": 0,
  "vus": 10,
  "k6_duration": "120s",
  "total_requests": 10480,
  "failed_requests": 0,
  "error_rate_pct": 0.0,
  "actual_rps": 87.376,
  "latency_ms": {
    "min": 6.12,
    "avg": 13.78,
    "p50": 12.382,
    "p95": 23.208,
    "p99": 34.907,
    "max": 68.837
  }
}
```

Ngoài bộ reports chung, có thêm `k6_summary.json`. k6 không phải command lưu dữ liệu vào MongoDB; dùng `query` hoặc `benchmark` để kiểm thử persistence.

## 9. Data persistence — Query & Benchmark

| Option | Default | Meaning |
|---|---|---|
| `--save-data` | `false` | `true` để bật lưu dữ liệu |
| `--sink` | `none` | `mongo` để lưu MongoDB; `file` cho query NDJSON (query dùng file nếu save=true và sink=none theo tài liệu gốc) |
| `--mongo-uri-env` | `MONGO_URI` | Tên ENV chứa URI |
| `--mongo-db` | `MONGO_DB` / `out_sink` | Database đích |
| `--mongo-collection` | `MONGO_COLLECTION` / `query_records` | Collection đích |
| `--mongo-mode` | `record` | `record` = 1 bản ghi/doc; `response` = 1 trang/doc (có thể chia chunk >12 MiB) |
| `--mongo-batch-size` | `500` | Bulk insert, từ 1 đến 5000 |

MongoDB chỉ cần khi bật `--save-data true --sink mongo`. Khởi động profile `mongo` trước khi dùng. `--sink file` của query tạo `<source_name>_records.ndjson` trong thư mục job.

## 10. Reports & report command

Các job query, benchmark, batch, s3 và k6 có `--job-id` (tự sinh nếu không truyền) và `--output-dir` (mặc định `OUT_REPORTS_DIR` = `/data/reports`). Dùng `--log-level INFO` trước tên command khi cần.

Mỗi job tạo reports trong `/data/reports/<job_id>/`, mặc định mount ra `./out_reports/<job_id>/` trên host:

| File | Purpose |
|---|---|
| `report.html` | Dashboard offline, mở trực tiếp bằng trình duyệt |
| `summary.json` | Kết quả tổng hợp |
| `metrics.csv` | Metrics chi tiết |
| `job_config.json` | Cấu hình job |
| `errors.jsonl` | Lỗi trong job |
| `execution.log` | Nhật ký thực thi |
| `k6_summary.json` | Summary riêng của job k6 |

Các file tải batch/S3 ở `/data/downloads/` nằm trong Docker volume nếu dùng đường dẫn này; không tự xuất ra host như reports.

Tạo lại dashboard của job đã chạy, không chạy lại workload:

```bash
docker exec "$OUT" out-runner report --dir /data/reports/p11_load_bhxh_10vu_120s
```

`--dir` bắt buộc, trỏ tới thư mục job thực tế trong container có `summary.json` và các artifact cần thiết.

```json
{
  "status": "ok",
  "report_html": "/data/reports/p11_load_bhxh_10vu_120s/report.html"
}
```

> Reference được rút gọn từ Markdown OUT hiện tại. Các JSON summary là ví dụ/trích đoạn từ tài liệu đầu vào, không phải kết quả benchmark mới. Chưa chạy lại CLI hoặc xác minh source/runtime trong lần chỉnh tài liệu này. Không chứa credential thật.
