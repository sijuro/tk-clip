FROM python:3.12-slim

# libgomp1: requerido por CTranslate2 (OpenMP).
RUN apt-get update && \
    apt-get install -y --no-install-recommends libgomp1 && \
    rm -rf /var/lib/apt/lists/*

# faster-whisper + librerías NVIDIA (cuBLAS/cuDNN 9) + SDK OpenAI (DeepSeek).
RUN pip install --no-cache-dir \
    fastapi "uvicorn[standard]" \
    faster-whisper "av<19" \
    nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*" nvidia-cuda-runtime-cu12 \
    openai

# CTranslate2 (faster-whisper) carga cuBLAS/cuDNN/cudart por dlopen en tiempo de
# ejecución; glibc cachea LD_LIBRARY_PATH al arrancar, así que debe fijarse aquí.
ENV LD_LIBRARY_PATH="/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib:/usr/local/lib/python3.12/site-packages/nvidia/cuda_runtime/lib"

WORKDIR /app

RUN mkdir -p /data/videos
EXPOSE 8003

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8003", "--reload", "--reload-dir", "/app"]
