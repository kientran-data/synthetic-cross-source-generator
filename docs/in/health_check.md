# Health & Liveness Check API

## Description

Kiểm tra trạng thái sống của process (`/live`) và trạng thái sẵn sàng kết nối PostgreSQL hoặc RustFS (`/health`) trên các IN API services. Hai endpoint này không yêu cầu Bearer Token.

## Endpoint

| Property | Value |
|---|---|
| Method | `GET` |
| Base URL | `http://127.0.0.1:8001` (BHXH), `:8002` (Camera), `:8003` (Telecom Batch), `:8004` (Vehicle Batch) |
| Endpoint | `/live` và `/health` |
| Authentication | None |
| Content Type | `application/json` |

## Request Parameters

Không có path parameter, query parameter hoặc header bắt buộc.

## Request Example

### 1. Liveness Probe (`/live`)

```http
GET /live
```

```bash
curl -sS "http://127.0.0.1:8001/live"
```

### 2. Readiness Probe — Query API (`/health`)

```bash
curl -sS "http://127.0.0.1:8001/health"
curl -sS "http://127.0.0.1:8002/health"
```

### 3. Readiness Probe — Batch API (`/health`)

```bash
curl -sS "http://127.0.0.1:8003/health"
curl -sS "http://127.0.0.1:8004/health"
```

## Response Example

### `/live`

```json
{
  "status": "alive",
  "service_mode": "query",
  "source": "bhxh"
}
```

### `/health` — Query Mode (`bhxh-api` / `camera-api`)

```json
{
  "status": "healthy",
  "service_mode": "query",
  "source": "bhxh",
  "endpoint": "/api/v1/bhxh",
  "database": "connected",
  "table": {
    "schema": "public",
    "table": "social_insurance",
    "column_count": 26,
    "primary_key": [
      "insurance_number",
      "insurance_start_date",
      "employer_tax_token"
    ]
  }
}
```

### `/health` — Batch Mode (`telecom-batch-api` / `vehicle-batch-api`)

```json
{
  "status": "healthy",
  "service_mode": "batch",
  "dataset": "telecom",
  "storage": "connected",
  "bucket": "synthetic-batches"
}
```

## Response Fields

| Field | Type | Description |
|---|---|---|
| `status` | string | `alive` (`/live`), `healthy` (`200`) hoặc `not_ready` (`503`) |
| `service_mode` | string | Chế độ vận hành: `query` hoặc `batch` |
| `source` | string | Tên nguồn dữ liệu (`/live` hoặc `/health` query mode) |
| `endpoint` | string | Endpoint truy vấn chính (query mode) |
| `database` | string | Trạng thái kết nối PostgreSQL: `connected`, `uninitialized`, hoặc `unavailable` |
| `table` | object | Metadata schema suy luận từ `pg_catalog` (`schema`, `table`, `column_count`, `primary_key`) |
| `dataset` | string | Tên dataset batch (`telecom` hoặc `vehicle`, batch mode) |
| `storage` | string | Trạng thái kết nối RustFS/S3: `connected`, `uninitialized`, hoặc `unavailable` |
| `bucket` | string | Tên S3 bucket đang kiểm tra (batch mode) |

## Status Codes

| Status Code | Description |
|---|---|
| `200` | Service đang chạy (`/live`) hoặc kết nối PostgreSQL / RustFS sẵn sàng (`/health`) |
| `503` | Service chưa khởi tạo xong hoặc mất kết nối PostgreSQL / RustFS (`/health`) |
