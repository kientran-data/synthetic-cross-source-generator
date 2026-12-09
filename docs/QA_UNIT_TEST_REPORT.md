---
title: Unit Testing Report (Section 12.5 — Project Handover)
status: current
last_verified: 2026-12-09
verified_commit: fad9168
---

### 12.5. Unit Testing

#### 12.5.1. Testing Objectives

Hoạt động Unit Testing nhằm xác minh tính đúng đắn ở mức đơn vị (hàm, lớp cấu hình, parser/validator, SQL builder, bộ xử lý xác thực, định tuyến Gateway, kiểm tra manifest/checksum và logic giao dịch) của toàn bộ các dịch vụ giao nhận dữ liệu trong hệ thống `synthetic-cross-source-generator` mà không phụ thuộc vào hạ tầng ngoài (PostgreSQL, MinIO hay mạng Docker thực tế).

Các mục tiêu trọng tâm gồm:
- Xác minh toàn bộ 31 Unit Test nền tảng hiện có (BHXH Foundation, BHXH Functional, Camera Query API v2) hoạt động ổn định trong môi trường Python cô lập.
- Mở rộng phạm vi Unit Test sang 5 thành phần giao nhận lõi chưa có test trước đó: **NODE Gateway**, **Batch API**, **Batch Uploader**, **OUT Consumer**, và **OUT Persistence**.
- Xác nhận khả năng chạy toàn bộ suite (`tests/unit/`) trong cùng một tiến trình `pytest` mà không xảy ra xung đột namespace giữa các service dùng chung tên module (`main.py`, `config.py`, `schemas.py`, `auth.py`).
- Đo lường trung thực Statement Coverage và Branch Coverage, chỉ rõ các dòng/nhánh chưa được bao phủ và giới hạn của kiểm thử bằng mock.

---

#### 12.5.2. Testing Environment and Tools

| Hạng mục | Giá trị thực tế ghi nhận |
|---|---|
| Repository / Git Branch | `synthetic-cross-source-generator` / `deploy` |
| Git HEAD Commit | `fad916816ef7a13e31cde5ff5a0a13da1014c4c3` |
| Hệ điều hành | Windows (`win32`, PowerShell 5.1) |
| Môi trường Python cô lập | `.venv` cục bộ (gitignored, tách khỏi Python toàn cục) |
| Python | `3.13.2` |
| pytest | `9.2.0` (`pluggy 1.7.0`, `anyio 4.16.0`) |
| pytest-cov / coverage | `7.1.0` / `7.18.0` |
| FastAPI | `0.115.12` |
| Pydantic | `2.14.4` |
| HTTPX | `0.28.1` |
| psycopg | `3.2.6` (`psycopg[binary]`) |
| psycopg-pool | `3.3.4` |
| boto3 | `1.37.38` |
| Bằng chứng kết quả | `tests/reports/unit_test_results.xml`, `tests/reports/unit_test_execution.txt`, `tests/reports/coverage.txt`, `tests/reports/coverage.xml`, `tests/reports/coverage.json` |

---

#### 12.5.3. Testing Methodology

- **Cô lập phụ thuộc ngoài (Zero External Infrastructure):** Toàn bộ test trong `tests/unit/` sử dụng ASGI invocation nội bộ (`app(scope, receive, send)`), `httpx.MockTransport`, `FakeDatabase`/`FakePool`, `FakeBotoS3Client`/`FakeUploaderS3Client`, `MockOutConnection`/`MockOutCursor` và thư mục tạm `tempfile.TemporaryDirectory()`. Không kết nối tới PostgreSQL, MinIO, container đang chạy hay file CSV thật trong `output/sources/`.
- **Cô lập Namespace chéo Service (`tests/_service_loader.py`):** Các microservice `bhxh_query_api`, `camera_query_api`, `node_gateway`, `batch_api` dùng chung tên file phẳng (`main.py`, `config.py`, `auth.py`, `schemas.py`). Helper `load_service_modules()` tải từng module bằng `importlib.util.spec_from_file_location` dưới khóa duy nhất `_svc_<service>_<module>` và khôi phục `sys.modules` ngay sau khi nạp, đảm bảo chạy cả 8 file trong một tiến trình `pytest` không xung đột.
- **Dữ liệu kiểm thử tổng hợp nhỏ (Synthetic Fixtures):** Chỉ dùng dữ liệu giả lập tối thiểu (1–5 bản ghi) để kiểm tra ranh giới biên, kiểu dữ liệu, độ chính xác `Decimal`/microsecond, mã hóa UTF-8/BOM, phát hiện rò rỉ cột Ground Truth và phòng chống SQL injection.
- **Phân biệt rõ phạm vi xác minh:** Kiểm thử bằng mock chỉ xác minh logic ứng dụng (câu lệnh SQL được phát sinh, thứ tự khóa tư vấn, hành vi gọi commit/rollback, mapping mã lỗi); không thay thế cho xác minh giao dịch PostgreSQL thật, đồng thời thật hay cách ly mạng Docker thực tế.

---

#### 12.5.4. Unit Test Suite Structure

```text
tests/
├── _service_loader.py                      # Cách ly namespace chéo service
├── README.md                               # Hướng dẫn chạy kiểm thử
├── reports/
│   ├── unit_test_results.xml               # JUnit XML đầy đủ
│   ├── unit_test_execution.txt             # Log thực thi pytest (đã sạch secret)
│   ├── coverage.txt                        # Bảng coverage chi tiết từng file
│   ├── coverage.xml                        # Cobertura XML coverage
│   └── coverage.json                       # JSON coverage (statements + branches)
└── unit/
    ├── test_bhxh_query_api_foundation.py   # UT-001 (10 tests, 17 subtests) — Baseline
    ├── test_bhxh_query_api.py              # UT-002 (12 tests) — Baseline
    ├── test_camera_query_api_v2.py         # UT-003 (9 tests)  — Baseline
    ├── test_node_gateway.py                # UT-004 (6 tests)  — Bổ sung mới
    ├── test_batch_api.py                   # UT-005 (6 tests)  — Bổ sung mới
    ├── test_batch_uploader.py              # UT-006 (7 tests)  — Bổ sung mới
    ├── test_out_consumer.py                # UT-007 (6 tests)  — Bổ sung mới
    └── test_out_persistence.py             # UT-008 (4 tests)  — Bổ sung mới
```

