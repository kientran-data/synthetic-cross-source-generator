---
title: Network Isolation & Secure Delivery Architecture
status: current
last_verified: 2026-12-09
scope: STEP-09 (Docker Network Isolation, Port Restriction & Security Hardening)
---

# Network Isolation & Secure Delivery (`docker-compose.gateway.yml`)

This document defines the isolated 3-network Docker delivery topology, published-port restrictions, credential separation, TLS preparation, and trust boundaries implemented in [`docker-compose.gateway.yml`](../docker-compose.gateway.yml).

> [!IMPORTANT]
> - **Configuration implemented vs. runtime verified:** Network isolation, port restrictions, and container hardening are implemented and validated statically via `docker compose config`. Runtime enforcement verification (live packet isolation, container readiness, TLS termination) is **deferred to STEP-14**.
> - **Not production-ready** until STEP-14 security/runtime verification and external TLS deployment are completed.

---

## 1. Docker Network Topology

```mermaid
flowchart LR
    subgraph EDGE["gateway_edge (bridge)"]
        OUT["Future OUT Consumer\n(STEP-12+)"]
        GW["node-gateway\nhost 127.0.0.1:8088 -> :8000"]
    end
    subgraph QINT["query_internal (internal: true)"]
        GW
        BHXH["bhxh-query-api\n:8005 (no host port)"]
        CAM["camera-query-api\n:8002 (no host port)"]
    end
    subgraph DBINT["database_internal (internal: true)"]
        BHXH
        CAM
        INIT["schema-initializer\n(one-shot, restart: no)"]
        PG["postgres:17\n:5432 (no host port)\nvolume: postgres_data"]
    end
    OUT --> GW
    GW --> BHXH
    GW --> CAM
    BHXH --> PG
    CAM --> PG
    INIT --> PG
```

### Service Membership by Network (Zero Implicit `default` Network)

| Service | `gateway_edge` | `query_internal` (`internal: true`) | `database_internal` (`internal: true`) | `batch_internal` (`internal: true`) | `storage_internal` (`internal: true`) | Published Host Port |
|---|---|---|---|---|---|---|
| `node-gateway` | **YES** | **YES** | **NO** | **YES** | **NO** | `${NODE_GATEWAY_HOST:-127.0.0.1}:${NODE_GATEWAY_PORT:-8088}:8000` |
| `bhxh-query-api` | **NO** | **YES** | **YES** | **NO** | **NO** | **NONE** (`expose: 8005` only) |
| `camera-query-api` | **NO** | **YES** | **YES** | **NO** | **NO** | **NONE** (`expose: 8002` only) |
| `schema-initializer` | **NO** | **NO** | **YES** | **NO** | **NO** | **NONE** |
| `postgres` | **NO** | **NO** | **YES** | **NO** | **NO** | **NONE** |
| `batch-api` | **NO** | **NO** | **NO** | **YES** | **YES** | **NONE** (`expose: 8006` only) |
| `object-storage` | **NO** | **NO** | **NO** | **NO** | **YES** | **NONE** (`9000`/`9001` private) |
| `storage-initializer` | **NO** | **NO** | **NO** | **NO** | **YES** | **NONE** |
| `batch-uploader` *(profile: `tools`)* | **NO** | **NO** | **NO** | **NO** | **YES** | **NONE** |

- `node-gateway` **cannot** reach `postgres` at the network layer (`database_internal` omitted).
- `postgres`, `bhxh-query-api`, and `camera-query-api` **cannot** join `gateway_edge`.
- Future `OUT` consumers attach **only** to `gateway_edge` (never `query_internal` or `database_internal`).

---

## 2. Secure Delivery Mode vs. Legacy Mode

| Mode | Exact Command | Active Services | Published Host Ports |
|---|---|---|---|
| **Secure Delivery Mode** | `docker compose -f docker-compose.gateway.yml up -d` | `postgres`, `schema-initializer`, `bhxh-query-api`, `camera-query-api`, `node-gateway` | **Only** `127.0.0.1:8088` (`node-gateway`) |
| **Legacy Mode** | `docker compose up -d` *(optional `--profile mongo`, `-f docker-compose.proxy.yml`)* | `postgres`, `vehicle-api`, `camera-publisher`, `camera-query-api` (v1), `camera-webhook-api`, optional `mongodb` / proxy | Legacy `127.0.0.1:5432, 8000, 8001, 8002, 8080` |
| **Transitional Query Override** | `docker compose -f docker-compose.yml -f docker-compose.query.yml up -d` | Legacy stack + `schema-initializer` + `bhxh-query-api` + Camera v2 | Retains legacy ports (not network-isolated) |

> [!WARNING]
> **Do not run Legacy Mode and Secure Delivery Mode concurrently.** Both configurations manage container `synthetic-postgres` and named volume `postgres_data`. Stop one stack (`docker compose stop`, never `down -v`) before starting the other.

---

## 3. Credential Separation Matrix

No container receives the entire `.env` file via `env_file`. Each container receives only its minimum required secrets:

