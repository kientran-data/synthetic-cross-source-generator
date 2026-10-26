# Synthetic Cross-Source Data Generator

## 1. Tổng quan dự án

Dự án xây dựng hệ thống **sinh dữ liệu giả lập (Synthetic Data Generator)** cho 4 nguồn dữ liệu, phục vụ kiểm thử liên kết định danh, truy vấn JOIN và xử lý dữ liệu đa nguồn.

### Các nguồn dữ liệu

| Nguồn | Số trường |
|---|---:|
| Bảo hiểm xã hội (BHXH) | 22 |
| Viễn thông (Telecom) | 21 |
| Đăng ký phương tiện (Vehicle Registration) | 20 |
| Camera AI | 16 |
| **Tổng cộng** | **79** |

### Công nghệ sử dụng

- **Python:** Xây dựng logic sinh dữ liệu.
- **Jupyter Notebook:** Phát triển, thực thi và kiểm thử từng bước.
- **CSV:** Xuất dữ liệu giả lập.
- **PostgreSQL:** Lưu trữ và thực hiện truy vấn dữ liệu.

## 2. Mục tiêu

Hệ thống cần đáp ứng:

- Sinh dữ liệu giả lập theo các tham số cấu hình.
- Đảm bảo tính nhất quán trong quan hệ giữa các nguồn.
- Kiểm soát tỷ lệ người xuất hiện đồng thời ở nhiều nguồn (Overlap).
- Cho phép thay đổi tham số mà không phải sửa logic sinh dữ liệu.
- Xuất dữ liệu ra CSV và PostgreSQL.
- Có dữ liệu Ground Truth độc lập để kiểm thử tính chính xác của các phép liên kết.

## 3. Kiến trúc hệ thống

**Luồng xử lý dự kiến:**

1. **Input Configuration:** Nhận và kiểm tra 5 tham số đầu vào.
2. **Ground Truth Generation:** Sinh thực thể Person, Vehicle, Camera và các quan hệ nghiệp vụ.
3. **Relationship Assignment:** Phân bổ quan hệ giữa các thực thể theo tỷ lệ Overlap.
4. **Source Data Generation:** Sinh dữ liệu cho 4 nguồn theo cấu trúc quy định.
5. **Data Export:** Xuất dữ liệu ra CSV và nạp vào PostgreSQL.
6. **Validation:** Kiểm tra số lượng, quan hệ và tỷ lệ thực tế so với cấu hình.

**Nguyên tắc:** Ground Truth chỉ phục vụ quá trình sinh dữ liệu và đánh giá kết quả. Không đưa mã định danh Ground Truth vào dữ liệu cung cấp cho bộ máy Matching.

## 4. Cấu hình tham số đầu vào

### 4.1. Danh sách tham số MVP

| Tham số | Mô tả |
|---|---|
| `total_persons` | Tổng số người giả lập |
| `total_vehicles` | Tổng số phương tiện giả lập |
| `total_cameras` | Tổng số thiết bị camera giả lập |
| `bhxh_telecom_overlap_rate` | Tỷ lệ người có cả hồ sơ BHXH và đăng ký thuê bao |
| `bhxh_vehicle_overlap_rate` | Tỷ lệ người có cả hồ sơ BHXH và đứng tên phương tiện |

### 4.2. Quy tắc tính tỷ lệ Overlap

Hai tỷ lệ Overlap được tính trên **tổng số Person**.

Ví dụ cấu hình:

| Tham số | Giá trị |
|---|---:|
| Tổng người | 1.000 |
| Tổng xe | 300 |
| Tổng camera | 20 |
| BHXH ∩ Telecom | 40% |
| BHXH ∩ Vehicle Registration | 20% |

**Kết quả kỳ vọng:**

- Sinh 1.000 Person.
- Sinh 300 Vehicle.
- Sinh 20 Camera.
- Có 400 người xuất hiện trong cả BHXH và Telecom.
- Có 200 người vừa có BHXH vừa đứng tên ít nhất một phương tiện.

