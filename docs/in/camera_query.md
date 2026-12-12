# Camera Query API

## Description

Truy vấn dữ liệu nhận diện phương tiện từ camera AI trong bảng `public.camera_observations` theo `camera_id`, tên tuyến đường (`road_name`) và/hoặc khoảng thời gian quan sát (`observed_at`), hỗ trợ phân trang offset (`page`) và keyset (`cursor`).

## Endpoint

| Property | Value |
|---|---|
| Method | `GET` |
| Base URL | `http://127.0.0.1:8002` (env: `CAMERA_API_PORT`) |
| Endpoint | `/api/v1/camera/observations` (aliases: `/api/v2/camera/observations`, `/query`) |
| Authentication | Bearer Token (`CAMERA_AUTH_TOKENS`) |
| Content Type | `application/json` |

## Request Parameters

### Headers

| Parameter | Type | Required | Default | Description | Example |
|---|---|---|---|---|---|
| `Authorization` | string | Yes | — | Bearer Token hợp lệ trong `CAMERA_AUTH_TOKENS` | `Bearer <CAMERA_TOKEN>` |

### Query Parameters

> **Bắt buộc:** Phải truyền **ít nhất 1 filter** trong số `camera_id`, `road_name`, `observed_at_from`, `observed_at_to`. Tham số lạ hoặc trùng lặp bị từ chối (`422`). `page` và `cursor` không được truyền cùng lúc.

| Parameter | Type | Required | Default | Description | Example |
|---|---|---|---|---|---|
| `camera_id` | string | No* | — | Mã camera khớp chính xác (`camera_id = ...`), tối đa 128 ký tự | `CAM_HN_PVD_01` |
| `road_name` | string | No* | — | Tên tuyến đường khớp chính xác (`road_name = ...`), tối đa 256 ký tự | `Đường Phạm Văn Đồng` |
| `observed_at_from` | timestamp / date | No* | — | Mốc bắt đầu (`>=`). Chấp nhận ISO-8601 có timezone (VD `2026-10-20T00:00:00+07:00` hoặc `Z`) hoặc `YYYY-MM-DD` (mặc định `00:00:00` theo `Asia/Ho_Chi_Minh`) | `2026-10-20` |
| `observed_at_to` | timestamp / date | No* | — | Mốc kết thúc (`<=` với ISO-8601, hoặc trọn ngày `< next_day 00:00:00` theo `Asia/Ho_Chi_Minh` khi truyền `YYYY-MM-DD`). Phải `>= observed_at_from` | `2026-10-25` |
| `page` | integer | No | `1` | Số trang offset (`>= 1`). Không dùng chung với `cursor` | `1` |
| `page_size` | integer | No | `50` | Số bản ghi mỗi trang (`1` đến `100`) | `50` |
| `cursor` | string | No | — | Token keyset lấy từ `next_cursor` của trang trước (cùng tập filter). Không dùng chung với `page` | `eyJ2IjoxLC...` |

## Request Example

### 1. Single Filter (Time Range)

```http
GET /api/v1/camera/observations?observed_at_from=2026-10-20&observed_at_to=2026-10-26&page=1&page_size=2
Authorization: Bearer <CAMERA_TOKEN>
```

```bash
curl -sS -H "Authorization: Bearer <CAMERA_TOKEN>" \
  "http://127.0.0.1:8002/api/v1/camera/observations?observed_at_from=2026-10-20&observed_at_to=2026-10-26&page=1&page_size=2"
```

### 2. Combined Filters (Camera + Road + ISO-8601 Timezone)

```bash
curl -sS -G -H "Authorization: Bearer <CAMERA_TOKEN>" \
  --data-urlencode "camera_id=CAM_HN_PVD_01" \
  --data-urlencode "road_name=Đường Phạm Văn Đồng" \
  --data-urlencode "observed_at_from=2026-10-20T00:00:00+07:00" \
  --data-urlencode "observed_at_to=2026-10-20T23:59:59+07:00" \
  --data-urlencode "page=1" \
  --data-urlencode "page_size=50" \
  "http://127.0.0.1:8002/api/v1/camera/observations"
```

### 3. Cursor Pagination (Keyset)

```bash
curl -sS -G -H "Authorization: Bearer <CAMERA_TOKEN>" \
  --data-urlencode "observed_at_from=2026-10-20" \
  --data-urlencode "page_size=50" \
  --data-urlencode "cursor=<NEXT_CURSOR_FROM_PREVIOUS_RESPONSE>" \
  "http://127.0.0.1:8002/api/v1/camera/observations"
```

## Response Example

