FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OUT_DATA_DIR=/data/out_data \
    OUT_SQL_DIR=/app/sql/out_init

WORKDIR /app

COPY services/out_consumer/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 appuser \
    && mkdir -p /data/out_data \
    && chown -R appuser:appuser /data/out_data

COPY services/out_consumer/out_consumer ./out_consumer
COPY database/out_init/001_bhxh.sql ./sql/out_init/001_bhxh.sql
COPY database/out_init/002_camera.sql ./sql/out_init/002_camera.sql
COPY database/out_init/003_telecom.sql ./sql/out_init/003_telecom.sql
COPY database/out_init/004_vehicle.sql ./sql/out_init/004_vehicle.sql
COPY database/out_init/005_processing_metadata.sql ./sql/out_init/005_processing_metadata.sql

USER appuser

ENTRYPOINT ["python", "-m", "out_consumer"]