---

#### 12.5.5. Detailed Test Cases

> **Ghi chú:** Toàn bộ 60 test function dưới đây được thực thi thực tế trong cùng một phiên `pytest`. Riêng `UT-001-01` chứa 17 `unittest.TestCase.subTest` (tổng 77 mục `<testcase>` trong JUnit XML). Thời gian thực thi mỗi test case lấy trực tiếp từ `tests/reports/unit_test_results.xml`.

##### UT-001 — BHXH Query API Foundation (`tests/unit/test_bhxh_query_api_foundation.py`)

| Test Case ID | Function Name | Test Objective | Input / Condition | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| UT-001-01 | `test_invalid_pool_port_timeout_and_log_level_fail` | Kiểm tra từ chối 17 cấu hình sai (pool, port, timeout, log level, token) | 17 bộ biến môi trường không hợp lệ qua `subTest` (port 0/70000/abc, min>max, timeout<=0/nan, token ngắn/Unicode/ký tự lạ) | Tất cả 17 trường hợp ném `ValueError` | 17/17 subtests ném `ValueError` đúng kỳ vọng (`0.0050s`) | PASS |
| UT-001-02 | `test_missing_required_config_fails` | Kiểm tra fail-closed khi thiếu hoặc rỗng biến bắt buộc | Bỏ hoặc đặt khoảng trắng cho từng biến `POSTGRES_HOST/DB/USER/PASSWORD`, `BHXH_API_BEARER_TOKEN` | Ném `ValueError` cho mọi trường hợp thiếu/rỗng | Ném `ValueError` đầy đủ (`0.0010s`) | PASS |
| UT-001-03 | `test_password_not_exposed_in_repr_str_or_summary` | Kiểm tra che giấu mật khẩu và Bearer token | Khởi tạo `Settings` với mật khẩu/token giả lập, kiểm tra `repr()`, `str()`, `safe_summary()` | Không chứa secret gốc; hiển thị `***` | Không rò rỉ secret, mask `***` chính xác (`0.0010s`) | PASS |
| UT-001-04 | `test_psycopg_kwargs_avoid_dsn_interpolation` | Kiểm tra truyền tham số kết nối tách biệt thay vì nội suy DSN | Mật khẩu chứa ký tự đặc biệt `@:/?#` | `psycopg_connection_kwargs()` giữ nguyên password, có `default_transaction_read_only=on` và `statement_timeout=5000` | Khớp hoàn toàn tham số và options (`0.0010s`) | PASS |
| UT-001-05 | `test_valid_config_loads_with_defaults` | Kiểm tra giá trị mặc định của `Settings` | Chỉ truyền 5 biến bắt buộc | `port=5432`, `pool=2..10`, `pool_timeout=5.0`, `connect_timeout=5`, `statement_timeout_ms=5000`, `LOG_LEVEL=INFO` | Mọi giá trị mặc định khớp (`0.0010s`) | PASS |
| UT-001-06 | `test_connection_context_manager_returns_connection_on_success_and_error` | Kiểm tra trả kết nối về pool khi thành công và khi có ngoại lệ | `FakePool` kiểm tra 1 lần mượn thành công + 1 lần ném `ValueError`, sau đó `db.close()` | `checked_out == returned == 2`, `closed=True`, `is_open=False` | Đếm mượn/trả cân bằng, pool đóng sạch (`0.0010s`) | PASS |
| UT-001-07 | `test_health_returns_503_on_db_failure_while_live_stays_200` | Kiểm tra `/health` trả 503 khi DB lỗi nhưng `/live` vẫn 200 | Đặt `fake_db.fail_connectivity=True` | `/health` trả 503 (`database=unavailable, schema=unknown`); `/live` trả 200 | Đúng mã 503/200 và body chuẩn (`0.0060s`) | PASS |
| UT-001-08 | `test_health_returns_503_when_schema_unavailable` | Kiểm tra `/health` khi thiếu bảng hoặc rớt kết nối giữa chừng | `fail_schema=True` rồi `fail_schema_with_conn_drop=True` | Trả 503 với `schema=unavailable` (lỗi bảng) và `database=unavailable` (rớt kết nối) | Phân biệt đúng cả hai kịch bản 503 (`0.0060s`) | PASS |
| UT-001-09 | `test_live_health_and_shutdown_close_pool` | Kiểm tra vòng đời lifespan: open pool, `/live` không gọi DB, `/health` 200, shutdown đóng pool | Lifespan ASGI với `FakeDatabase` lành mạnh | `opened=True`, `/live` không tăng `connectivity_calls`, `/health` 200, thoát lifespan `closed=True` | Toàn bộ vòng đời và probe đúng (`0.0050s`) | PASS |
| UT-001-10 | `test_startup_failure_cleans_up_pool_with_sanitized_exception` | Kiểm tra dọn dẹp pool và che giấu secret khi startup lỗi | `fail_connectivity=True` khi khởi động lifespan | Ném `RuntimeError` sạch không chứa password/token và gọi `close()` | Pool đóng sạch, ngoại lệ không lộ secret (`0.0060s`) | PASS |

##### UT-002 — BHXH Query API Functional (`tests/unit/test_bhxh_query_api.py`)

