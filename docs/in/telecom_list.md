# Telecom Batch — List API

## Description

Liệt kê toàn bộ các batch dữ liệu Telecom hiện có trong RustFS bucket (`batches/telecom/*/manifest.json`), sắp xếp mới nhất trước theo `created_at`.

## Endpoint

| Property | Value |
|---|---|
| Method | `GET` |
| Base URL | `http://127.0.0.1:8003` (env: `TELECOM_BATCH_PORT`, yêu cầu `--profile batch`) |
| Endpoint | `/api/v1/batches` |
| Authentication | Bearer Token (`BATCH_AUTH_TOKENS`) |
| Content Type | `application/json` |

## Request Parameters

### Headers

| Parameter | Type | Required | Default | Description | Example |
|---|---|---|---|---|---|
| `Authorization` | string | Yes | — | Bearer Token hợp lệ trong `BATCH_AUTH_TOKENS` | `Bearer <BATCH_TOKEN>` |

Không có path parameter hoặc query parameter.

## Request Example

```http
GET /api/v1/batches
Authorization: Bearer <BATCH_TOKEN>
```

```bash
curl -sS -H "Authorization: Bearer <BATCH_TOKEN>" \
  "http://127.0.0.1:8003/api/v1/batches"
```

## Response Example

```json
{
  "dataset": "telecom",
  "count": 1,
  "batches": [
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
  ]
}
```

## Response Fields

| Field | Type | Description |
|---|---|---|
| `dataset` | string | Tên dataset của instance (`telecom`) |
| `count` | integer | Tổng số batch tìm thấy |
| `batches` | array\<object\> | Danh sách object manifest của từng batch (sắp xếp giảm dần theo `created_at`) |
| `batches[].batch_id` | string | Mã định danh batch |
| `batches[].dataset` | string | Tên dataset (`telecom`) |
| `batches[].file_name` | string | Tên file gốc |
| `batches[].object_key` | string | S3 key của file payload trong bucket |
| `batches[].content_type` | string | MIME type của file payload |
| `batches[].size_bytes` | integer | Kích thước file (bytes) |
| `batches[].sha256` | string | Mã băm SHA-256 hex của file payload |
| `batches[].created_at` | string | Thời điểm tạo batch (ISO-8601 UTC) |

## Status Codes

| Status Code | Description |
|---|---|
| `200` | Trả về danh sách batch thành công (có thể rỗng nếu chưa upload batch) |
| `401` | `UNAUTHORIZED` — Thiếu hoặc sai Bearer Token |
| `503` | `STORAGE_UNAVAILABLE` — Không thể kết nối hoặc đọc danh sách từ RustFS |
