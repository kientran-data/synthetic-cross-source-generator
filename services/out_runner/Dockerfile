FROM python:3.13-slim

ARG TARGETARCH=amd64
ARG K6_VERSION=v2.4.0
ARG K6_SHA256_AMD64=5a5ecf23529ccf93135bc7e5b0c1cd5126ecf5f2672e22eed1556a0ab74abb87
ARG K6_SHA256_ARM64=7bb415f59d81ad649a86f6da6b3e1bd2e4e64e84909deef13e9bca70608abccb

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OUT_REPORTS_DIR=/data/reports

WORKDIR /app

# Install pinned Grafana k6 with mandatory SHA-256 verification
RUN set -eux; \
    apt-get update && apt-get upgrade -y --no-install-recommends && apt-get install -y --no-install-recommends ca-certificates curl tar; \
    if [ "${TARGETARCH}" = "amd64" ]; then \
        K6_ARCH="linux-amd64"; \
        K6_EXPECTED_SHA="${K6_SHA256_AMD64}"; \
    elif [ "${TARGETARCH}" = "arm64" ]; then \
        K6_ARCH="linux-arm64"; \
        K6_EXPECTED_SHA="${K6_SHA256_ARM64}"; \
    else \
        echo "Unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1; \
    fi; \
    TARBALL="k6-${K6_VERSION}-${K6_ARCH}.tar.gz"; \
    curl -fsSL "https://github.com/grafana/k6/releases/download/${K6_VERSION}/${TARBALL}" -o "/tmp/${TARBALL}"; \
    echo "${K6_EXPECTED_SHA}  /tmp/${TARBALL}" | sha256sum -c -; \
    tar -xzf "/tmp/${TARBALL}" -C /tmp; \
    mv "/tmp/k6-${K6_VERSION}-${K6_ARCH}/k6" /usr/local/bin/k6; \
    chmod 0755 /usr/local/bin/k6; \
    rm -rf "/tmp/${TARBALL}" "/tmp/k6-${K6_VERSION}-${K6_ARCH}"; \
    apt-get purge -y --auto-remove curl; \
    rm -rf /var/lib/apt/lists/*; \
    k6 version

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt \
    && (pip uninstall -y pip setuptools wheel || true)

COPY app /app/app
COPY performance /app/performance

RUN printf '#!/bin/sh\nexec python -m app "$@"\n' > /usr/local/bin/out-runner \
    && chmod 0755 /usr/local/bin/out-runner \
    && groupadd --system appuser \
    && useradd --system --gid appuser --home /home/appuser --create-home appuser \
    && mkdir -p /data/reports /data/downloads \
    && chown -R appuser:appuser /app /data

USER appuser

CMD ["sleep", "infinity"]
