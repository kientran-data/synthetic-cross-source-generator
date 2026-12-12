# Telecom Batch — Download API

## Description

Tải file dữ liệu Telecom theo dạng HTTP streaming trực tiếp từ RustFS, kèm các header metadata và `X-Content-SHA256` để client kiểm tra toàn vẹn dữ liệu.

## Endpoint

| Property | Value |
|---|---|
| Method | `GET` |
| Base URL | `http://127.0.0.1:8003` (env: `TELECOM_BATCH_PORT`, yêu cầu `--profile batch`) |
| Endpoint | `/api/v1/batches/{batch_id}/download` |
| Authentication | Bearer Token (`BATCH_AUTH_TOKENS`) |
| Content Type | Theo `content_type` trong manifest (VD: `text/csv`, `application/gzip`, mặc định `application/octet-stream`) |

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
GET /api/v1/batches/v2-test-001/download
Authorization: Bearer <BATCH_TOKEN>
```

### Download File & Inspect Headers

```bash
curl -fL -D headers.txt \
  -H "Authorization: Bearer <BATCH_TOKEN>" \
  -o src_telecom_customers.csv \
  "http://127.0.0.1:8003/api/v1/batches/v2-test-001/download"
```

## Response Example

API trả về **binary/text file stream** (không phải JSON). Ví dụ response headers khi `200 OK`:

```http
HTTP/1.1 200 OK
content-type: text/csv; charset=utf-8
content-disposition: attachment; filename="src_telecom_customers.csv"
content-length: 24716839
x-batch-id: v2-test-001
x-dataset: telecom
x-content-sha256: c3ca69ba5fb352b0e951314262b0b3239d82f53a201371a7f9028219272d0b41
```

File lưu ra đĩa là nội dung nguyên bản của `object_key` (VD `src_telecom_customers.csv` hoặc `.csv.gz`), có thể kiểm tra đối chiếu bằng `sha256sum` với giá trị `X-Content-SHA256`.

## Response Fields

| Field (Response Header) | Type | Description |
|---|---|---|
| `Content-Type` | string | MIME type lấy từ manifest (`text/csv` hoặc `application/octet-stream`) |
| `Content-Disposition` | string | Tên file đính kèm (`attachment; filename="..."`) |
| `Content-Length` | integer | Tổng kích thước stream (bytes), nếu object storage trả về |
| `X-Batch-Id` | string | Mã `batch_id` đang tải |
| `X-Dataset` | string | Tên dataset (`telecom`) |
| `X-Content-SHA256` | string | Mã băm SHA-256 từ manifest (nếu manifest có trường `sha256`) |

## Status Codes

| Status Code | Description |
|---|---|
| `200` | Streaming payload thành công |
| `401` | `UNAUTHORIZED` — Thiếu hoặc sai Bearer Token |
| `404` | `BATCH_NOT_FOUND` (không có manifest) hoặc `BATCH_FILE_NOT_FOUND` (không có object payload) |
| `422` | `VALIDATION_ERROR` — `batch_id` không hợp lệ |
| `500` | `INTERNAL_ERROR` — `object_key` trong manifest không hợp lệ |
| `503` | `STORAGE_UNAVAILABLE` — Lỗi kết nối hoặc đọc stream từ RustFS |
