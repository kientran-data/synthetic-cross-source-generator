# IN — HTTP API Reference

Image: `kientn2003/api-host:v2` · [OUT CLI Reference](./API_OUT.md)

## 1. API list

| API | Method & path | Host port | Purpose |
|---|---|---:|---|
| BHXH | `GET /api/v1/bhxh` | 8001 | Truy vấn hồ sơ BHXH |
| Camera | `GET /api/v1/camera/observations` | 8002 | Truy vấn lượt nhận diện phương tiện |
| Telecom / Vehicle | `GET /api/v1/batches` | 8003 / 8004 | Danh sách batch |
| Telecom / Vehicle | `GET /api/v1/batches/{batch_id}` | 8003 / 8004 | Metadata của batch |
| Telecom / Vehicle | `GET /api/v1/batches/{batch_id}/download` | 8003 / 8004 | Tải file dữ liệu |
| All services | `GET /health` | 8001–8004 | Kiểm tra kết nối nguồn dữ liệu |
| All services | `GET /live` | 8001–8004 | Kiểm tra process đang chạy |

Các port trên là mặc định theo tài liệu API được cung cấp. Nếu `.env.in` đặt 18001–18004 hoặc giá trị khác, dùng port thực tế. Telecom/Vehicle HTTP API cần profile `batch`. Khi deploy lần đầu, cần nạp PostgreSQL và upload batch/manifest lên RustFS trước khi truy xuất dữ liệu.

## 2. Authentication

Trong `.env.in`, danh sách token được truyền dưới dạng **chuỗi JSON**, không phải kiểu array của ENV. Mỗi token hợp lệ dài ít nhất 16 ký tự ASCII theo tài liệu hiện tại.

```dotenv
BHXH_AUTH_TOKENS=["CHANGE_ME_BHXH_TOKEN_PRIMARY","CHANGE_ME_BHXH_TOKEN_SECONDARY"]
CAMERA_AUTH_TOKENS=["CHANGE_ME_CAMERA_TOKEN_PRIMARY"]
BATCH_AUTH_TOKENS=["CHANGE_ME_BATCH_TOKEN_PRIMARY"]
```

Mỗi request nghiệp vụ chỉ gửi **một token** trong danh sách:

```http
Authorization: Bearer <TOKEN>
```

Các ví dụ bên dưới dùng Bash/curl. Thay các giá trị mẫu bằng cấu hình của môi trường đang chạy:

```bash
IN_HOST=127.0.0.1
BHXH_URL="http://$IN_HOST:8001"
CAMERA_URL="http://$IN_HOST:8002"
TELECOM_URL="http://$IN_HOST:8003"
VEHICLE_URL="http://$IN_HOST:8004"
BHXH_TOKEN='<BHXH_TOKEN>'
CAMERA_TOKEN='<CAMERA_TOKEN>'
BATCH_TOKEN='<BATCH_TOKEN>'
```

Không lưu token thật vào tài liệu hoặc Git. Với Postman: chọn GET, điền URL, nhập filter tại Params và chọn Bearer Token tại Authorization. `/health` và `/live` không cần token.

## 3. BHXH Query

**`GET /api/v1/bhxh`** (alias: `/query`)

Trả về JSON hồ sơ bảo hiểm từ PostgreSQL (`public.social_insurance`).

```bash
curl -sS -G "$BHXH_URL/api/v1/bhxh" \
  -H "Authorization: Bearer $BHXH_TOKEN" \
  --data-urlencode "from_date=2022-01-01" \
  --data-urlencode "page_size=1"
```

| Filter | Type | Description |
|---|---|---|
| `from_date` | date | Ngày bắt đầu đóng BHXH, từ ngày này trở đi |
| `to_date` | date | Ngày bắt đầu đóng BHXH, đến hết ngày này |
| `province` | string | Tỉnh cư trú khớp chính xác, tối đa 128 ký tự |

Phải có ít nhất một filter. Ngày theo `YYYY-MM-DD`; `from_date` không được lớn hơn `to_date`. Có thể kết hợp các filter, ví dụ `--data-urlencode "province=Tỉnh Tây Ninh"`.

### Response — 200 OK

Ví dụ minh họa cấu trúc 26 trường của bản ghi; định danh, cursor và số đếm là giá trị minh họa, không phải kết quả chạy mới.

