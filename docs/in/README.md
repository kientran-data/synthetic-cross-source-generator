# IN APIs — Usage Guide

Tất cả các IN HTTP APIs được triển khai qua `docker-compose.in.yml` (dùng chung image `kientn2003/api-host:v2`).

## Base URLs

Cổng mặc định trên host (có thể thay đổi trong `.env.in`):

| Service | Default Base URL | Mode | Profile |
|---|---|---|---|
| BHXH Query API | `http://127.0.0.1:8001` | `query` | Default |
| Camera Query API | `http://127.0.0.1:8002` | `query` | Default |
| Telecom Batch API | `http://127.0.0.1:8003` | `batch` | `--profile batch` |
| Vehicle Batch API | `http://127.0.0.1:8004` | `batch` | `--profile batch` |

Khi gọi từ container `out-runner` trên cùng máy host, thay `127.0.0.1` bằng `host.docker.internal`.

## Bearer Authentication

Mọi endpoint nghiệp vụ đều yêu cầu header `Authorization` theo chuẩn Bearer Token:

```http
Authorization: Bearer <TOKEN>
```

- Các endpoint `/live` và `/health` **không yêu cầu** authentication.
- Chỉ được truyền đúng 1 header `Authorization` duy nhất; thiếu header, sai scheme hoặc sai token đều trả về `401 Unauthorized`.

## Configuring Tokens via ENV JSON Array

Danh sách token hợp lệ được cấu hình qua biến môi trường dưới dạng **JSON string array** trong `.env.in` (mỗi token dài tối thiểu 16 ký tự ASCII hợp lệ):

```dotenv
BHXH_AUTH_TOKENS=["CHANGE_ME_BHXH_TOKEN_PRIMARY_32CHARS","CHANGE_ME_BHXH_TOKEN_SECONDARY_32CHARS"]
CAMERA_AUTH_TOKENS=["CHANGE_ME_CAMERA_TOKEN_PRIMARY_32CHARS"]
BATCH_AUTH_TOKENS=["CHANGE_ME_BATCH_TOKEN_PRIMARY_32CHARS"]
```

Hệ thống cho phép nhiều token cùng lúc (phục vụ key rotation không downtime) và so sánh theo constant-time.

## Calling an API

```bash
curl -sS -X GET \
  -H "Authorization: Bearer <TOKEN>" \
  "http://127.0.0.1:8001/api/v1/bhxh?from_date=2022-01-01&page=1&page_size=50"
```

## Standard Error Format

Mọi lỗi `4xx` / `5xx` (JSON API) trả về cùng cấu trúc:

```json
{
  "detail": {
    "code": "VALIDATION_ERROR",
    "message": "Mô tả ngắn gọn nguyên nhân lỗi"
  }
}
```

## Endpoint References

- [Health & Liveness Check](./health_check.md)
- [BHXH Query API](./bhxh_query.md)
- [Camera Query API](./camera_query.md)
- [Telecom Batch — List](./telecom_list.md)
- [Telecom Batch — Metadata](./telecom_metadata.md)
- [Telecom Batch — Download](./telecom_download.md)
- [Vehicle Batch — List](./vehicle_list.md)
- [Vehicle Batch — Metadata](./vehicle_metadata.md)
- [Vehicle Batch — Download](./vehicle_download.md)
