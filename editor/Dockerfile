FROM python:3.12-slim

# libgomp1: OpenMP (CTranslate2/ultralytics).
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

# Dependencias de Autocrop-vertical (opencv-headless, scenedetect, ultralytics/torch).
# torch en versión CPU (servidor sin GPU): YOLOv8/Autocrop detecta que no hay CUDA
# y procesa por CPU. Mucho más ligero que el wheel cu121 (~2 GB) que usábamos con la GTX 1050.
RUN pip install --no-cache-dir torch==2.4.1 torchvision==0.19.1 --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir \
    fastapi "uvicorn[standard]" \
    "opencv-python-headless<5" "opencv-python<5" \
    "scenedetect>=0.6,<0.7" \
    "ultralytics>=8.0,<9.0" \
    tqdm numpy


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

# Detector de caras por DNN (OpenCV res10 SSD) para que Autocrop-vertical
# centre el recorte en la cara de forma robusta (mejor que Haar).
RUN mkdir -p /opt/face-detector && \
    python -c "import urllib.request; urllib.request.urlretrieve('https://raw.githubusercontent.com/opencv/opencv/master/samples/dnn/face_detector/deploy.prototxt', '/opt/face-detector/deploy.prototxt')" && \
    python -c "import urllib.request; urllib.request.urlretrieve('https://github.com/opencv/opencv_3rdparty/raw/dnn_samples_face_detector_20170830/res10_300x300_ssd_iter_140000.caffemodel', '/opt/face-detector/res10_300x300_ssd_iter_140000.caffemodel')"

# Autocrop-vertical embebido en la imagen (clon a un commit fijo)
ARG AUTOCROP_REV=e02663944597b89b63c7fbfda3ed7166954f5724
RUN git clone https://github.com/kamilstanuch/Autocrop-vertical.git /opt/autocrop-vertical && \
    git -C /opt/autocrop-vertical checkout ${AUTOCROP_REV} && \
    rm -rf /opt/autocrop-vertical/.git

# Parche: si no hay cortes de escena (toma estática), tratar el vídeo como una única escena
COPY patch_autocrop.py /tmp/patch_autocrop.py
RUN python /tmp/patch_autocrop.py

# Parche: detección de caras con DNN (res10 SSD) en Autocrop-vertical para
# centrar el recorte en la cara (con Haar como respaldo).
COPY patch_face_detection.py /tmp/patch_face_detection.py
RUN python /tmp/patch_face_detection.py

# Parche: seguimiento de cara frame a frame (recorte adaptativo al movimiento).
COPY patch_face_tracking.py /tmp/patch_face_tracking.py
RUN python /tmp/patch_face_tracking.py

# Parche: silenciar el progreso de ffmpeg interno (-nostats) para evitar el deadlock
# por stderr lleno cuando el procesado es lento.
COPY patch_ffmpeg_stats.py /tmp/patch_ffmpeg_stats.py
RUN python /tmp/patch_ffmpeg_stats.py

WORKDIR /app

EXPOSE 8001

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8001", "--reload", "--reload-dir", "/app"]