| Test Case ID | Function Name | Test Objective | Input / Condition | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| UT-002-01 | `test_build_queries_uses_explicit_26_columns_and_deterministic_order` | Kiểm tra SQL builder chọn tường minh 26 cột và thứ tự xác định | `from_date`, `to_date`, `province`, `page=2`, `page_size=50` | Không dùng `SELECT *`, có `ORDER BY insurance_start_date DESC, insurance_number ASC, employer_tax_token ASC`, tham số bind đúng | SQL và danh sách tham số khớp 100% (`0.0010s`) | PASS |
| UT-002-02 | `test_error_classification_distinguishes_runtime_and_sql_errors` | Kiểm tra phân loại lỗi DB thành mã chuẩn | `PoolTimeout`, `QueryCanceled`, `OperationalError`, `PoolNotOpenError`, `ProgrammingError`, `RuntimeError` | Trả lần lượt `DATABASE_BUSY`, `QUERY_TIMEOUT`, `DATABASE_UNAVAILABLE`, `DATABASE_UNAVAILABLE`, `INTERNAL_ERROR`, `INTERNAL_ERROR` | Phân loại đúng 6/6 loại ngoại lệ (`0.0010s`) | PASS |
| UT-002-03 | `test_auth_success_and_all_failure_modes` | Kiểm tra Bearer auth hợp lệ và 7 trường hợp từ chối 401 | Token hợp lệ; thiếu header, sai token, sai định dạng, `Basic`, 2 dấu cách, trùng header, `X-API-Key`; `/live` & `/health` mở | Hợp lệ 200; mọi trường hợp sai 401 (`WWW-Authenticate: Bearer`, không gọi DB); `/live`/`/health` 200 | Đúng tất cả nhánh auth và zero SQL leak (`0.0130s`) | PASS |
| UT-002-04 | `test_startup_fails_cleanly_when_bearer_token_missing_or_invalid` | Kiểm tra startup từ chối khi thiếu hoặc token ngắn | Env thiếu `BHXH_API_BEARER_TOKEN` và token `"short"` | Lifespan ném `RuntimeError` nêu tên biến thiếu/lỗi | Fail-closed đúng cả 2 trường hợp (`0.0110s`) | PASS |
| UT-002-05 | `test_invalid_inputs_return_exact_sanitized_codes` | Kiểm tra 23 trường hợp input lỗi trả mã chuẩn không echo input | Thiếu filter (400), ngày sai/đảo ngược, tỉnh rỗng/dài/control char, tham số lạ/trùng, `page`/`page_size` sai (422) | Đúng 400/422 + error code, không echo giá trị nhạy cảm, `tx_started == 0` | 23/23 case đúng mã và 0 truy vấn DB (`0.0190s`) | PASS |
| UT-002-06 | `test_valid_filters_and_sql_injection_binding` | Kiểm tra filter hợp lệ (Unicode tiếng Việt) và chống SQL injection | `from_date`, `to_date`, khoảng ngày bằng nhau, `province` có khoảng trắng & dấu tiếng Việt, chuỗi `' OR '1'='1; --` | So sánh chính xác `residence_province = %s`, chuỗi SQLi nằm trong params bind, không nội suy vào SQL | Tham số bind an toàn tuyệt đối (`0.0110s`) | PASS |
| UT-002-07 | `test_error_handling_rollback_and_recovery` | Kiểm tra ánh xạ lỗi 503/500, rollback và phục hồi sau lỗi | Lần lượt tiêm 5 lỗi ở giai đoạn `tx_enter` và `query`, sau đó gọi lại request hợp lệ | Trả 503/500 sạch không lộ chi tiết SQL/password, rollback đủ 3 lỗi query, request sau trả 200 | Ánh xạ, rollback và phục hồi đúng (`0.0100s`) | PASS |
| UT-002-08 | `test_pagination_math_and_same_transaction_count_select` | Kiểm tra tính toán phân trang và COUNT+SELECT cùng 1 transaction | `total_records=339, page_size=50` cho page 1 và page 8 vượt biên | Page 1: 1 tx gồm 2 SQL, `total_pages=7, has_next=True`; Page 8: 200, `data=[], has_next=False` | Toán học phân trang và số SQL khớp (`0.0080s`) | PASS |
| UT-002-09 | `test_record_serialization_and_no_extra_fields` | Kiểm tra serialize 26 cột, `Decimal` 2 chữ số thập phân, chặn float & cột Ground Truth | `SocialInsuranceRecord` hợp lệ; lương kiểu `float`; bản ghi có thêm `person_id` | Hợp lệ giữ số 0 đầu & `"15000000.00"`; float và `person_id` ném `ValueError` | Serialize và từ chối cột cấm chính xác (`0.0010s`) | PASS |
| UT-002-10 | `test_bhxh_001_strict_integer_validation_edge_cases` | Kiểm tra hardening BHXH-001: số nguyên cực lớn, số thập phân, chữ số Unicode | `page` là `0, -1, 1.5, 1e5, "", "١", "１２", 9*100, 9*5000`, tràn BIGINT | Tất cả trả 422 `VALIDATION_ERROR`, không echo input, không chạy SQL | 10/10 edge case chặn sạch ở tầng validation (`0.0130s`) | PASS |
| UT-002-11 | `test_bhxh_002_003_bearer_auth_hardening` | Kiểm tra hardening BHXH-002/003: scheme không phân biệt hoa thường, token phân biệt hoa thường & ASCII | `Bearer`/`bearer`/`BEARER`; token đảo hoa-thường, ký tự lạ, Unicode, trùng header | 3 scheme hợp lệ 200; mọi biến thể sai trả 401; startup từ chối token Unicode | Toàn bộ kịch bản auth hardening đạt (`0.0100s`) | PASS |
| UT-002-12 | `test_bhxh_004_large_offset_skips_select_query` | Kiểm tra tối ưu BHXH-004: bỏ qua SELECT khi `offset >= total_records` | Dataset rỗng (`total=0`); dataset `total=100` với page 1, 2, 3 (`offset=100`), và page `1000000` | Page 1 & 2 chạy 2 SQL; dataset rỗng, page 3 và page 1,000,000 chỉ chạy 1 SQL (COUNT) | Tiết kiệm đúng truy vấn SELECT vượt biên (`0.0130s`) | PASS |

##### UT-003 — Camera Query API v2 (`tests/unit/test_camera_query_api_v2.py`)