```json
{
  "page": 1,
  "page_size": 2,
  "count": 1,
  "total_records": 50000,
  "total_pages": 25000,
  "has_next": true,
  "next_cursor": "eyJ2IjoxLCJzIjoiYTk4OGMzZjEzM2U4ODMwMWQwNGUzYzU3IiwiayI6WyIyMDI2LTEwLTE5VDIzOjAwOjAyWiIsIk9CUzAwMDAwMDEiXX0",
  "data": [
    {
      "observation_id": "OBS0000001",
      "camera_id": "CAM_HN_PVD_01",
      "location_code": "LOC_CAM_0001",
      "camera_name": "Camera AI - Đường Phạm Văn Đồng - CAM_HN_PVD_01",
      "road_name": "Đường Phạm Văn Đồng",
      "province_name": "Thành phố Hà Nội",
      "latitude": 21.0736764,
      "longitude": 105.7858406,
      "observed_at": "2026-10-19T23:00:02Z",
      "detected_plate_number": "22AN38150",
      "detected_plate_color": "Trắng",
      "detected_vehicle_type": "Xe máy",
      "confidence_score": 0.923,
      "speed_kph": 39.3,
      "lane_number": 1,
      "image_snapshot_path": "synthetic://camera-ai/2026/10/20/CAM_HN_PVD_01/OBS0000001/frame.jpg",
      "observation_direction": "Bắc → Nam",
      "camera_location_address": "Đường Phạm Văn Đồng, Thành phố Hà Nội",
      "camera_managing_agency": "Trung tâm điều khiển giao thông - Phòng Cảnh sát giao thông - Công an thành phố Hà Nội",
      "source_updated_at": "2026-10-19T23:02:42Z",
      "plate_crop_image_path": "synthetic://camera-ai/2026/10/20/CAM_HN_PVD_01/OBS0000001/plate_crop.jpg"
    }
  ]
}
```

## Response Fields

### Envelope Fields

| Field | Type | Description |
|---|---|---|
| `page` | integer \| null | Số trang hiện tại (`null` khi dùng `cursor`) |
| `page_size` | integer | Kích thước trang đã áp dụng |
| `count` | integer | Số bản ghi trong `data` |
| `total_records` | integer \| null | Tổng số bản ghi khớp filter (`null` khi dùng `cursor`) |
| `total_pages` | integer \| null | Tổng số trang (`null` khi dùng `cursor`) |
| `has_next` | boolean | `true` nếu còn trang kế tiếp |
| `next_cursor` | string \| null | Cursor để gọi trang tiếp theo (`null` ở trang cuối) |
| `data` | array\<object\> | Danh sách bản ghi Camera (sắp xếp theo `observed_at DESC`, `observation_id ASC`) |

### Record Fields (`data[]` — 21 fields)

| Field | Type | Description |
|---|---|---|
| `observation_id` | string | Mã định danh duy nhất của lần ghi nhận |
| `camera_id` | string | Mã camera AI |
| `location_code` | string | Mã vị trí lắp đặt camera |
| `camera_name` | string | Tên mô tả camera |
| `road_name` | string | Tên tuyến đường |
| `province_name` | string | Tỉnh/Thành phố đặt camera |
| `latitude` | number | Vĩ độ |
| `longitude` | number | Kinh độ |
| `observed_at` | string | Thời điểm ghi nhận (ISO-8601 UTC, kết thúc bằng `Z`) |
| `detected_plate_number` | string | Biển số xe nhận diện được (đã chuẩn hóa, không dấu phân cách) |
| `detected_plate_color` | string | Màu biển số |
| `detected_vehicle_type` | string | Loại phương tiện nhận diện |
| `confidence_score` | number | Độ tin cậy nhận diện (`0.0` – `1.0`) |
| `speed_kph` | number | Tốc độ ước tính (km/h) |
| `lane_number` | integer | Số làn đường |
| `image_snapshot_path` | string | Đường dẫn ảnh toàn cảnh |
| `observation_direction` | string | Hướng di chuyển của phương tiện |
| `camera_location_address` | string | Địa chỉ đặt camera |
| `camera_managing_agency` | string | Đơn vị quản lý camera |
| `source_updated_at` | string | Thời điểm cập nhật bản ghi nguồn (ISO-8601 UTC) |
| `plate_crop_image_path` | string | Đường dẫn ảnh cắt vùng biển số |

## Status Codes

| Status Code | Description |
|---|---|
| `200` | Truy vấn thành công |
| `400` | `FILTER_REQUIRED` — Không truyền bất kỳ filter nào |
| `401` | `UNAUTHORIZED` — Thiếu hoặc sai Bearer Token |
| `422` | `VALIDATION_ERROR` hoặc `INVALID_DATE_RANGE` — Sai định dạng timestamp/date, `observed_at_from > observed_at_to`, tham số lạ/trùng hoặc cursor không hợp lệ |
| `500` | `INTERNAL_ERROR` — Lỗi nội bộ không mong muốn |
| `503` | `DATABASE_UNAVAILABLE`, `DATABASE_BUSY` hoặc `QUERY_TIMEOUT` — PostgreSQL tạm gián đoạn, hết pool hoặc vượt statement timeout |
