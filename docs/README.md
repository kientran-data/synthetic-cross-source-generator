# API & CLI Reference Documentation

Tài liệu hướng dẫn sử dụng nhanh cho toàn bộ **IN HTTP APIs** và **OUT Runner CLI commands** của hệ thống.

- Hướng dẫn chung cho IN APIs (Base URLs, Bearer Auth, ENV tokens): [IN APIs Usage Guide](./in/README.md)
- Hướng dẫn chung cho OUT CLI (`docker exec`, ENV, MongoDB persistence, reports): [OUT Runner CLI Usage Guide](./out/README.md)

## IN APIs

| API | Method | Endpoint | Description | Documentation |
|---|---|---|---|---|
| Health & Liveness Check | `GET` | `/live`, `/health` | Kiểm tra trạng thái sống và kết nối PostgreSQL / RustFS | [health_check.md](./in/health_check.md) |
| BHXH Query API | `GET` | `/api/v1/bhxh` | Truy vấn hồ sơ BHXH theo ngày tham gia và tỉnh cư trú | [bhxh_query.md](./in/bhxh_query.md) |
| Camera Query API | `GET` | `/api/v1/camera/observations` | Truy vấn dữ liệu Camera AI theo `camera_id`, `road_name`, thời gian | [camera_query.md](./in/camera_query.md) |
| Telecom Batch — List | `GET` | `/api/v1/batches` (`:8003`) | Liệt kê danh sách các batch dữ liệu Telecom | [telecom_list.md](./in/telecom_list.md) |
| Telecom Batch — Metadata | `GET` | `/api/v1/batches/{batch_id}` (`:8003`) | Xem manifest chi tiết của một batch Telecom | [telecom_metadata.md](./in/telecom_metadata.md) |
| Telecom Batch — Download | `GET` | `/api/v1/batches/{batch_id}/download` (`:8003`) | Tải HTTP stream file dữ liệu Telecom kèm SHA-256 | [telecom_download.md](./in/telecom_download.md) |
| Vehicle Batch — List | `GET` | `/api/v1/batches` (`:8004`) | Liệt kê danh sách các batch dữ liệu Vehicle Registration | [vehicle_list.md](./in/vehicle_list.md) |
| Vehicle Batch — Metadata | `GET` | `/api/v1/batches/{batch_id}` (`:8004`) | Xem manifest chi tiết của một batch Vehicle Registration | [vehicle_metadata.md](./in/vehicle_metadata.md) |
| Vehicle Batch — Download | `GET` | `/api/v1/batches/{batch_id}/download` (`:8004`) | Tải HTTP stream file dữ liệu Vehicle kèm SHA-256 | [vehicle_download.md](./in/vehicle_download.md) |

## OUT Commands

Chạy qua `docker exec synthetic-v2-out-out-runner-1 out-runner <command> ...`:

| Command | Description | Documentation |
|---|---|---|
| `health` | Kiểm tra HTTP health của các IN endpoints | [health.md](./out/health.md) |
| `query` | Truy vấn phân trang Query API và tùy chọn lưu MongoDB / NDJSON | [query.md](./out/query.md) |
| `benchmark` | Chạy tải đa luồng với `--target-rps`, `--workers`, `--duration` | [benchmark.md](./out/benchmark.md) |
| `batch` | Tải batch file qua HTTP streaming và kiểm tra SHA-256 | [batch.md](./out/batch.md) |
| `s3` | Thao tác trực tiếp với RustFS/S3 (`init-bucket`, `list`, `upload`, `download`) | [s3.md](./out/s3.md) |
| `k6` | Chạy kiểm thử hiệu năng bằng Grafana `k6 v2.4.0` tích hợp sẵn | [k6.md](./out/k6.md) |
| `report` | Sinh mới hoặc tái tạo file `report.html` offline từ thư mục job | [report.md](./out/report.md) |
