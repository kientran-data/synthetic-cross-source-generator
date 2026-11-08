FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py ./main.py
ENV PYTHONUNBUFFERED=1
EXPOSE 8001
# IMPORTANT: one worker. Single checkpoint is not intended for multiple replicas.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "1"]
