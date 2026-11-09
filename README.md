# Synthetic Cross-Source Data Generator

Hệ thống sinh dữ liệu giả lập đa nguồn (Cross-Source Synthetic Data Generator), lưu trữ PostgreSQL/MongoDB và cung cấp các dịch vụ API tra cứu phương tiện, phát luồng sự kiện Camera AI và Webhook tiếp nhận dữ liệu.

---

## 1. Kiến trúc hệ thống

```mermaid
flowchart LR
    GEN["Data Generator<br/>(Jupyter Notebook)"] -->|CSV Export| CSV["output/sources/*.csv"]
    CSV -->|Loaders COPY| PG[(PostgreSQL<br/>5432)]
    
    PG -->|SQL Query| V_API["Vehicle Lookup API<br/>(:8000)"]
    PG -->|SQL Query| CQ_API["Camera Query API<br/>(:8002)"]
    PG -->|Bounded Batches| PUB["Camera Publisher API<br/>(:8001)"]
    
    PUB -->|HTTP POST /api/camera/events| WH["Camera Webhook API<br/>(:8080)"]
    
    WH -.->|Mode: memory| RAM["Bounded RAM Cache<br/>(FIFO Eviction)"]
    WH -.->|Mode: mongo| MONGO[(MongoDB :27017<br/>Collection: camera_events)]
```

### Các thành phần chính:

1. **Data Generator (`generator/notebooks/generate.ipynb`):**
   - Sinh dữ liệu synthetic đa nguồn: Dân cư (Person Master), Đăng ký phương tiện (Vehicle Registration), Bảo hiểm xã hội (BHXH), Viễn thông (Telecom) và Quan sát camera giao thông (Camera AI).
   - Xuất dữ liệu ra các file CSV chuẩn hóa trong `output/sources/` và `output/ground_truth/`.

2. **PostgreSQL (Port 5432):**
   - Lưu trữ dữ liệu hồ sơ đăng ký xe (`vehicle_registrations`), sự kiện camera (`camera_observations`) và trạng thái tiến trình phát (`camera_publisher_state`).

3. **Vehicle Lookup API (Port 8000):**
   - Tra cứu hồ sơ đăng ký xe theo biển số, CCCD chủ xe, khoảng thời gian đăng ký và hỗ trợ phân trang. Xác thực qua header `X-API-Key`.

4. **Camera Publisher API (Port 8001):**
   - Đọc dữ liệu từ `camera_observations` theo thứ tự thời gian (`source_updated_at`, `observation_id`), chia thành các batch nhỏ và phát tới Webhook receiver theo tốc độ cấu hình.
   - Hỗ trợ quản lý checkpoint, retry lỗi tạm thời, xác thực `X-Admin-Key` và cơ chế replay dữ liệu từ đầu sang MongoDB.

5. **Camera Query API (Port 8002):**
   - Truy vấn lịch sử sự kiện camera quan sát từ PostgreSQL theo mã camera, khoảng thời gian và phân trang. Xác thực qua header `X-API-Key`.

6. **Camera Webhook API (Port 8080):**
   - Tiếp nhận luồng sự kiện camera từ Publisher qua endpoint `POST /api/camera/events` (hỗ trợ cả bản ghi đơn lẻ và batch).
   - Hỗ trợ 2 chế độ lưu trữ: **In-Memory (RAM)** và **MongoDB**. Xác thực tùy chọn qua Bearer Token.

7. **MongoDB (Port 27017, Optional):**
   - Lưu trữ bền vững các sự kiện camera đã nhận từ Webhook. Sử dụng `observation_id` làm khóa duy nhất `_id` để chống ghi trùng lặp tự nhiên.

---

## 2. Cấu trúc thư mục

