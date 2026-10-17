FROM python:3.12-slim

# libgomp1: requerido por CTranslate2 (OpenMP).
RUN apt-get update && \
    apt-get install -y --no-install-recommends libgomp1 && \
    rm -rf /var/lib/apt/lists/*

# faster-whisper (solo CPU) + SDK OpenAI (DeepSeek).
# Las librerías NVIDIA (cuBLAS/cuDNN) solo hacen falta con GPU; en CPU son peso muerto.
RUN pip install --no-cache-dir \
    fastapi "uvicorn[standard]" \
    faster-whisper "av<19" \
    openai

WORKDIR /app

RUN mkdir -p /data/videos
EXPOSE 8003

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8003", "--reload", "--reload-dir", "/app"]