| Test Case ID | Function Name | Test Objective | Input / Condition | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| UT-003-01 | `test_sql_builder_21_columns_and_upper_bound_operator` | Kiểm tra SQL builder 21 cột và toán tử `<` (date-only) vs `<=` (datetime) | `observed_at_to_exclusive=True` và `False` với `road_name`/`camera_id` | 21 cột tường minh, `ORDER BY observed_at DESC, observation_id ASC`, đúng toán tử biên trên | SQL và params khớp 100% (`0.0010s`) | PASS |
| UT-003-02 | `test_timestamp_parsing_vn_day_boundaries_and_utc_normalization` | Kiểm tra chuẩn hóa biên ngày giờ VN (`+07:00`) sang UTC | Ngày `"2026-12-09"` và cặp `"2026-10-22T01:15:30.125Z"` vs `"+07:00"` | Ngày VN thành `[2026-12-08T17:00Z, 2026-12-09T17:00Z)` exclusive; UTC và `+07:00` bằng nhau | Parse và chuẩn hóa múi giờ chính xác (`0.0010s`) | PASS |
| UT-003-03 | `test_v2_config_validation_and_secret_masking` | Kiểm tra `CameraV2Settings` và che giấu bí mật | Cấu hình hợp lệ và 5 cấu hình sai (token ngắn/Unicode/ký tự lạ, min>max, host rỗng) | Không lộ password/token trong `repr`/`str`/`safe_summary`; cấu hình sai ném `ValueError` | Validate và che giấu đạt chuẩn (`0.0010s`) | PASS |
| UT-003-04 | `test_cam_003_extreme_timestamp_boundaries` | Kiểm tra CAM-003: ngày nhuận và các mốc thời gian cực biên (`0001-01-01`, `9999-12-31`) | `2024-02-29` hợp lệ; 14 mốc lỗi (`9999-12-31`, `0001-01-01`, `2025-02-29`, naive, Unicode, dài 5000 ký tự, range ngược) | Ngày nhuận 200; 14 case lỗi trả 422 đúng mã, không HTTP 500 và không chạy SQL | 14/14 case bị chặn trước DB (`0.0190s`) | PASS |
| UT-003-05 | `test_cam_004_microsecond_precision_and_tiebreaker_ordering` | Kiểm tra CAM-004: bảo toàn độ chính xác microsecond và tie-breaker `observation_id ASC` | 4 bản ghi có `0, 1, 100000, 999999` microsecond và 2 bản ghi trùng timestamp | Giữ nguyên `.999999Z`, `.000001Z`, `.1Z`, `Z` không làm tròn; dùng `<=` cho biên datetime | Độ chính xác microsecond khớp tuyệt đối (`0.0100s`) | PASS |
| UT-003-06 | `test_v2_health_and_bearer_auth_hardening` | Kiểm tra `/api/v2/camera/health` (200/503) và Bearer auth v2 | Health bình thường/lỗi schema/lỗi DB; 3 scheme hợp lệ; 7 header sai (kể cả legacy `X-API-Key`) | Health đúng 200/503; 3 scheme 200; 7 header sai trả 401 (không gọi DB) | Đúng tất cả trạng thái health & auth (`0.0150s`) | PASS |
| UT-003-07 | `test_v2_offset_optimization_errors_rollback_and_serialization` | Kiểm tra tối ưu offset, ánh xạ lỗi 503/500, rollback, chặn NaN và cột Ground Truth | Page 1 (2 SQL) vs Page 3 vượt `total=100` (1 SQL); 6 lỗi DB; `speed_kph=NaN`; cột `vehicle_id` | Tối ưu đúng 1 SQL; rollback 3 lần; phục hồi 200; model từ chối NaN và `vehicle_id` | Tất cả kiểm tra passed (`0.0160s`) | PASS |
| UT-003-08 | `test_v2_startup_fails_safely_when_enabled_with_missing_token` | Kiểm tra startup fail-closed khi bật v2 nhưng thiếu token | `v2_enabled=True` thiếu `CAMERA_QUERY_V2_BEARER_TOKEN` | Lifespan ném `RuntimeError` nêu rõ biến thiếu | Fail-closed đúng kỳ vọng (`0.0090s`) | PASS |
| UT-003-09 | `test_v2_validation_hardening_and_sqli_binding` | Kiểm tra 26 case validation v2 (chặn tham số legacy `limit`/`offset`) và SQLi binding | 26 chuỗi query sai + chuỗi SQLi `' OR '1'='1; --` | 26 case trả 400/422 (0 SQL); SQLi được bind an toàn | Đúng toàn bộ 26 case và SQLi binding (`0.0260s`) | PASS |

##### UT-004 — NODE Gateway (`tests/unit/test_node_gateway.py` — Bổ sung mới)

| Test Case ID | Function Name | Test Objective | Input / Condition | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| UT-004-01 | `test_settings_validation_distinct_tokens_and_secret_masking` | Kiểm tra `GatewaySettings`: tách biệt token, kiểm tra URL/deadline/TLS, mask secret | Cấu hình hợp lệ; trùng token giữa external & BHXH; token ngắn/Unicode; deadline < read; URL chứa user:pass; bật TLS thiếu cert | Mask toàn bộ 4 token; mọi cấu hình sai ném `ValueError` | Kiểm tra cấu hình và che giấu đạt 100% (`0.0010s`) | PASS |
| UT-004-02 | `test_backend_routing_and_internal_token_substitution` | Kiểm tra định tuyến tới 3 backend và thay thế token nội bộ riêng biệt | Gọi `/api/v1/bhxh`, `/api/v1/camera/observations`, `/api/v1/batches/telecom/{uuid}` bằng `EXT_TOKEN` qua `MockTransport` | Chuyển đúng host/path từng backend với đúng `BHXH_TOKEN`/`CAM_TOKEN`/`BATCH_TOKEN`; `EXT_TOKEN` không bao giờ lọt xuống upstream | Định tuyến và thay thế token chính xác (`0.0230s`) | PASS |
| UT-004-03 | `test_batch_routes_hidden_when_feature_flag_disabled` | Kiểm tra ẩn route Batch khi `NODE_BATCH_ENABLED=false` | Gọi `GET /api/v1/batches/telecom` với `batch_enabled=False` | Trả 404 với mã chuẩn `ROUTE_NOT_FOUND` | Trả 404 `ROUTE_NOT_FOUND` (`0.0070s`) | PASS |
| UT-004-04 | `test_bearer_auth_missing_invalid_duplicate_and_query_creds` | Kiểm tra xác thực Bearer và từ chối credential trong query string | 3 scheme hợp lệ; 8 header lỗi (thiếu, sai, đổi hoa thường, dùng token nội bộ, Basic, 2 dấu cách, non-ASCII, trùng header); `access_token` trong query | Hợp lệ 200 có `X-Request-ID`; 8 header lỗi trả 401; query credential trả 422; 0 request lọt xuống upstream | Mọi nhánh auth và query guard chính xác (`0.0230s`) | PASS |
| UT-004-05 | `test_streaming_batch_download_headers_timeout_and_health` | Kiểm tra streaming download, kiểm duyệt header, lỗi 404/502/504, `/live`, `/health` và giải phóng semaphore | Stream CSV hợp lệ (`AsyncByteStream`), filename không an toàn `evil.exe`, batch 404, `ReadTimeout`, backend `/health` degraded | Stream trả đúng bytes & `X-Content-SHA256`; header lạ → 502; 404 pass-through; timeout → 504; health degraded → 503; semaphore giải phóng đủ | Toàn bộ luồng streaming, health và semaphore chính xác (`0.0270s`) | PASS |
| UT-004-06 | `test_upstream_error_mapping_and_timeout_handling` | Kiểm tra ánh xạ 8 dạng lỗi từ upstream (bao gồm timeout & oversized) | Backend trả 400 chuẩn, 401 nội bộ, non-JSON, sai schema, oversized >64KiB, `ReadTimeout`, `ConnectError`, `HTTPError` | Trả lần lượt 400 `FILTER_REQUIRED`, 502 `UPSTREAM_AUTH_ERROR`, 502 `UPSTREAM_ERROR` (×3), 504 `UPSTREAM_TIMEOUT`, 503 `UPSTREAM_UNAVAILABLE`, 502 `UPSTREAM_ERROR` | Ánh xạ chính xác 8/8 kịch bản lỗi (`0.0240s`) | PASS |

