# BHXH Query API

## Description

Truy vấn danh sách hồ sơ bảo hiểm xã hội từ bảng `public.social_insurance` theo khoảng ngày tham gia bảo hiểm và/hoặc tỉnh cư trú, hỗ trợ phân trang offset (`page`) và keyset (`cursor`).

## Endpoint

| Property | Value |
|---|---|
| Method | `GET` |
| Base URL | `http://127.0.0.1:8001` (env: `BHXH_API_PORT`) |
| Endpoint | `/api/v1/bhxh` (alias: `/query`) |
| Authentication | Bearer Token (`BHXH_AUTH_TOKENS`) |
| Content Type | `application/json` |

## Request Parameters

### Headers

| Parameter | Type | Required | Default | Description | Example |
|---|---|---|---|---|---|
| `Authorization` | string | Yes | — | Bearer Token hợp lệ trong `BHXH_AUTH_TOKENS` | `Bearer <BHXH_TOKEN>` |

### Query Parameters

> **Bắt buộc:** Phải truyền **ít nhất 1 filter** trong số `from_date`, `to_date`, `province`. Tham số lạ hoặc trùng lặp sẽ bị từ chối (`422`). `page` và `cursor` không được truyền cùng lúc.

| Parameter | Type | Required | Default | Description | Example |
|---|---|---|---|---|---|
| `from_date` | date | No* | — | Ngày bắt đầu (`insurance_start_date >= from_date`), format `YYYY-MM-DD` | `2020-01-01` |
| `to_date` | date | No* | — | Ngày kết thúc (`insurance_start_date <= to_date`), format `YYYY-MM-DD`, phải `>= from_date` | `2026-12-31` |
| `province` | string | No* | — | Tên tỉnh/thành cư trú khớp chính xác (`residence_province = province`), tối đa 128 ký tự | `Tỉnh Tây Ninh` |
| `page` | integer | No | `1` | Số trang offset (`>= 1`). Không dùng chung với `cursor` | `1` |
| `page_size` | integer | No | `50` | Số bản ghi mỗi trang (`1` đến `100`) | `50` |
| `cursor` | string | No | — | Token keyset lấy từ `next_cursor` của trang trước (phải giữ nguyên đúng các filter). Không dùng chung với `page` | `eyJ2IjoxLC...` |

## Request Example

### 1. Single Filter (Date)

```http
GET /api/v1/bhxh?from_date=2022-01-01&page=1&page_size=2
Authorization: Bearer <BHXH_TOKEN>
```

```bash
curl -sS -H "Authorization: Bearer <BHXH_TOKEN>" \
  "http://127.0.0.1:8001/api/v1/bhxh?from_date=2022-01-01&page=1&page_size=2"
```

### 2. Combined Filters (Date Range + Province)

```bash
curl -sS -G -H "Authorization: Bearer <BHXH_TOKEN>" \
  --data-urlencode "from_date=2020-01-01" \
  --data-urlencode "to_date=2026-12-31" \
  --data-urlencode "province=Tỉnh Tây Ninh" \
  --data-urlencode "page=1" \
  --data-urlencode "page_size=50" \
  "http://127.0.0.1:8001/api/v1/bhxh"
```

### 3. Cursor Pagination (Keyset)

```bash
curl -sS -G -H "Authorization: Bearer <BHXH_TOKEN>" \
  --data-urlencode "from_date=2022-01-01" \
  --data-urlencode "page_size=50" \
  --data-urlencode "cursor=<NEXT_CURSOR_FROM_PREVIOUS_RESPONSE>" \
  "http://127.0.0.1:8001/api/v1/bhxh"
```

## Response Example