```text
synthetic-cross-source-generator/
├── docker-compose.yml              # Khai báo các dịch vụ Docker (PostgreSQL, MongoDB, APIs)
├── .env.example                    # Cấu hình môi trường mẫu
├── .env                            # Cấu hình môi trường thực tế (chứa secret)
├── README.md                       # Tài liệu hướng dẫn sử dụng và vận hành
├── scripts/                        # Các script quản trị và chuyển đổi môi trường
│   ├── switch_storage_mode.sh      # Chuyển đổi giữa chế độ RAM và MongoDB
│   └── replay_to_mongo.sh          # Replay dữ liệu từ PostgreSQL vào MongoDB
├── generator/                      # Notebook và script sinh dữ liệu
│   ├── notebooks/
│   │   └── generate.ipynb
│   └── data/reference/             # Dữ liệu tham chiếu chuẩn (địa chỉ, nghề nghiệp, xe...)
├── database/                       # Notebooks nạp dữ liệu vào PostgreSQL
│   └── loaders/
│       ├── load_camera_observation.ipynb
│       └── load_vehicle_registration.ipynb
├── services/                       # Source code các dịch vụ backend
│   ├── camera_publisher/           # Dịch vụ phát sự kiện camera (:8001)
│   ├── camera_query_api/           # Dịch vụ truy vấn camera (:8002)
│   ├── camera_webhook_api/         # Dịch vụ webhook tiếp nhận camera (:8080)
│   └── vehicle_api/                # Dịch vụ tra cứu hồ sơ phương tiện (:8000)
└── output/                         # Thư mục chứa dữ liệu CSV đầu ra
    ├── sources/
    └── ground_truth/
```

---

## 3. Cài đặt và Khởi chạy

### Bước 1: Chuẩn bị file cấu hình môi trường

Sao chép file `.env.example` thành `.env` và cập nhật các mật khẩu, secret key theo nhu cầu:

```bash
cp .env.example .env
```

### Bước 2: Khởi động hệ thống với Docker Compose

Kiểm tra cú pháp cấu hình và khởi động các container cơ sở:

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

Danh sách các cổng dịch vụ mặc định:

| Service | Container Name | Port nội bộ | Port máy chủ | Mô tả |
|:---|:---|:---:|:---:|:---|
| **PostgreSQL** | `synthetic-postgres` | 5432 | `5432` | CSDL nguồn chính |
| **Vehicle API** | `vehicle-api` | 8000 | `8000` | API tra cứu xe |
| **Camera Publisher** | `camera-publisher` | 8001 | `8001` | API phát sự kiện |
| **Camera Query API** | `camera-query-api` | 8002 | `8002` | API truy vấn camera |
| **Camera Webhook API** | `camera-webhook-api` | 8080 | `8080` | Webhook tiếp nhận sự kiện |
| **MongoDB (Optional)** | `synthetic-mongodb` | 27017 | `27017` | CSDL NoSQL lưu sự kiện |

---

## 4. Quản lý Chế độ Lưu trữ: RAM vs MongoDB

Camera Webhook API hỗ trợ 2 chế độ lưu trữ:

### Chế độ 1: In-Memory (RAM Mode) — Mặc định

* **Đặc điểm:** Không cần chạy MongoDB, tiết kiệm tối đa tài nguyên máy chủ.
* **Giới hạn bộ nhớ & FIFO Eviction:**
  * Giữ tối đa `MEMORY_MAX_SEEN_IDS` (mặc định: `10000`) ID sự kiện gần nhất trong hàng đợi FIFO để kiểm tra trùng lặp tạm thời.
  * Khi danh sách vượt quá ngưỡng, ID cũ nhất sẽ bị đẩy ra ngoài (`evicted_ids`).
  * Chỉ lưu **5 payload đầy đủ gần nhất** trong bộ nhớ để phục vụ xem nhanh qua endpoint `/received`.
  * **Lưu ý:** Dữ liệu RAM chỉ mang tính tạm thời và sẽ mất khi restart container Webhook.

### Chế độ 2: MongoDB Mode

* **Đặc điểm:** Lưu trữ bền vững toàn bộ sự kiện vào collection `camera_events` của MongoDB.
* **Chống trùng lặp:** Tự động sử dụng `observation_id` làm trường `_id` trong MongoDB. Khi Publisher gửi lại hoặc retry một batch, MongoDB sẽ bỏ qua các bản ghi đã tồn tại mà không phát sinh lỗi hay tạo bản ghi trùng lặp.

### Cách chuyển đổi an toàn giữa 2 chế độ

Project cung cấp script [`scripts/switch_storage_mode.sh`](scripts/switch_storage_mode.sh) tương thích Windows Git Bash / Linux / macOS:

#### Bật MongoDB Mode:
```bash
./scripts/switch_storage_mode.sh mongo
```
Script sẽ:
1. Cập nhật `.env` (`COMPOSE_PROFILES=mongo`, `WEBHOOK_STORAGE_MODE=mongo`).
2. Khởi động container `synthetic-mongodb` và chờ kiểm tra healthcheck hoàn tất.
3. Recreate container `camera-webhook-api` ở chế độ kết nối MongoDB.
4. Kiểm tra endpoint `/health` trả về `storage: mongodb`.

