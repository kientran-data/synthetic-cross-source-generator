# Vehicle Batch — List API

## Description

Liệt kê toàn bộ các batch dữ liệu Vehicle Registration hiện có trong RustFS bucket (`batches/vehicle/*/manifest.json`), sắp xếp mới nhất trước theo `created_at`.

## Endpoint

| Property | Value |
|---|---|
| Method | `GET` |
| Base URL | `http://127.0.0.1:8004` (env: `VEHICLE_BATCH_PORT`, yêu cầu `--profile batch`) |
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
  "http://127.0.0.1:8004/api/v1/batches"
```

## Response Example

```json
{
  "dataset": "vehicle",
  "count": 1,
  "batches": [
    {
      "batch_id": "v2-test-001",
      "dataset": "vehicle",
      "file_name": "src_vehicle_registrations.csv",
      "object_key": "batches/vehicle/v2-test-001/src_vehicle_registrations.csv",
      "content_type": "text/csv",
      "size_bytes": 31946771,
      "sha256": "067cb36ea38355f8e2ffcbfc2dddcd47fccb95aa19e37b8bbc884e7d865b8bba",
      "created_at": "2026-12-11T08:15:00Z"
    }
  ]
}
```

## Response Fields

| Field | Type | Description |
|---|---|---|
| `dataset` | string | Tên dataset của instance (`vehicle`) |
| `count` | integer | Tổng số batch tìm thấy |
| `batches` | array\<object\> | Danh sách object manifest của từng batch (sắp xếp giảm dần theo `created_at`) |
| `batches[].batch_id` | string | Mã định danh batch |
| `batches[].dataset` | string | Tên dataset (`vehicle`) |
| `batches[].file_name` | string | Tên file gốc |
| `batches[].object_key` | string | S3 key của file payload trong bucket |
| `batches[].content_type` | string | MIME type của file payload |
| `batches[].size_bytes` | integer | Kích thước file (bytes) |
| `batches[].sha256` | string | Mã băm SHA-256 hex của file payload |
| `batches[].created_at` | string | Thời điểm tạo batch (ISO-8601 UTC) |

## Status Codes

| Status Code | Description |
|---|---|
| `200` | Trả về danh sách batch thành công |
| `401` | `UNAUTHORIZED` — Thiếu hoặc sai Bearer Token |
| `503` | `STORAGE_UNAVAILABLE` — Không thể kết nối hoặc đọc danh sách từ RustFS |
