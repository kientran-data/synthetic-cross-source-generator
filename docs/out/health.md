# out-runner health

## Description

Kiểm tra trạng thái kết nối và HTTP `200` của một hoặc nhiều endpoint `/health` (hoặc `/live`) từ phía OUT container. Trả về exit code `0` nếu tất cả đều healthy, ngược lại exit code `1`.

## Command Syntax

```text
out-runner [--log-level LOG_LEVEL] health --url URL [--url URL ...] [--timeout TIMEOUT]
```

## Parameters

| Parameter | Type | Required | Default | Description | Example |
|---|---|---|---|---|---|
| `--url` | string | Yes | — | URL endpoint cần kiểm tra (có thể truyền nhiều lần) | `http://host.docker.internal:8001/health` |
| `--timeout` | float | No | `5.0` | Timeout mỗi request (giây) | `5.0` |

## Environment Variables

Command `health` không yêu cầu biến môi trường nào.

## Examples

### Check All IN APIs

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner health \
  --url http://host.docker.internal:8001/health \
  --url http://host.docker.internal:8002/health \
  --url http://host.docker.internal:8003/health \
  --url http://host.docker.internal:8004/health \
  --timeout 5
```

## Output Example

```json
{
  "healthy": true,
  "checks": [
    {
      "url": "http://host.docker.internal:8001/health",
      "status_code": 200,
      "healthy": true,
      "latency_ms": 13.79
    },
    {
      "url": "http://host.docker.internal:8002/health",
      "status_code": 200,
      "healthy": true,
      "latency_ms": 4.52
    },
    {
      "url": "http://host.docker.internal:8003/health",
      "status_code": 200,
      "healthy": true,
      "latency_ms": 31.42
    },
    {
      "url": "http://host.docker.internal:8004/health",
      "status_code": 200,
      "healthy": true,
      "latency_ms": 28.8
    }
  ]
}
```

Command `health` chỉ in JSON ra terminal và không tạo thư mục report.