Hai nhóm Overlap có thể giao nhau. Một người có thể xuất hiện ở cả ba nguồn đăng ký.

**Các quy tắc cần chốt:** Số người chỉ xuất hiện ở từng nguồn, tỷ lệ giao cả ba nguồn, số bản ghi trên mỗi thực thể và số lượt quan sát camera.

## 5. Thiết kế dữ liệu gốc (Ground Truth)

Các thực thể chính:

| Thực thể | Ý nghĩa |
|---|---|
| Person | Một con người giả lập |
| Vehicle | Một phương tiện giả lập |
| Camera | Một thiết bị camera giả lập |
| InsuranceRecord | Hồ sơ hoặc kỳ bảo hiểm |
| Subscription | Thuê bao do người đăng ký |
| VehicleRegistration | Quan hệ đăng ký chủ xe theo thời gian |
| PlateAssignment | Quan hệ gắn biển số với xe theo thời gian |
| CameraObservation | Một lượt camera ghi nhận phương tiện |

### Nguyên tắc quan hệ

- Một Person có thể có nhiều hồ sơ BHXH.
- Một Person có thể đăng ký nhiều thuê bao.
- Một Person có thể đứng tên nhiều xe.
- Một Vehicle có thể thay đổi chủ đăng ký theo thời gian.
- Một Camera có thể ghi nhận nhiều sự kiện.
- Một CameraObservation không đồng nghĩa với việc xác định người điều khiển xe.

## 6. Định dạng đầu ra

### CSV

Dự kiến xuất dữ liệu của 4 nguồn:

- `bhxh.csv`
- `telecom.csv`
- `vehicle_registration.csv`
- `camera_observation.csv`

Dữ liệu Ground Truth và thông tin phục vụ kiểm thử được lưu riêng.

### PostgreSQL

Dữ liệu sẽ được nạp vào PostgreSQL để:

- Kiểm tra cấu trúc và tính hợp lệ.
- Thực hiện truy vấn JOIN giữa các nguồn.
- Kiểm tra quan hệ và lịch sử dữ liệu.
- Đối chiếu kết quả với Ground Truth thông qua bộ kiểm thử độc lập.

## 7. Kiểm thử và đánh giá

| Hạng mục | Điều kiện kỳ vọng |
|---|---|
| Person | Đúng `total_persons` |
| Vehicle | Đúng `total_vehicles` |
| Camera | Đúng `total_cameras` |
| BHXH–Telecom Overlap | Đạt tỷ lệ cấu hình |
| BHXH–Vehicle Overlap | Đạt tỷ lệ cấu hình |
| Quan hệ | Không có liên kết sai ngoài các tình huống lỗi được chủ động thiết kế |
| Dữ liệu nguồn | Tuân thủ Data Contract |
| Ground Truth | Không rò rỉ vào dữ liệu Matching |

Các kết quả kiểm thử cần được ghi nhận dưới dạng **Expected / Actual / PASS / FAIL** sau khi thực thi.

## 8. Tiến độ triển khai

- [x] Xác định phạm vi MVP gồm 5 tham số.
- [x] Thống nhất cách tính Overlap trên tổng số Person trong thiết kế hiện tại.
- [x] Xác định kiến trúc xử lý dự kiến.
- [ ] Hoàn thiện các quy tắc mặc định còn thiếu.
- [ ] Xây dựng và kiểm thử Input Configuration.
- [ ] Sinh Ground Truth.
- [ ] Phân bổ quan hệ giữa các nguồn.
- [ ] Sinh dữ liệu 4 nguồn.
- [ ] Xuất dữ liệu CSV.
- [ ] Lưu dữ liệu vào PostgreSQL.
- [ ] Kiểm thử số lượng, tỷ lệ và tính nhất quán.

**Trạng thái:** Đang thiết kế MVP, chưa hoàn thành code hoặc kiểm thử chạy thực tế. Các quy tắc nghiệp vụ chưa chốt cần được xác nhận trước khi triển khai.