##### UT-005 — Batch Delivery API (`tests/unit/test_batch_api.py` — Bổ sung mới)

| Test Case ID | Function Name | Test Objective | Input / Condition | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| UT-005-01 | `test_continuation_token_dataset_binding` | Kiểm tra mã hóa/giải mã cursor gắn dataset và chặn cursor chéo dataset | Encode token `telecom` → decode với `telecom` vs `vehicle`, cùng 3 token hỏng/quá dài | Đúng dataset giải mã thành công; chéo dataset hoặc hỏng ném HTTP 422 | Bảo vệ phạm vi cursor chính xác (`0.0010s`) | PASS |
| UT-005-02 | `test_manifest_validation_enforces_contract_strictly` | Kiểm tra kiểm duyệt manifest theo hợp đồng dataset | Manifest hợp lệ + 6 đột biến (sai dataset, sai batch_id, sai filename, sai column_count, sai sha256, thêm trường lạ) | Hợp lệ pass (`column_count=28`); 6/6 đột biến ném `ValueError` | Kiểm duyệt manifest chặt chẽ (`0.0010s`) | PASS |
| UT-005-03 | `test_settings_validation_and_secret_masking` | Kiểm tra `BatchApiSettings` và che giấu S3 secret / Bearer token | Cấu hình hợp lệ; 2 bucket trùng tên; token ngắn; `bucket_for("bhxh")` | Mask secret trong `repr`/`str`/`safe_summary`; lỗi ném `ValueError` | Đúng validate và masking (`0.0010s`) | PASS |
| UT-005-04 | `test_auth_dataset_uuid_pagination_and_error_mapping` | Kiểm tra auth, dataset, UUID, phân trang cursor và ánh xạ lỗi storage qua ASGI | `/live`, `/health`, 3 header 401, list với `page_size=25` + cursor, 8 request 422 (dataset/UUID/page_size/cursor chéo), 5 lỗi storage | Đúng mã 200/401/422/404/503/500 và truyền đúng cursor S3 xuống backend | Toàn bộ route validation và error mapping đạt (`0.0180s`) | PASS |
| UT-005-05 | `test_download_response_headers_and_stream_body_close` | Kiểm tra header tải file CSV và đóng `body` trong `finally` | Gọi `/api/v1/batches/vehicle/{uuid}/download` với `FakeStreamingBody` | 200, đúng payload CSV, đủ `Content-Type`, `Content-Disposition`, `Content-Length`, `X-Content-SHA256`, `Cache-Control: no-store`, `Content-Encoding: identity`, `body.closed=True` | Header và đóng stream chính xác (`0.0080s`) | PASS |
| UT-005-06 | `test_storage_client_manifest_consistency_and_boto_error_translation` | Kiểm tra `BatchStorageClient` đối chiếu kích thước object và dịch lỗi boto3 | `FakeBotoS3Client`: hợp lệ, thiếu batch, lệch `ContentLength`, thiếu file CSV, `ReadTimeoutError`, `BotoCoreError`, lỗi `list_objects_v2` | Ném lần lượt `BatchNotFoundError`, `BatchMetadataInconsistentError`, `StorageTimeoutError`, `StorageUnavailableError`; readiness báo `unavailable` | Dịch lỗi và kiểm tra nhất quán chính xác (`0.0010s`) | PASS |

##### UT-006 — Batch Uploader (`tests/unit/test_batch_uploader.py` — Bổ sung mới)

| Test Case ID | Function Name | Test Objective | Input / Condition | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| UT-006-01 | `test_csv_schema_row_column_count_and_raw_sha256_including_bom` | Kiểm tra đếm dòng, đếm cột và tính SHA-256 nguyên bản (gồm UTF-8 BOM) | CSV tạm Telecom (32 cột, 3 dòng, có BOM) và Vehicle (28 cột, 5 dòng, không BOM) | `row_count`, `column_count`, `size_bytes`, `sha256` khớp byte-by-byte với file gốc | Khớp chính xác cả file có và không có BOM (`0.0050s`) | PASS |
| UT-006-02 | `test_csv_validation_rejects_missing_empty_gt_wrong_header_and_bad_rows` | Kiểm tra từ chối 6 dạng CSV vi phạm hợp đồng | File thiếu, file rỗng, chứa cột GT `person_id`, thiếu cột header, dòng sai số cột, byte không phải UTF-8 | Tất cả 6 trường hợp ném `BatchValidationError` | Chặn đúng 6/6 lỗi hợp đồng CSV (`0.0070s`) | PASS |
| UT-006-03 | `test_settings_validation_and_secret_masking` | Kiểm tra `UploaderSettings` và che giấu S3 uploader secret | Cấu hình hợp lệ; 2 bucket trùng; URL `ftp://`; `bucket_for("bhxh")` | Mask `access_key`/`secret_key` trong `repr`; sai ném `ValueError` | Validate và mask đạt (`0.0010s`) | PASS |
| UT-006-04 | `test_cli_exit_codes_for_config_and_validation_errors` | Kiểm tra mã thoát CLI khi thiếu cấu hình môi trường | Chạy `cli.main(["upload", "--dataset", "telecom"])` với env rỗng | Trả exit code `2` | Trả đúng exit code `2` (`0.0030s`) | PASS |
| UT-006-05 | `test_overwrite_protection_aborts_before_upload_on_collision` | Kiểm tra chống ghi đè khi object `batches/{id}/data.csv` đã tồn tại | `FakeUploaderS3Client` có sẵn key trùng `batch_id` | Ném `BatchPublishError` (`Collision`), không gọi `upload_fileobj` hay `put_object` | Chặn ghi đè trước khi upload (`0.0030s`) | PASS |
| UT-006-06 | `test_two_phase_publish_generates_manifest_after_data_verification` | Kiểm tra quy trình 2 pha: upload data → verify `head_object` → put manifest sau cùng | Publish CSV Telecom 4 dòng qua `FakeUploaderS3Client` | Đúng thứ tự 5 thao tác S3 và nội dung manifest 11 trường khớp tuyệt đối | Thứ tự và manifest khớp 100% (`0.0030s`) | PASS |
| UT-006-07 | `test_upload_size_mismatch_and_transport_error_do_not_publish_manifest` | Kiểm tra xử lý lỗi upload không công bố manifest | `head_object` trả sai kích thước (`999999`); `upload_fileobj` ném `RuntimeError` | Cả 2 trường hợp đều fail và không tạo key `manifests/{id}.json` | Bảo vệ tính nguyên tử công bố manifest (`0.0050s`) | PASS |

