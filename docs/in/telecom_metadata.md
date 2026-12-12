# Telecom Batch — Metadata API

## Description

Lấy thông tin manifest chi tiết (tên file, kích thước, SHA-256, S3 object key) của một batch Telecom cụ thể theo `batch_id`.

## Endpoint

| Property | Value |
|---|---|
| Method | `GET` |
| Base URL | `http://127.0.0.1:8003` (env: `TELECOM_BATCH_PORT`, yêu cầu `--profile batch`) |
| Endpoint | `/api/v1/batches/{batch_id}` |
| Authentication | Bearer Token (`BATCH_AUTH_TOKENS`) |
| Content Type | `application/json` |

## Request Parameters

### Headers

| Parameter | Type | Required | Default | Description | Example |
|---|---|---|---|---|---|
| `Authorization` | string | Yes | — | Bearer Token hợp lệ trong `BATCH_AUTH_TOKENS` | `Bearer <BATCH_TOKEN>` |

### Path Parameters

| Parameter | Type | Required | Default | Description | Example |
|---|---|---|---|---|---|
| `batch_id` | string | Yes | — | Mã batch khớp regex `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`, không chứa `..` | `v2-test-001` |

## Request Example

```http
GET /api/v1/batches/v2-test-001
Authorization: Bearer <BATCH_TOKEN>
```

```bash
curl -sS -H "Authorization: Bearer <BATCH_TOKEN>" \
  "http://127.0.0.1:8003/api/v1/batches/v2-test-001"
```

## Response Example

```json
{
  "batch_id": "v2-test-001",
  "dataset": "telecom",
  "file_name": "src_telecom_customers.csv",
  "object_key": "batches/telecom/v2-test-001/src_telecom_customers.csv",
  "content_type": "text/csv",
  "size_bytes": 24716839,
  "sha256": "c3ca69ba5fb352b0e951314262b0b3239d82f53a201371a7f9028219272d0b41",
  "created_at": "2026-12-11T08:15:00Z"
}
```

## Response Fields

| Field | Type | Description |
|---|---|---|
| `batch_id` | string | Mã định danh batch |
| `dataset` | string | Tên dataset (`telecom`) |
| `file_name` | string | Tên file payload |
| `object_key` | string | Đường dẫn object trong RustFS bucket |
| `content_type` | string | MIME type của file payload |
| `size_bytes` | integer | Kích thước file (bytes) |
| `sha256` | string | Mã băm SHA-256 hex dùng để đối chiếu sau khi tải |
| `created_at` | string | Thời điểm tạo batch (ISO-8601 UTC) |

## Status Codes

| Status Code | Description |
|---|---|
| `200` | Trả về manifest thành công |
| `401` | `UNAUTHORIZED` — Thiếu hoặc sai Bearer Token |
| `404` | `BATCH_NOT_FOUND` — Không tồn tại manifest cho `batch_id` này |
| `422` | `VALIDATION_ERROR` — `batch_id` không đúng định dạng hoặc chứa `..` |
| `503` | `STORAGE_UNAVAILABLE` — Lỗi kết nối hoặc đọc manifest từ RustFS |