#### Tắt MongoDB và chuyển về RAM Mode:
```bash
./scripts/switch_storage_mode.sh memory
```
Script sẽ:
1. Tạm dừng Camera Publisher để tránh mất mát các request đang gửi dở dang.
2. Cập nhật `.env` (`COMPOSE_PROFILES=`, `WEBHOOK_STORAGE_MODE=memory`).
3. Dừng container `synthetic-mongodb`. **(Lưu ý: Volume `mongo_data` vẫn được giữ nguyên vẹn, không hề bị xóa dữ liệu)**.
4. Recreate container `camera-webhook-api` ở chế độ RAM.
5. Kiểm tra endpoint `/health` trả về `storage: memory`.

---

## 5. Cơ chế Replay dữ liệu sang MongoDB

### Tại sao cần Replay?

1. **Dữ liệu RAM là tạm thời:** Các sự kiện đã gửi trong chế độ RAM không tự động chuyển vào MongoDB.
2. **PostgreSQL đã lưu Checkpoint:** Khi chạy ở chế độ RAM, Publisher đã cập nhật con trỏ `cursor_observation_id` và `sent_count`.
3. **MongoDB không tự có dữ liệu lịch sử:** Khi bạn chuyển sang MongoDB, nếu Publisher tiếp tục chạy, nó chỉ gửi các sự kiện tiếp theo từ vị trí checkpoint trở đi.

### Cách thực hiện Replay từ PostgreSQL sang MongoDB

Trước khi replay, đảm bảo Webhook đang chạy ở Mongo mode (`./scripts/switch_storage_mode.sh mongo`).

Bạn có thể kích hoạt replay bằng 1 trong 2 cách:

#### Cách 1: Sử dụng script quản trị (Khuyến nghị)
```bash
./scripts/replay_to_mongo.sh
```
Hoặc bỏ qua bước xác nhận interactive:
```bash
./scripts/replay_to_mongo.sh --confirm
```

#### Cách 2: Gọi trực tiếp API
Gửi HTTP POST tới Publisher API kèm header `X-Admin-Key`:

```bash
curl -X POST http://localhost:8001/publisher/replay \
  -H "Content-Type: application/json" \
  -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" \
  -d '{"confirm": true}'
```

* **Cơ chế an toàn của Replay:**
  * Endpoint sẽ tự động kiểm tra Webhook `/health`. Nếu Webhook vẫn đang ở chế độ `memory` hoặc MongoDB chưa sẵn sàng, request sẽ bị từ chối với mã lỗi `409 Conflict`.
  * Yêu cầu bắt buộc `confirm: true` để tránh vô tình chạy lại toàn bộ dữ liệu.
  * Khi được xác nhận, Publisher sẽ đưa checkpoint về đầu (`NULL`) và bắt đầu gửi lại toàn bộ dữ liệu từ PostgreSQL.
  * Tại Webhook, nhờ MongoDB sử dụng `_id = observation_id`, các bản ghi đã có sẵn sẽ được nhận diện là duplicate và bỏ qua an toàn, không sinh duplicate records.

---

## 6. Hướng dẫn sử dụng API

### 6.1. Camera Webhook API (Port 8080)

* **Kiểm tra trạng thái dịch vụ & chế độ lưu trữ:**
  ```bash
  curl http://localhost:8080/health
  ```
  *Phản hồi mẫu (RAM mode):* `{"status": "ok", "storage": "memory"}`  
  *Phản hồi mẫu (Mongo mode):* `{"status": "ok", "storage": "mongodb"}`

* **Xem thống kê dữ liệu đã nhận:**
  ```bash
  curl http://localhost:8080/received
  ```

* **Gửi sự kiện camera thủ công (Event Ingestion):**
  ```bash
  curl -X POST http://localhost:8080/api/camera/events \
    -H "Content-Type: application/json" \
    -H "Idempotency-Key: OBS0000001" \
    -H "Authorization: Bearer $CAMERA_WEBHOOK_BEARER_TOKEN" \
    -d '{
      "observation_id": "OBS0000001",
      "camera_id": "CAM_HN_PVD_01",
      "location_code": "LOC_CAM_0001",
      "camera_name": "Camera AI - Đường Phạm Văn Đồng",
      "road_name": "Đường Phạm Văn Đồng",
      "province_name": "Thành phố Hà Nội",
      "latitude": 21.045,
      "longitude": 105.783,
      "observed_at": "20-10-2026 06:00:02",
      "detected_plate_number": "30A12345",
      "detected_plate_color": "Trắng",
      "detected_vehicle_type": "Ô tô",
      "confidence_score": 0.985,
      "speed_kph": 45.2,
      "lane_number": 1,
      "image_snapshot_path": "synthetic://camera-ai/2026/10/20/CAM_HN_PVD_01/OBS0000001/frame.jpg",
      "observation_direction": "Bắc → Nam",
      "camera_location_address": "Phạm Văn Đồng, Cầu Giấy, Hà Nội",
      "camera_managing_agency": "Công an Thành phố Hà Nội",
      "source_updated_at": "20-10-2026 06:00:50",
      "plate_crop_image_path": "synthetic://camera-ai/2026/10/20/CAM_HN_PVD_01/OBS0000001/plate_crop.jpg"
    }'
  ```