##### UT-007 — OUT Consumer (`tests/unit/test_out_consumer.py` — Bổ sung mới)

| Test Case ID | Function Name | Test Objective | Input / Condition | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| UT-007-01 | `test_gateway_client_retries_transient_503_and_rejects_invalid_responses` | Kiểm tra retry lỗi tạm thời 503, không retry 401, chặn JSON hỏng và `Content-Encoding: gzip` (OUT-003) | 503 rồi 200; 401; JSON hỏng / JSON array; download có header `Content-Encoding: gzip` hợp lệ | 503 retry thành công sau 2 lần; 401 gọi đúng 1 lần; JSON hỏng → `INVALID_GATEWAY_RESPONSE`; gzip → `UNEXPECTED_CONTENT_ENCODING` | Toàn bộ cơ chế retry và kiểm duyệt phản hồi chính xác (`0.0060s`) | PASS |
| UT-007-02 | `test_gateway_connection_config_tls_enforcement_and_secret_masking` | Kiểm tra cấu hình kết nối Gateway, bắt buộc HTTPS cho host từ xa, tách biệt `OUT_DB_*` và chống path traversal | URL local HTTP, remote HTTP (bị chặn), remote HTTPS, URL chứa user:pass, env chỉ có `POSTGRES_*`, path `../escape` | Chặn remote HTTP, không fallback sang `POSTGRES_*`, che token, chặn path traversal | Toàn bộ ràng buộc cấu hình và đường dẫn đạt (`0.0020s`) | PASS |
| UT-007-03 | `test_automatic_multi_page_bhxh_export_and_atomic_cleanup` | Kiểm tra phân trang tự động BHXH nhiều trang, ghi atomic và dọn `.part`/`.tmp` | 2 trang tổng 3 bản ghi BHXH qua `MockTransport` | Xuất đủ 3 dòng vào `data.jsonl`, `manifest.json` khớp SHA-256, `duplicate_check_exact=True`, 0 file `.part`/`.tmp` sót lại | Phân trang và dọn dẹp sạch 100% (`0.0140s`) | PASS |
| UT-007-04 | `test_duplicate_record_detection_and_invalid_pagination_responses` | Kiểm tra phát hiện trùng khóa qua `_DiskKeyTracker` (OUT-004), thiếu filter, data drift và rò rỉ cột GT | Trùng `OBS_DUP_001` giữa trang 1 & 2; không truyền filter; `total_records` đổi từ 2 sang 5; bản ghi chứa `vehicle_id` | Ném lần lượt `DUPLICATE_RECORD_DETECTED`, `FILTER_REQUIRED`, `SOURCE_DATA_DRIFT`, `GROUND_TRUTH_LEAK`; dọn sạch `.part`/`.tmp` | Phát hiện đúng 4/4 bất thường, không rác tạm (`0.0130s`) | PASS |
| UT-007-05 | `test_batch_checksum_size_interrupted_retry_and_local_conflict_handling` | Kiểm tra phục hồi khi tải bị ngắt, tái sử dụng file hợp lệ, chặn xung đột file cục bộ, sai kích thước và sai SHA-256 | Lần 1 `ReadTimeout` → lần 2 thành công; tải lại file khớp (`verified_reused`); sửa file cục bộ (`LOCAL_FILE_CONFLICT`); cắt bớt byte (`SIZE_MISMATCH`); đổi nội dung giữ độ dài (`CHECKSUM_MISMATCH`) | Tự reset `.part` và tải lại thành công; không ghi đè file xung đột; chặn sai size/SHA-256 và không tạo `data.csv` lỗi | Đạt trọn vẹn 5 kịch bản tải batch (`0.0140s`) | PASS |
| UT-007-06 | `test_batch_list_cursor_loop_protection` | Kiểm tra chống vòng lặp vô hạn continuation cursor khi liệt kê batch | Server luôn trả `has_next=True` cùng `next_token="same-cursor-forever"` | Ném `BatchDownloadError` với mã `CURSOR_LOOP` | Ngắt vòng lặp ngay ở trang 2 (`0.0020s`) | PASS |

##### UT-008 — OUT Persistence (`tests/unit/test_out_persistence.py` — Bổ sung mới)

