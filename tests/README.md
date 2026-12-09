# Test Suite Guide (`tests/`)

Thư mục `tests/` được tổ chức theo **hành vi thực tế** của từng bộ kiểm thử, tách biệt rõ các Unit Test chạy hoàn toàn trong bộ nhớ (`tests/unit/`) với các kiểm thử cần dịch vụ hoặc CSDL chạy thực tế (`tests/integration/`, `tests/acceptance/`, và các script live trong `tests/regression/`).

Mọi test import các microservice phẳng (`bhxh_query_api`, `camera_query_api`, `camera_publisher`, `node_gateway`, `batch_api`) đều sử dụng [`_service_loader.py`](_service_loader.py) để cách ly namespace (`_svc_<service>_<module>`), đảm bảo chạy toàn bộ suite trong cùng một tiến trình `pytest` mà không xung đột `main.py` / `config.py` / `schemas.py`.

---

## 1. Cấu trúc thư mục

```text
tests/
├── README.md
├── _service_loader.py
├── reports/                                           # JUnit XML, execution log, coverage reports
│   ├── unit_test_results.xml
│   ├── unit_test_execution.txt
│   ├── coverage.txt
│   ├── coverage.xml
│   └── coverage.json
├── unit/                                              # 60 unit tests (+17 subtests), 100% offline/mocked
│   ├── test_bhxh_query_api_foundation.py              # UT-001 (10 tests, 17 subtests)
│   ├── test_bhxh_query_api.py                         # UT-002 (12 tests)
│   ├── test_camera_query_api_v2.py                    # UT-003 (9 tests)
│   ├── test_node_gateway.py                           # UT-004 (6 tests)
│   ├── test_batch_api.py                              # UT-005 (6 tests)
│   ├── test_batch_uploader.py                         # UT-006 (7 tests)
│   ├── test_out_consumer.py                           # UT-007 (6 tests)
│   └── test_out_persistence.py                        # UT-008 (4 tests)
├── integration/                                       # 13 opt-in live HTTP integration tests
│   ├── test_bhxh_query_api_integration.py             # 7 tests (RUN_BHXH_INTEGRATION_TESTS=1)
│   └── test_camera_query_api_v2_integration.py        # 6 tests (RUN_CAMERA_V2_INTEGRATION_TESTS=1)
├── regression/                                        # 6 offline regression tests + 2 live CLI scripts
│   ├── test_camera_query_api_v1_regression.py         # 5 offline tests (Camera v1 compatibility)
│   ├── test_camera_publisher_checkpoint_ack_regression.py # 1 offline test (BUG-03)
│   ├── test_camera_webhook_validation_regression.py   # Live CLI script (BUG-04)
│   └── test_camera_webhook_idempotency_regression.py  # Live CLI script (BUG-05)
└── acceptance/                                        # 3 opt-in live acceptance tests
    └── test_camera_query_api_v2_acceptance.py         # 3 tests (RUN_CAMERA_V2_ACCEPTANCE_TESTS=1)
```

---

## 2. Môi trường Python & Dependency

Khuyến nghị dùng môi trường ảo cô lập `.venv` tại thư mục gốc repository (đã nằm trong `.gitignore`) với các phiên bản khớp Docker container:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install "fastapi==0.115.12" "uvicorn==0.34.0" "httpx==0.28.1" "psycopg[binary]==3.2.6" "psycopg-pool==3.3.4" "boto3==1.37.38" "python-dotenv>=1.0,<2.0" "pytest>=8,<10" "pytest-cov>=5,<8"
```

---

## 3. Câu lệnh chạy trên Windows PowerShell

Chạy mọi câu lệnh từ thư mục gốc `synthetic-cross-source-generator`.

### 3.1. Unit Tests (`tests/unit/` — 60 tests, không cần Docker / DB)

```powershell
# Kiểm tra discovery (không chạy test)
.\.venv\Scripts\python.exe -B -m pytest tests/unit/ --collect-only -q

# Chạy toàn bộ Unit Test Suite trong 1 tiến trình
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/ --durations=10

# Chạy toàn bộ Unit Test Suite và xuất JUnit XML
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/ --durations=10 --junitxml=tests/reports/unit_test_results.xml

