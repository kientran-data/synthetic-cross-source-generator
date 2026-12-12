# out-runner report

## Description

Sinh mới hoặc tái tạo file dashboard offline `report.html` từ thư mục kết quả của một job đã chạy trước đó (đọc từ `summary.json`, `metrics.csv`, `job_config.json`).

## Command Syntax

```text
out-runner [--log-level LOG_LEVEL] report --dir DIR
```

## Parameters

| Parameter | Type | Required | Default | Description | Example |
|---|---|---|---|---|---|
| `--dir` | string | Yes | — | Đường dẫn thư mục job trong container chứa `summary.json` | `/data/reports/p11_load_bhxh_10vu_120s` |

## Environment Variables

Command `report` không yêu cầu biến môi trường nào.

## Examples

```bash
docker exec synthetic-v2-out-out-runner-1 out-runner report \
  --dir /data/reports/p11_load_bhxh_10vu_120s
```

## Output Example

### Terminal Output

```json
{
  "status": "ok",
  "report_html": "/data/reports/p11_load_bhxh_10vu_120s/report.html"
}
```

### Generated File

- File `./out_reports/<job_id>/report.html` (HTML độc lập kèm biểu đồ SVG inline, mở trực tiếp trên trình duyệt không cần Internet).