| Test Case ID | Function Name | Test Objective | Input / Condition | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|---|
| UT-008-01 | `test_input_validation_normalization_and_schema_checks` | Kiểm tra chuẩn hóa ngày/giờ/Decimal, xác thực bảng/cột OUT và chạy đủ 5 file `database/out_init/*.sql` | Timestamp UTC/`+07:00`/naive, datetime CSV `DD-MM-YYYY HH:MM:SS`, `validate_out_schema` thiếu bảng/thiếu cột, `initialize_out_schema` qua mock DB | Chuẩn hóa chính xác; ném `INVALID_TIMESTAMP`, `OUT_SCHEMA_MISSING`, `OUT_SCHEMA_MISMATCH`; thực thi đủ 5 DDL và đóng kết nối | Toàn bộ kiểm tra chuẩn hóa và schema pass (`0.0050s`) | PASS |
| UT-008-02 | `test_precondition_and_tampered_artifact_rejection` | Kiểm tra từ chối khi tắt persistence, thiếu file, file bị sửa lệch SHA-256 hoặc manifest chưa hoàn tất | `persistence_enabled=False`; thiếu artifact; sửa `data.jsonl`; `status="failed"` | Ném lần lượt `PERSISTENCE_DISABLED`, `ARTIFACT_NOT_FOUND`, `ARTIFACT_INTEGRITY_FAILED`, `INCOMPLETE_ARTIFACT` trước khi chạm DB | Chặn đúng 4/4 điều kiện tiên quyết (`0.0080s`) | PASS |
| UT-008-03 | `test_batch_csv_advisory_lock_idempotency_conflict_rollback_and_metadata` | Kiểm tra thứ tự `pg_advisory_xact_lock`, batch idempotency, conflict checksum, Vehicle CSV parsing và rollback qua mock DB | Import mới Telecom (2 dòng), import lại cùng batch, sửa nội dung cùng `batch_id`, import Vehicle (parse `manufacture_year=int`), sai header CSV | Gọi `pg_advisory_xact_lock` trước `SELECT ... out_processed_batches FOR UPDATE`; lần 2 trả `skipped_duplicate_batch`; lệch checksum → `BATCH_CHECKSUM_CONFLICT` + rollback; sai header → `CSV_HEADER_MISMATCH` + rollback; ghi đúng metadata | Toàn bộ commit, rollback, lock order và metadata khớp (`0.0180s`) | PASS |
| UT-008-04 | `test_query_export_insert_duplicate_skip_conflict_rollback_and_metadata` | Kiểm tra import BHXH/Camera JSONL, bỏ qua trùng giống hệt, phát hiện xung đột dữ liệu trên cùng PK và rollback | Import 2 dòng BHXH mới; import lại 2 dòng giống hệt; import run có 1 dòng mới + 1 dòng trùng PK nhưng đổi `full_name`; import Camera lệch `record_count` | Lần 1 commit 2 dòng; lần 2 `skipped=2`; xung đột ném `RECORD_CONFLICT` và rollback cả dòng mới trước đó; lệch count ném `ROW_COUNT_MISMATCH` và rollback | Bảo toàn nguyên tử transaction và ghi `out_processing_runs` chính xác (`0.0130s`) | PASS |

---

#### 12.5.6. Test Execution Commands

Chạy từ thư mục gốc repository trên Windows PowerShell (sử dụng môi trường cô lập `.venv`):

```powershell
# 1. Kiểm tra discovery (không chạy test)
.\.venv\Scripts\python.exe -B -m pytest tests/unit/ --collect-only -q

# 2. Chạy từng bộ Unit Test độc lập
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_bhxh_query_api_foundation.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_bhxh_query_api.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_camera_query_api_v2.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_node_gateway.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_batch_api.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_batch_uploader.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_out_consumer.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_out_persistence.py

# 3. Chạy toàn bộ Unit Test Suite trong 1 tiến trình và xuất JUnit XML
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/ --durations=10 --junitxml=tests/reports/unit_test_results.xml

# 4. Đo Statement & Branch Coverage cho toàn bộ 6 service đã có Unit Test
.\.venv\Scripts\python.exe -B -m pytest -q tests/unit/ `
    --cov=services/bhxh_query_api `
    --cov=services/camera_query_api `
    --cov=services/node_gateway `
    --cov=services/batch_api `
    --cov=services/batch_uploader/batch_uploader `
    --cov=services/out_consumer/out_consumer `
    --cov-branch `
    --cov-report=term-missing `
    --cov-report=xml:tests/reports/coverage.xml `
    --cov-report=json:tests/reports/coverage.json
```

---

#### 12.5.7. Test Results

| Test ID | Component | Test File | Collected | Passed | Failed | Skipped | Errors | Duration | Status |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| UT-001 | BHXH Query API (Foundation) | `tests/unit/test_bhxh_query_api_foundation.py` | 10 *(+17 subtests)* | 10 | 0 | 0 | 0 | 0.033s | PASS |
| UT-002 | BHXH Query API (Functional) | `tests/unit/test_bhxh_query_api.py` | 12 | 12 | 0 | 0 | 0 | 0.111s | PASS |
| UT-003 | Camera Query API v2 | `tests/unit/test_camera_query_api_v2.py` | 9 | 9 | 0 | 0 | 0 | 0.098s | PASS |
| UT-004 | NODE Gateway | `tests/unit/test_node_gateway.py` | 6 | 6 | 0 | 0 | 0 | 0.105s | PASS |
| UT-005 | Batch Delivery API | `tests/unit/test_batch_api.py` | 6 | 6 | 0 | 0 | 0 | 0.030s | PASS |
| UT-006 | Batch Uploader | `tests/unit/test_batch_uploader.py` | 7 | 7 | 0 | 0 | 0 | 0.027s | PASS |
| UT-007 | OUT Consumer | `tests/unit/test_out_consumer.py` | 6 | 6 | 0 | 0 | 0 | 0.051s | PASS |
| UT-008 | OUT Persistence | `tests/unit/test_out_persistence.py` | 4 | 4 | 0 | 0 | 0 | 0.044s | PASS |
| **TOTAL** | **All 6 Delivery Services (Single Process)** | **`tests/unit/`** | **60** *(77 XML entries)* | **60** | **0** | **0** | **0** | **1.49s** *(wall)* | **PASS** |

> **Lưu ý về thời gian:** Cột `Duration` của từng suite là tổng thời gian chạy các test case (không gồm chi phí import/startup phiên pytest); tổng thời gian wall-clock của toàn bộ phiên `pytest -v tests/unit/` là **1.49s** (`1.466s` trong JUnit XML).

---

#### 12.5.8. Code Coverage

`pytest-cov` (`coverage 7.18.0`, `--cov-branch`) đã được xác minh hoạt động **chính xác và tin cậy** với cơ chế `tests/_service_loader.py` (do `importlib.util.spec_from_file_location` giữ nguyên `co_filename` trỏ thẳng về đường dẫn tệp nguồn thực tế trên đĩa).

> **Lưu ý quan trọng:** Tỷ lệ PASS của test suite (`100%`, 60/60) **không đồng nghĩa** với độ phủ mã nguồn (`Code Coverage`). Dưới đây là số liệu coverage thực tế đo được từ `tests/reports/coverage.json`:

