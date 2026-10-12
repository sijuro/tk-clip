FROM python:3.12-slim

RUN pip install --no-cache-dir fastapi "uvicorn[standard]"

# yt-dlp standalone (binario con Python embebido)
RUN python -c "\
import urllib.request, os; \
urllib.request.urlretrieve('https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux', '/usr/local/bin/yt-dlp'); \
os.chmod('/usr/local/bin/yt-dlp', 0o755)"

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

WORKDIR /app

RUN mkdir -p /data/videos
EXPOSE 8000

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "/app"]