| Container | DB Admin Creds | `bhxh_query_ro` | `camera_query_ro` | `NODE_GATEWAY_BEARER_TOKEN` | `BHXH_API_BEARER_TOKEN` | `CAMERA_QUERY_V2_BEARER_TOKEN` | `CAMERA_QUERY_API_KEY` |
|---|---|---|---|---|---|---|---|
| `postgres` | YES | NO | NO | NO | NO | NO | NO |
| `schema-initializer` | YES | Password (create only) | Password (create only) | NO | NO | NO | NO |
| `bhxh-query-api` | **NO** | **YES** | NO | NO | **YES** | NO | NO |
| `camera-query-api` | **NO** | NO | **YES** (both v1 & v2) | NO | NO | **YES** | YES (v1 import guard) |
| `node-gateway` | **NO** | **NO** | **NO** | **YES** | **YES** | **YES** | NO |
| Future `OUT` | **NO** | **NO** | **NO** | **YES** | **NO** | **NO** | NO |

---

## 4. Container Hardening

Applied to all four Python application containers (`schema-initializer`, `bhxh-query-api`, `camera-query-api`, `node-gateway`):

- Non-root runtime (`appuser`, UID `10001`).
- `security_opt: ["no-new-privileges:true"]`.
- `cap_drop: ["ALL"]`.
- `read_only: true` root filesystem with minimal `tmpfs: ["/tmp:rw,noexec,nosuid,size=64m"]`.
- Zero privileged containers, zero Docker socket mounts, zero `network_mode: host`, zero unnecessary host mounts.
- Gateway OpenAPI/Swagger UI disabled by default (`NODE_GATEWAY_ENABLE_DOCS=false`); no permissive CORS enabled.
- `postgres:17` preserves its standard entrypoint permissions required for PostgreSQL data directory management.

---

## 5. Startup Sequence & Manual Data Loading

```text
postgres (service_healthy)
  -> schema-initializer (service_completed_successfully, restart: "no")
    -> bhxh-query-api (service_healthy) + camera-query-api (service_healthy)
      -> node-gateway (host 127.0.0.1:8088 -> :8000)
```

1. Copy `.env.example` to `.env` and populate distinct strong secrets (`POSTGRES_PASSWORD`, `BHXH_DB_READER_PASSWORD`, `CAMERA_DB_READER_PASSWORD`, `BHXH_API_BEARER_TOKEN`, `CAMERA_QUERY_V2_BEARER_TOKEN`, `NODE_GATEWAY_BEARER_TOKEN`, `CAMERA_QUERY_API_KEY`).
2. Start the secure stack:
   ```bash
   docker compose -f docker-compose.gateway.yml up -d
   ```
3. Verify `schema-initializer` exited `0` and `GET http://127.0.0.1:8088/health` returns `HTTP 200` (`bhxh: ready`, `camera: ready`).
4. **Manual data loading** (automatic CSV loading is disabled): Because PostgreSQL port `5432` is intentionally **not published** to the host in Secure Delivery Mode, operators load CSV files via `docker exec -i synthetic-postgres psql -v ON_ERROR_STOP=1 -U <POSTGRES_USER> -d <POSTGRES_DB> -c "COPY ... FROM STDIN WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')"` streaming the local CSV over stdin (no server filesystem permissions required, no host port needed).
5. Query loaded data immediately through `http://127.0.0.1:8088/api/v1/bhxh` and `http://127.0.0.1:8088/api/v1/camera/observations`.

---

## 6. TLS Preparation

- **Localhost development:** Plain HTTP on `127.0.0.1:8088` and internal Docker bridge networks (`query_internal`) is acceptable.
- **Remote `OUT` access:** Never send Bearer tokens over unencrypted public networks. Terminate HTTPS/TLS at an external trusted reverse proxy or load balancer (Nginx, Envoy, Caddy, or cloud LB) forwarding to `127.0.0.1:8088`, configured with CA-issued certificates, TLS 1.2+, and host firewall rules.
- **Optional direct TLS validation:** `node-gateway` provides fail-closed `NODE_GATEWAY_TLS_ENABLED` / `NODE_GATEWAY_TLS_CERTFILE` / `NODE_GATEWAY_TLS_KEYFILE` checks (never auto-generates self-signed certificates, never commits private keys). Upstream HTTPS calls via HTTPX always enforce `verify=True`.
- **Current status:** `TLS_CONFIGURATION: PREPARED`, `TLS_RUNTIME_VERIFIED: NO`.

---

## 7. Security Trust Boundaries & Known Limitations

- **Host & Docker daemon trust boundary:** Host administrators and any user with access to the Docker daemon socket can inspect containers, volumes, and networks; Docker networking does not defend against compromised host/daemon administrators.
- **Encryption at rest:** Encryption of `postgres_data` volumes and backups is an infrastructure/host storage responsibility and is not automatically provided by Docker networking.
- **Rate limiting & WAF:** Not yet implemented at the Gateway layer; recommended at the external reverse proxy/LB for production deployments.
- **Deferred verification (STEP-14):** Live container network-isolation tests (proving `node-gateway` cannot connect to `postgres:5432`, proving backend ports are unreachable from host), live token-injection tests, and TLS termination tests are scheduled for **STEP-14**.
