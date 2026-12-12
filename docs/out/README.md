# OUT Runner — CLI Usage Guide

OUT Runner (`kientn2003/api-client:v2`) là **CLI application** chạy bên trong container idle, được kích hoạt theo từng job bằng `docker exec` (không phải HTTP API server).

## Start OUT Container

Chuẩn bị file `.env.out` từ `.env.out.example`, sau đó khởi động container:

```bash
# Chế độ mặc định (không chạy MongoDB)
docker compose -p synthetic-v2-out --env-file .env.out -f docker-compose.out.yml up -d --no-build

# Chế độ bật MongoDB 9.0.9 sink
docker compose -p synthetic-v2-out --env-file .env.out -f docker-compose.out.yml --profile mongo up -d --no-build
```

Tên container mặc định khi dùng `-p synthetic-v2-out`: `synthetic-v2-out-out-runner-1`.

## Running Commands via `docker exec`

Cú pháp chung:

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner [--log-level INFO] <command> [options]
```

Xem trợ giúp trực tiếp từ CLI:

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner --help
docker exec synthetic-v2-out-out-runner-1 out-runner <command> --help
```

## Environment Variables (`.env.out`)

Token và credentials **không truyền trực tiếp trên dòng lệnh**, mà được đọc qua tên biến môi trường (VD `--token-env BHXH_API_TOKEN`):

| Variable | Description |
|---|---|
| `OUT_REPORTS_HOST_DIR` | Thư mục trên máy host mount vào `/data/reports` (mặc định `./out_reports`) |
| `BHXH_API_TOKEN` | Bearer Token gọi BHXH Query API |
| `CAMERA_API_TOKEN` | Bearer Token gọi Camera Query API |
| `BATCH_API_TOKEN` | Bearer Token gọi Telecom / Vehicle Batch API |
| `S3_ACCESS_KEY` | Access key read-only cho RustFS / S3 |
| `S3_SECRET_KEY` | Secret key read-only cho RustFS / S3 |
| `MONGO_URI` | Connection string tới MongoDB (chỉ dùng khi `--save-data true --sink mongo`) |
| `MONGO_DB` | Tên database MongoDB mặc định (`out_sink`) |
| `MONGO_COLLECTION` | Tên collection MongoDB mặc định (`query_records`) |

## Enabling or Disabling MongoDB Persistence

- **Tắt lưu dữ liệu (mặc định):** `--save-data false` — `out-runner` không kết nối và không yêu cầu MongoDB.
- **Bật lưu vào MongoDB:** khởi động stack với `--profile mongo`, sau đó truyền `--save-data true --sink mongo` kèm `--mongo-mode record` (1 bản ghi/document) hoặc `--mongo-mode response` (1 trang response/document).

## Output & Report Locations

- **Reports:** lưu trong container tại `/data/reports/<job_id>/` (ánh xạ ra host tại `./out_reports/<job_id>/`). Mỗi job (trừ `health` và `report`) sinh đủ 6 file đã lọc secrets:
  - `job_config.json`
  - `summary.json`
  - `metrics.csv`
  - `errors.jsonl`
  - `execution.log`
  - `report.html` (standalone offline HTML + SVG charts)
- **Downloaded batch files:** lưu trong Docker volume `/data/downloads/` (hoặc đường dẫn chỉ định qua `--save-path` / `--file`).

## Command References

- [health](./health.md)
- [query](./query.md)
- [benchmark](./benchmark.md)
- [batch](./batch.md)
- [s3](./s3.md)
- [k6](./k6.md)
- [report](./report.md)
