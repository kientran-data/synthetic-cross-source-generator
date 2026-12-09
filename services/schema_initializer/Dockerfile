FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SCHEMA_INIT_SQL_DIR=/app/sql

WORKDIR /app

COPY services/schema_initializer/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 appuser

COPY services/schema_initializer/main.py ./main.py
COPY database/init/001_social_insurance.sql ./sql/init/001_social_insurance.sql
COPY database/init/002_camera_observations.sql ./sql/init/002_camera_observations.sql
COPY database/migrations/002_camera_query_indexes.sql ./sql/migrations/002_camera_query_indexes.sql

USER appuser

CMD ["python", "/app/main.py"]
