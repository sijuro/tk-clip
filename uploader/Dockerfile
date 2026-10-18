FROM python:3.12-slim

RUN pip install --no-cache-dir fastapi "uvicorn[standard]" httpx

WORKDIR /app

RUN mkdir -p /data/videos
EXPOSE 8002

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8002", "--reload", "--reload-dir", "/app"]