```json
{
  "page": 1,
  "page_size": 2,
  "count": 1,
  "total_records": 42099,
  "total_pages": 21050,
  "has_next": true,
  "next_cursor": "eyJ2IjoxLCJzIjoiOGI0YmQ1YTk1ZmJlNzA5MTQ3NTJmZDExIiwiayI6WyIyMDIyLTAxLTIwIiwiNzIwODk3NzAxNSIsIjAxMDAyNDQxMTIiXX0",
  "data": [
    {
      "insurance_start_date": "2022-01-20",
      "medical_facility_code": "40002",
      "initial_care_facility": "Bệnh viện Đa khoa Long An (Bệnh viện Đa khoa tỉnh Long An cũ)",
      "insurance_agency_name": "Cơ quan BHXH Tỉnh Tây Ninh",
      "full_name": "Ngô Thảo Hồng",
      "date_of_birth": "1973-02-12",
      "gender": "Nữ",
      "insurance_number": "7208977015",
      "health_insurance_number": "7208977015",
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
      "identity_document_number": "072173355187",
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

> Lưu ý: Khi truy vấn ở chế độ `cursor`, các trường `page`, `total_records` và `total_pages` trả về `null` để tránh chạy `COUNT(*)` trên bảng lớn.

## Response Fields

### Envelope Fields

| Field | Type | Description |
|---|---|---|
| `page` | integer \| null | Số trang hiện tại (`null` khi dùng `cursor`) |
| `page_size` | integer | Kích thước trang đã áp dụng |
| `count` | integer | Số bản ghi thực tế trong `data` |
| `total_records` | integer \| null | Tổng số bản ghi khớp filter (`null` khi dùng `cursor`) |
| `total_pages` | integer \| null | Tổng số trang (`null` khi dùng `cursor`) |
| `has_next` | boolean | `true` nếu còn trang kế tiếp |
| `next_cursor` | string \| null | Cursor để gọi trang tiếp theo (`null` ở trang cuối) |
| `data` | array\<object\> | Danh sách bản ghi BHXH (sắp xếp theo `insurance_start_date DESC`, `insurance_number ASC`, `employer_tax_token ASC`) |

### Record Fields (`data[]` — 26 fields)

| Field | Type | Description |
|---|---|---|
| `insurance_start_date` | string | Ngày bắt đầu kỳ đóng BHXH (`YYYY-MM-DD`) |
| `medical_facility_code` | string | Mã cơ sở khám chữa bệnh ban đầu |
| `initial_care_facility` | string | Tên cơ sở khám chữa bệnh ban đầu |
| `insurance_agency_name` | string | Tên cơ quan BHXH quản lý |
| `full_name` | string | Họ và tên người tham gia |
| `date_of_birth` | string | Ngày sinh (`YYYY-MM-DD`) |
| `gender` | string | Giới tính |
| `insurance_number` | string | Mã số BHXH |
| `health_insurance_number` | string | Mã số BHYT |
| `ethnicity` | string | Dân tộc |
| `residence_commune` | string | Xã/Phường cư trú hiện hành |
| `residence_province` | string | Tỉnh/Thành cư trú hiện hành |
| `residence_commune_old` | string | Xã/Phường theo địa giới cũ |
| `residence_district_old` | string | Quận/Huyện theo địa giới cũ |
| `residence_province_old` | string | Tỉnh/Thành theo địa giới cũ |
| `residence_commune_new` | string | Xã/Phường theo địa giới mới |
| `residence_province_new` | string | Tỉnh/Thành theo địa giới mới |
| `residence_address_old` | string | Địa chỉ đầy đủ theo địa giới cũ |
| `residence_address_new` | string | Địa chỉ đầy đủ theo địa giới mới |
| `identity_document_number` | string | Số giấy tờ định danh (CCCD) |
| `identity_document_type` | string | Loại giấy tờ định danh |
| `nationality` | string | Quốc tịch |
| `insurance_salary` | string | Mức lương đóng BHXH (VND, chuỗi số thập phân 2 chữ số) |
| `occupation` | string | Nghề nghiệp |
| `employer_name` | string | Tên đơn vị sử dụng lao động |
| `employer_tax_token` | string | Mã số thuế doanh nghiệp |

## Status Codes

| Status Code | Description |
|---|---|
| `200` | Truy vấn thành công (trả về `data: []` nếu vượt quá trang cuối hoặc không có bản ghi khớp) |
| `400` | `FILTER_REQUIRED` — Không truyền bất kỳ filter nào |
| `401` | `UNAUTHORIZED` — Thiếu hoặc sai Bearer Token |
| `422` | `VALIDATION_ERROR` hoặc `INVALID_DATE_RANGE` — Sai định dạng ngày, `from_date > to_date`, tham số lạ/trùng, sai `page`/`page_size`/`cursor` |
| `500` | `INTERNAL_ERROR` — Lỗi nội bộ không mong muốn |
| `503` | `DATABASE_UNAVAILABLE`, `DATABASE_BUSY` hoặc `QUERY_TIMEOUT` — PostgreSQL tạm gián đoạn, hết pool hoặc vượt statement timeout |