```json
{
  "page": 1,
  "page_size": 1,
  "count": 1,
  "total_records": 2,
  "total_pages": 2,
  "has_next": true,
  "next_cursor": "<NEXT_CURSOR>",
  "data": [
    {
      "insurance_start_date": "2022-01-20",
      "medical_facility_code": "40002",
      "initial_care_facility": "Bệnh viện Đa khoa Long An (Bệnh viện Đa khoa tỉnh Long An cũ)",
      "insurance_agency_name": "Cơ quan BHXH Tỉnh Tây Ninh",
      "full_name": "Người dùng mẫu",
      "date_of_birth": "1973-02-12",
      "gender": "Nữ",
      "insurance_number": "<SYNTHETIC_INSURANCE_NUMBER>",
      "health_insurance_number": "<SYNTHETIC_INSURANCE_NUMBER>",
      "ethnicity": "Kinh",
      "residence_commune": "Phường Tân Ninh",
      "residence_province": "Tỉnh Tây Ninh",
      "residence_commune_old": "Phường 1",
      "residence_district_old": "Thành phố Tây Ninh",
      "residence_province_old": "Tỉnh Tây Ninh",
      "residence_commune_new": "Phường Tân Ninh",
      "residence_province_new": "Tỉnh Tây Ninh",
      "residence_address_old": "Số 44, Hẻm 14 Hoàng Lê Kha, Phường 1, Thành phố Tây Ninh, Tỉnh Tây Ninh",
      "residence_address_new": "Số 44, Hẻm 14 Hoàng Lê Kha, Phường Tân Ninh, Tỉnh Tây Ninh",
      "identity_document_number": "<SYNTHETIC_CCCD>",
      "identity_document_type": "CCCD",
      "nationality": "Việt Nam",
      "insurance_salary": "14900000.00",
      "occupation": "Lập trình viên",
      "employer_name": "CÔNG TY CP TẬP ĐOÀN CÔNG NGHỆ CMC",
      "employer_tax_token": "0100244112"
    }
  ]
}
```

`insurance_salary` là chuỗi số thập phân 2 chữ số; các mã định danh là string. Thứ tự: `insurance_start_date DESC`, `insurance_number ASC`, `employer_tax_token ASC`.

## 4. Camera Query

**`GET /api/v1/camera/observations`** (aliases: `/api/v2/camera/observations`, `/query`)

Trả về JSON lượt ghi nhận từ PostgreSQL (`public.camera_observations`).

```bash
curl -sS -G "$CAMERA_URL/api/v1/camera/observations" \
  -H "Authorization: Bearer $CAMERA_TOKEN" \
  --data-urlencode "camera_id=CAM_HN_PVD_01" \
  --data-urlencode "observed_at_from=2026-10-20" \
  --data-urlencode "observed_at_to=2026-10-26" \
  --data-urlencode "page_size=1"
```

| Filter | Type | Description |
|---|---|---|
| `camera_id` | string | Mã camera chính xác, tối đa 128 ký tự |
| `road_name` | string | Tên đường chính xác, tối đa 256 ký tự |
| `observed_at_from` | date / timestamp | Mốc bắt đầu, inclusive |
| `observed_at_to` | date / timestamp | Mốc kết thúc, inclusive với timestamp; trọn ngày với date |

Phải có ít nhất một filter. Date `YYYY-MM-DD` được hiểu theo `Asia/Ho_Chi_Minh`; timestamp ISO-8601 phải có timezone (ví dụ `2026-10-20T00:00:00+07:00` hoặc hậu tố `Z`). Mốc kết thúc không được trước mốc bắt đầu. Các filter có thể kết hợp.

### Response — 200 OK

Ví dụ minh họa cấu trúc 21 trường của bản ghi.

```json
{
  "page": 1,
  "page_size": 1,
  "count": 1,
  "total_records": 2,
  "total_pages": 2,
  "has_next": true,
  "next_cursor": "<NEXT_CURSOR>",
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

Timestamp trong response dùng UTC (`Z`). `image_snapshot_path` và `plate_crop_image_path` là đường dẫn synthetic, không phải file ảnh thực tế. Thứ tự: `observed_at DESC`, `observation_id ASC`.

## 5. Pagination — BHXH & Camera

| Parameter | Default | Description |
|---|---|---|
| `page` | `1` | Trang offset, số nguyên ≥ 1 |
| `page_size` | `50` | Số record/trang, từ 1 đến 100 |
| `cursor` | — | Giá trị `next_cursor` từ response trước |

**Offset:** tăng `page=2`, `page=3`... đến khi `has_next=false`.

**Cursor:** giữ nguyên bộ filter, lấy `next_cursor` thật từ response trước và gửi lại qua `cursor`; không gửi `page` cùng `cursor`.

```bash
curl -sS -G "$BHXH_URL/api/v1/bhxh" \
  -H "Authorization: Bearer $BHXH_TOKEN" \
  --data-urlencode "from_date=2022-01-01" \
  --data-urlencode "page_size=1" \
  --data-urlencode "cursor=<NEXT_CURSOR_FROM_RESPONSE>"