# Chạy từng bộ Unit Test độc lập
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_bhxh_query_api_foundation.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_bhxh_query_api.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_camera_query_api_v2.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_node_gateway.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_batch_api.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_batch_uploader.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_out_consumer.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/unit/test_out_persistence.py
```

### 3.2. Đo Code Coverage (Statement + Branch)

```powershell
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

### 3.3. Regression Tests (`tests/regression/`)

```powershell
# Offline regression tests (mocked, không cần DB/Docker)
.\.venv\Scripts\python.exe -B -m pytest -v tests/regression/test_camera_query_api_v1_regression.py
.\.venv\Scripts\python.exe -B -m pytest -v tests/regression/test_camera_publisher_checkpoint_ack_regression.py

# Live CLI regression scripts cho Camera Webhook API (cần camera-webhook-api đang chạy ở :8080)
$env:CAMERA_WEBHOOK_BEARER_TOKEN = "<your_webhook_bearer_token>"
python -B tests/regression/test_camera_webhook_validation_regression.py
python -B tests/regression/test_camera_webhook_idempotency_regression.py
Remove-Item Env:CAMERA_WEBHOOK_BEARER_TOKEN
```

### 3.4. Integration & Acceptance Tests (Opt-in — chỉ chạy trên container cô lập)

```powershell
# BHXH Query API Integration
$env:RUN_BHXH_INTEGRATION_TESTS = "1"
$env:BHXH_TEST_API_URL = "http://127.0.0.1:8006"
$env:BHXH_TEST_BEARER_TOKEN = "<your_bhxh_bearer_token>"
.\.venv\Scripts\python.exe -B -m pytest -v tests/integration/test_bhxh_query_api_integration.py
Remove-Item Env:RUN_BHXH_INTEGRATION_TESTS, Env:BHXH_TEST_API_URL, Env:BHXH_TEST_BEARER_TOKEN

# Camera Query API v1 & v2 Integration
$env:RUN_CAMERA_V2_INTEGRATION_TESTS = "1"
$env:CAMERA_TEST_API_URL = "http://127.0.0.1:8002"
$env:CAMERA_TEST_V2_BEARER_TOKEN = "<your_camera_v2_bearer_token>"
$env:CAMERA_TEST_V1_API_KEY = "<your_camera_v1_api_key>"
.\.venv\Scripts\python.exe -B -m pytest -v tests/integration/test_camera_query_api_v2_integration.py
Remove-Item Env:RUN_CAMERA_V2_INTEGRATION_TESTS, Env:CAMERA_TEST_API_URL, Env:CAMERA_TEST_V2_BEARER_TOKEN, Env:CAMERA_TEST_V1_API_KEY

# Camera Query API v2 Acceptance (cần isolated PG & Camera API)
$env:RUN_CAMERA_V2_ACCEPTANCE_TESTS = "1"
$env:CAMERA_TEST_API_URL = "http://127.0.0.1:8002"
$env:CAMERA_TEST_V1_API_KEY = "<your_camera_v1_api_key>"
$env:CAMERA_TEST_V2_BEARER_TOKEN = "<your_camera_v2_bearer_token>"
$env:CAMERA_TEST_PG_HOST = "127.0.0.1"
$env:CAMERA_TEST_PG_PORT = "5432"
$env:CAMERA_TEST_PG_DB = "postgres"
$env:CAMERA_TEST_PG_USER = "camera_query_ro"
$env:CAMERA_TEST_PG_PASSWORD = "<your_isolated_pg_ro_password>"
.\.venv\Scripts\python.exe -B -m pytest -v tests/acceptance/test_camera_query_api_v2_acceptance.py
Remove-Item Env:RUN_CAMERA_V2_ACCEPTANCE_TESTS, Env:CAMERA_TEST_API_URL, Env:CAMERA_TEST_V1_API_KEY, Env:CAMERA_TEST_V2_BEARER_TOKEN, Env:CAMERA_TEST_PG_HOST, Env:CAMERA_TEST_PG_PORT, Env:CAMERA_TEST_PG_DB, Env:CAMERA_TEST_PG_USER, Env:CAMERA_TEST_PG_PASSWORD
```

---

## 4. Báo cáo QA

Báo cáo đầy đủ phục vụ mục **12.5. Unit Testing** xem tại [`docs/QA_UNIT_TEST_REPORT.md`](../docs/QA_UNIT_TEST_REPORT.md).
