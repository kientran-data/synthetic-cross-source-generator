# Synthetic Cross-Source Data Generator


## 1. Tổng quan

Hệ thống gồm các thành phần:

- **Data Generator:** Sinh dữ liệu đăng ký xe, Camera ANPR, BHXH và Viễn thông.
- **PostgreSQL:** Lưu dữ liệu đăng ký xe, Camera observations và checkpoint.
- **Vehicle Lookup API:** Tra cứu hồ sơ đăng ký xe.
- **Camera Publisher API:** Phát sự kiện Camera theo tốc độ cấu hình.
- **Camera Test Receiver:** API mẫu dùng để nhận và kiểm thử dữ liệu Camera.

Dữ liệu Ground Truth được lưu riêng, không gửi qua API nguồn.

## 2. Cấu trúc project

```text
synthetic-cross-source-generator/
├── docker-compose.yml
├── .env
├── generator/
│   └── notebooks/
│       └── generate.ipynb
├── database/
│   └── loaders/
├── services/
│   ├── vehicle_api/
│   ├── camera_publisher/
│   └── camera_test_receiver/
├── data/
│   └── reference/
└── output/
    ├── sources/
    └── ground_truth/
```

## 3. Khởi chạy

Yêu cầu Docker Desktop và Docker Compose.

Tạo file `.env` từ cấu hình mẫu, điền thông tin PostgreSQL cùng API Key trước khi khởi động.

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

Các dịch vụ:

| Service | Port |
|---|---|
| PostgreSQL | 5432 |
| Vehicle API | 8000 |
| Camera Publisher | 8001 |
| Camera Test Receiver | 8080 |

## 4. API Endpoints

**Vehicle Lookup API**

`GET http://localhost:8000/api/v1/vehicles`

Hỗ trợ tra cứu theo biển số, CCCD, thời gian tạo và phân trang. Yêu cầu header `X-API-Key`.

**Camera Publisher API**

- `POST /publisher/config`
- `POST /publisher/start`
- `POST /publisher/stop`
- `POST /publisher/reset`
- `GET /publisher/status`

Cấu hình ví dụ:

```json
{
  "target_url": "http://camera-receiver:8080/api/camera/events",
  "requests_per_second": 5,
  "records_per_request": 20
}
```

Tốc độ mục tiêu: 100 Camera observations/giây.

**Camera Test Receiver**

- `POST /api/camera/events`: Nhận từng bản ghi hoặc batch.
- `GET /received`: Xem thống kê và 5 bản ghi gần nhất.

Receiver chỉ lưu dữ liệu tạm trong RAM.