- **Statement Coverage tổng (6 service):** `2,872 / 3,695` câu lệnh = **`77.73%`**
- **Branch Coverage tổng (6 service):** `693 / 1,080` nhánh = **`64.17%`**
- **Combined (Line + Branch) Coverage tổng:** **`74.66%`**

| Service | Statements Covered | Statement % | Branches Covered | Branch % | Combined % | Các vùng chính chưa được phủ trong Unit Test |
|---|---:|---:|---:|---:|---:|---|
| `services/batch_uploader` | `195 / 223` | `87.44%` | `37 / 48` | `77.08%` | `85.61%` | `__main__.py` (5 dòng), `build_s3_client()` (gọi `boto3.client` thật), nhánh chạy `cli.py` publish thành công |
| `services/bhxh_query_api` | `449 / 526` | `85.36%` | `109 / 148` | `73.65%` | `82.79%` | `database.py` (`ConnectionPool.open()` và transaction thật tới PostgreSQL — đã kiểm thử ở integration), vài nhánh validate phụ trong `config.py`/`schemas.py` |
| `services/batch_api` | `422 / 518` | `81.47%` | `91 / 136` | `66.91%` | `78.44%` | `storage.py` (`open()` gọi `boto3.client` thật, `list_batches()` duyệt danh sách S3), nhánh fallback exception trong `main.py` |
| `services/node_gateway` | `570 / 715` | `79.72%` | `137 / 220` | `62.27%` | `75.61%` | `upstream.py` (`start()` khởi tạo `httpx.AsyncClient` thật, nhánh `forward_batch_list`, semaphore timeout, cắt stream khi quá deadline), một số nhánh kiểm tra envelope chi tiết trong `schemas.py` |
| `services/camera_query_api` | `507 / 688` | `73.69%` | `129 / 212` | `60.85%` | `70.67%` | `main.py` (`40.7%`) chứa các route **legacy v1** được kiểm thử trong `tests/regression/test_camera_query_api_v1_regression.py` (không thuộc `tests/unit/`); `v2_database.py` (`45.4%`) là kết nối pool PostgreSQL thật |
| `services/out_consumer` | `729 / 1,025` | `71.12%` | `190 / 316` | `60.13%` | `68.53%` | `cli.py` (`0%`, 136 dòng argparse/CLI wrapper) và `__main__.py` (5 dòng); `gateway_client.py` (`check_health`, nhánh retry lỗi download 503); riêng `persistence.py` đạt **`89.5%`**, `query_consumer.py` đạt **`81.9%`** |
| **TOTAL (6 Services)** | **`2,872 / 3,695`** | **`77.73%`** | **`693 / 1,080`** | **`64.17%`** | **`74.66%`** | Xem chi tiết từng số dòng trong `tests/reports/coverage.txt` |

---

#### 12.5.9. Defects and Resolutions

- **Production Business Code Defects Detected:** **0** (không phát hiện lỗi nghiệp vụ trong source code của 6 service được kiểm thử; **không chỉnh sửa bất kỳ file source code nghiệp vụ nào**).
- **Test Implementation / Mock Harness Issues Encountered & Fixed During Authoring (3 lỗi test, đã xử lý triệt để):**
  1. **ASGI Disconnect Race trong helper test (`test_batch_api.py`, `test_node_gateway.py`):** Helper `_asgi_get`/`_asgi_request` trả `{"type": "http.disconnect"}` ngay ở lần gọi `receive()` thứ 2 khiến `StreamingResponse` của Starlette hủy stream trước khi gửi chunk đầu tiên. **Khắc phục:** Dùng `asyncio.Event()` chờ `more_body=False` rồi mới phát tín hiệu disconnect.
  2. **Pre-consumed Buffer của `httpx.Response` (`test_node_gateway.py`):** Trong `httpx 0.28`, `httpx.Response(200, content=bytes)` đánh dấu stream đã tiêu thụ sẵn nên `aiter_raw()` ném `StreamConsumed`. **Khắc phục:** Tạo `_AsyncBytesStream(httpx.AsyncByteStream)` cho mock download transport.
  3. **Payload gzip không hợp lệ trong test (`test_out_consumer.py`):** Truyền `b"abc"` kèm header `Content-Encoding: gzip` làm `httpx` ném `DecodingError` trước khi chạm tới nhánh kiểm tra `UNEXPECTED_CONTENT_ENCODING`. **Khắc phục:** Truyền `gzip.compress(b"abc")` đúng chuẩn gzip.

---

#### 12.5.10. Testing Limitations and Conclusion

**Giới hạn của giai đoạn Unit Testing:**
- Các tương tác PostgreSQL (`ConnectionPool`, `REPEATABLE READ`, `pg_advisory_xact_lock`, rollback giao dịch thật), MinIO/S3 (`boto3` thật, IAM policy), concurrency đa tiến trình và cách ly mạng Docker mới chỉ được mô phỏng bằng mock ở tầng Unit Test. Các đặc tính runtime thật này phải được xác minh bằng Smoke/Integration/System Testing (đã được thực hiện riêng tại STEP-14 trong `docs/SYSTEM_INTEGRATION_REPORT.md` và sẽ tiếp tục kiểm định ở các giai đoạn tiếp theo).
- Các dịch vụ ngoài phạm vi giao nhận lõi (`schema_initializer`, `storage_initializer`, `vehicle_api`, `proxy_security`, `camera_publisher`, `camera_webhook_api`) chưa nằm trong `tests/unit/` (một số có bộ test riêng trong `tests/regression/`).
- Wrapper CLI `services/out_consumer/out_consumer/cli.py` chưa có unit test riêng nên làm giảm tỷ lệ coverage tổng của gói `out_consumer`.

**Kết luận:**
Toàn bộ **60/60 Unit Test** (31 test nền tảng + 29 test bổ sung mới, cùng 17 subtests) chạy hoàn chỉnh trong **1.49 giây** trong cùng một tiến trình mà không xung đột import, đạt **77.73% Statement Coverage** và **64.17% Branch Coverage** trên 6 dịch vụ giao nhận lõi, không phát sinh lỗi nghiệp vụ và không làm thay đổi dữ liệu nguồn hay dữ liệu OUT. Hệ thống **đủ điều kiện sẵn sàng chuyển sang giai đoạn Smoke Testing**.