```

| Response field | Meaning |
|---|---|
| `page`, `page_size` | Trang hiện tại và giới hạn record/trang |
| `count` | Số record thực tế trong `data` |
| `total_records`, `total_pages` | Tổng số record khớp filter và số trang |
| `has_next`, `next_cursor` | Có trang tiếp theo hay không và cursor để lấy trang đó |
| `data` | Danh sách bản ghi; `[]` khi không có kết quả |

Ở chế độ cursor, `page`, `total_records`, `total_pages` là `null`. Không truyền tham số lạ hoặc lặp cùng tên.

## 6. Telecom & Vehicle Batch

Hai nguồn dùng cùng endpoint, khác base URL và dataset. Chọn `$TELECOM_URL` hoặc `$VEHICLE_URL`. Mọi request sử dụng `BATCH_TOKEN`.

### 6.1. List batches — `GET /api/v1/batches`

Không có query parameters. Trả danh sách manifest, mới nhất trước.

```bash
curl -sS -H "Authorization: Bearer $BATCH_TOKEN" "$TELECOM_URL/api/v1/batches"
curl -sS -H "Authorization: Bearer $BATCH_TOKEN" "$VEHICLE_URL/api/v1/batches"
```

Response mẫu (Telecom; Vehicle có cùng schema):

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

Nếu chưa có batch, danh sách có thể rỗng (`count: 0`, `batches: []`).

### 6.2. Batch metadata — `GET /api/v1/batches/{batch_id}`

`batch_id` là path parameter bắt buộc; lấy từ kết quả List. Chỉ dùng chữ/số, dấu `.`, `_`, `-`, bắt đầu bằng chữ/số, tối đa 128 ký tự và không chứa `..`.

```bash
BATCH_ID='v2-test-001' # Thay bằng batch_id thật của dataset tương ứng
curl -sS -H "Authorization: Bearer $BATCH_TOKEN" "$TELECOM_URL/api/v1/batches/$BATCH_ID"
curl -sS -H "Authorization: Bearer $BATCH_TOKEN" "$VEHICLE_URL/api/v1/batches/$BATCH_ID"
```

Response mẫu (Vehicle):

```json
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
```

`object_key`: đường dẫn S3; `size_bytes`: kích thước file; `sha256`: checksum; `created_at`: thời điểm tạo batch UTC. Tên file và MIME type nằm trong `file_name`, `content_type`.

### 6.3. Download — `GET /api/v1/batches/{batch_id}/download`

```bash
curl -f -D telecom_headers.txt -H "Authorization: Bearer $BATCH_TOKEN" \
  -o src_telecom_customers.csv "$TELECOM_URL/api/v1/batches/$BATCH_ID/download"
curl -f -D vehicle_headers.txt -H "Authorization: Bearer $BATCH_TOKEN" \
  -o src_vehicle_registrations.csv "$VEHICLE_URL/api/v1/batches/$BATCH_ID/download"
```

Đặt đúng `BATCH_ID` cho từng nguồn và tên file theo metadata (`.csv` hoặc `.csv.gz`). API trả **file stream, không phải JSON**.

```http
HTTP/1.1 200 OK
Content-Type: text/csv; charset=utf-8
Content-Disposition: attachment; filename="src_telecom_customers.csv"
Content-Length: 24716839
X-Batch-Id: v2-test-001
X-Dataset: telecom
X-Content-SHA256: c3ca69ba5fb352b0e951314262b0b3239d82f53a201371a7f9028219272d0b41
```

`Content-Length` và `X-Content-SHA256` có khi nguồn storage/manifest cung cấp. Đối chiếu SHA-256 của file tải về với header hoặc metadata:

```bash
sha256sum src_telecom_customers.csv
```

## 7. Health & Liveness

Không có parameters, không cần token.

```bash
curl -sS "$BHXH_URL/live"
curl -sS "$BHXH_URL/health"
curl -sS "$CAMERA_URL/health"
curl -sS "$TELECOM_URL/health"
curl -sS "$VEHICLE_URL/health"
```

`/live` response:

```json
{
  "status": "alive",
  "service_mode": "query",
  "source": "bhxh"
}
```
`/health` response (Query mode):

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
`/health` response (Batch mode):

```json
{
  "status": "healthy",
  "service_mode": "batch",
  "dataset": "telecom",
  "storage": "connected",
  "bucket": "synthetic-batches"
}
```
## 8. Errors

| HTTP | Meaning |
|---|---|
| `200` | Thành công, kể cả kết quả rỗng |
| `400` | `FILTER_REQUIRED` — thiếu filter bắt buộc (query) |
| `401` | `UNAUTHORIZED` — thiếu hoặc sai token |
| `404` | `BATCH_NOT_FOUND` / `BATCH_FILE_NOT_FOUND` |
| `422` | `VALIDATION_ERROR` / `INVALID_DATE_RANGE` — input không hợp lệ |
| `500` | `INTERNAL_ERROR` — lỗi nội bộ |
| `503` | `DATABASE_UNAVAILABLE`, `DATABASE_BUSY`, `QUERY_TIMEOUT`, `STORAGE_UNAVAILABLE` hoặc health chưa sẵn sàng |

Ví dụ lỗi JSON:

```json
{
  "detail": {
    "code": "VALIDATION_ERROR",
    "message": "Invalid request parameter"
  }
}
```

> Reference này được tổng hợp từ các Markdown V2 được cung cấp. Ví dụ minh họa contract; chưa chạy lại API hoặc đối chiếu source/Compose mới nhất trong lần chỉnh tài liệu này.
