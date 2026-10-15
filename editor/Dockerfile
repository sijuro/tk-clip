FROM python:3.12-slim

# libgomp1: requerido por CTranslate2 (OpenMP).
# fonts-liberation: fuentes para el filtro `subtitles` de ffmpeg (libass).
# git: solo para clonar Autocrop-vertical durante el build.
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        libgomp1 fonts-liberation git \
        libxcb1 libgl1 libglib2.0-0 && \
    rm -rf /var/lib/apt/lists/*

# Fuente redondeada Quicksand (Bold) para subtítulos y cartel.
# Se descarga e instala en /usr/share/fonts para que la imagen sea autocontenida.
# En runtime también está en /app/fonts (bind-mount) y se localiza vía FONTCONFIG_FILE,
# así que NO hay que reconstruir la imagen si se cambia la fuente.
RUN mkdir -p /usr/share/fonts/truetype/tkclip && \
    python -c "import urllib.request; urllib.request.urlretrieve('https://cdn.jsdelivr.net/fontsource/fonts/quicksand@latest/latin-700-normal.ttf', '/usr/share/fonts/truetype/tkclip/Quicksand-Bold.ttf')"

# faster-whisper + librerías NVIDIA (cuBLAS/cuDNN 9) + SDK OpenAI (DeepSeek)
# + dependencias de Autocrop-vertical (opencv-headless, scenedetect, ultralytics/torch).
# torch se instala en modo CPU-only: la GTX 1050 (driver CUDA 12.3) no puede usar
# torch compilado con CUDA 13, y así se evitan ~2 GB de librerías CUDA innecesarias.
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir \
    fastapi "uvicorn[standard]" \
    faster-whisper "av<19" \
    nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*" nvidia-cuda-runtime-cu12 \
    openai \
    "opencv-python-headless<5" "opencv-python<5" \
    "scenedetect>=0.6,<0.7" \
    "ultralytics>=8.0,<9.0" \
    tqdm numpy

# CTranslate2 (faster-whisper) carga cuBLAS/cuDNN/cudart por dlopen en tiempo de
# ejecución; glibc cachea LD_LIBRARY_PATH al arrancar, así que debe fijarse aquí.
ENV LD_LIBRARY_PATH="/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib:/usr/local/lib/python3.12/site-packages/nvidia/cuda_runtime/lib"

# ffmpeg + ffprobe estáticos (sin apt-get)
RUN python -c "\
import urllib.request, tarfile, shutil, glob, os; \
urllib.request.urlretrieve('https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz', '/tmp/ffmpeg.tar.xz'); \
tarfile.open('/tmp/ffmpeg.tar.xz').extractall('/tmp', filter='data'); \
d = glob.glob('/tmp/ffmpeg-*-amd64-static')[0]; \
shutil.move(d + '/ffmpeg', '/usr/local/bin/ffmpeg'); \
shutil.move(d + '/ffprobe', '/usr/local/bin/ffprobe'); \
os.chmod('/usr/local/bin/ffmpeg', 0o755); \
os.chmod('/usr/local/bin/ffprobe', 0o755); \
shutil.rmtree(d); \
os.remove('/tmp/ffmpeg.tar.xz')"

# Autocrop-vertical embebido en la imagen (clon a un commit fijo)
ARG AUTOCROP_REV=e02663944597b89b63c7fbfda3ed7166954f5724
RUN git clone https://github.com/kamilstanuch/Autocrop-vertical.git /opt/autocrop-vertical && \
    git -C /opt/autocrop-vertical checkout ${AUTOCROP_REV} && \
    rm -rf /opt/autocrop-vertical/.git

# Parche: si no hay cortes de escena (toma estática), tratar el vídeo como una única escena
COPY patch_autocrop.py /tmp/patch_autocrop.py
RUN python /tmp/patch_autocrop.py

WORKDIR /app

EXPOSE 8001

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8001", "--reload", "--reload-dir", "/app"]