---

### 6.2. Camera Publisher API (Port 8001)

Tất cả các endpoint quản trị Publisher yêu cầu header `X-Admin-Key`.

* **Xem trạng thái phát và độ sẵn sàng dữ liệu nguồn:**
  ```bash
  curl -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" http://localhost:8001/publisher/status
  ```
  Trường `data_source` sẽ cho biết bảng `camera_observations` đã được import vào PostgreSQL hay chưa, số lượng bản ghi và tính hợp lệ của schema.

* **Cấu hình địa chỉ đích và tốc độ gửi:**
  ```bash
  curl -X POST http://localhost:8001/publisher/config \
    -H "Content-Type: application/json" \
    -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" \
    -d '{
      "target_url": "http://camera-webhook-api:8080/api/camera/events",
      "requests_per_second": 5,
      "records_per_request": 20
    }'
  ```
  *(Cấu hình trên tương đương tốc độ phát: 5 requests/s × 20 records/request = 100 observations/giây).*

* **Bắt đầu phát sự kiện:**
  ```bash
  curl -X POST -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" http://localhost:8001/publisher/start
  ```
  *Lưu ý:* Nếu bảng camera chưa được nạp vào PostgreSQL, endpoint sẽ trả về lỗi `503 Service Unavailable` kèm hướng dẫn nạp dữ liệu rõ ràng thay vì làm crash service.

* **Tạm dừng phát:**
  ```bash
  curl -X POST -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" http://localhost:8001/publisher/stop
  ```

* **Đặt lại Checkpoint về ban đầu:**
  ```bash
  curl -X POST -H "X-Admin-Key: $PUBLISHER_ADMIN_KEY" http://localhost:8001/publisher/reset
  ```

---

### 6.3. Vehicle Lookup API (Port 8000)

* **Tra cứu hồ sơ phương tiện:**
  ```bash
  curl -H "X-API-Key: $VEHICLE_API_KEY" \
    "http://localhost:8000/api/v1/vehicles?plate_number=30A12345"
  ```
  Hỗ trợ các tham số lọc: `plate_number`, `owner_document_number`, `created_from`, `created_to`, `page`, `page_size`.

---

### 6.4. Camera Query API (Port 8002)

* **Truy vấn lịch sử quan sát theo camera:**
  ```bash
  curl -H "X-API-Key: $CAMERA_QUERY_API_KEY" \
    "http://localhost:8002/api/v1/camera/observations?camera_id=CAM_HN_PVD_01&page=1&page_size=50"
  ```

---

## 7. Giám sát & Vận hành

### Xem log Docker

```bash
# Xem log Camera Webhook API
docker compose logs -f camera-webhook-api

# Xem log Camera Publisher API
docker compose logs -f camera-publisher

# Xem log MongoDB
docker compose logs -f mongodb
```

### Kiểm tra dữ liệu trong MongoDB (khi bật Mongo mode)

Bạn có thể kết nối vào MongoDB bằng công cụ dòng lệnh `mongosh` qua Docker:

```bash
docker exec -it synthetic-mongodb mongosh \
  -u camera_admin -p $MONGO_INITDB_ROOT_PASSWORD \
  --authenticationDatabase admin \
  synthetic_camera
```

Một số câu lệnh hữu ích trong `mongosh`:

```javascript
// Đếm tổng số sự kiện camera đã nhận
db.camera_events.countDocuments();

// Xem 3 sự kiện mới nhất
db.camera_events.find().sort({ received_at: -1 }).limit(3).pretty();

// Xem chỉ mục (Index) đã tạo
db.camera_events.getIndexes();

// Xem thống kê từ collection webhook_stats
db.webhook_stats.find().pretty();
```
