FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BATCH_SOURCES_DIR=/data/sources

WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 appuser

COPY batch_uploader ./batch_uploader

USER appuser

ENTRYPOINT ["python", "-m", "batch_uploader"]
