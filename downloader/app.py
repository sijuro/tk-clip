from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import subprocess
import os
import json
import uuid
import logging

logger = logging.getLogger("downloader")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    logger.propagate = False

app = FastAPI(title="downloader")

OUTPUT_DIR = "/data/videos"
os.makedirs(OUTPUT_DIR, exist_ok=True)

COOKIES_FILE = os.getenv("COOKIES_FILE", "/app/cookies.txt")

CLIP_MIN_SECONDS = float(os.getenv("CLIP_MIN_SECONDS", "30"))
CLIP_MAX_SECONDS = float(os.getenv("CLIP_MAX_SECONDS", "60"))


class VideoRequest(BaseModel):
    url: str
    clip_min_seconds: float | None = None
    clip_max_seconds: float | None = None


def probe(path: str) -> dict:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height:format=duration",
        "-of", "json",
        path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return {}
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return {}
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    duration = fmt.get("duration")
    return {
        "width": stream.get("width"),
        "height": stream.get("height"),
        "duration": float(duration) if duration is not None else None,
    }


def run_ytdlp(cmd: list, file_id: str):
    logger.info("[%s] Ejecutando yt-dlp: %s", file_id, " ".join(cmd))
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    output_lines = []
    for line in process.stdout:
        line = line.rstrip()
        output_lines.append(line)
        if line:
            logger.info("[%s] yt-dlp: %s", file_id, line)
    process.wait()
    return process.returncode, "\n".join(output_lines)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/download")
def download_video(req: VideoRequest):
    file_id = str(uuid.uuid4())
    output_template = f"{OUTPUT_DIR}/{file_id}.%(ext)s"
    logger.info("[%s] Nueva solicitud de descarga: %s", file_id, req.url)

    cookies_args = []
    if os.path.isfile(COOKIES_FILE):
        cookies_args = ["--cookies", COOKIES_FILE]
        logger.info("[%s] Usando cookies: %s", file_id, COOKIES_FILE)

    cmd = [
        "yt-dlp",
        "--newline",
        "--no-color",
        "--progress-delta", "10",
        "--ignore-errors",
        *cookies_args,
        "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "--merge-output-format", "mp4",
        "-o", output_template,
        req.url,
    ]

    returncode, output = run_ytdlp(cmd, file_id)
    if returncode != 0:
        logger.error("[%s] yt-dlp terminó con código %s", file_id, returncode)
        raise HTTPException(status_code=500, detail=output)

    downloaded_files = os.listdir(OUTPUT_DIR)
    target_file = next(
        (f for f in downloaded_files if f.startswith(file_id) and os.path.isfile(os.path.join(OUTPUT_DIR, f))),
        None,
    )

    if not target_file:
        logger.error("[%s] No se encontró el archivo descargado en %s", file_id, OUTPUT_DIR)
        raise HTTPException(
            status_code=500,
            detail=f"No se pudo localizar el archivo descargado.\n{output[-2000:]}",
        )

    file_path = os.path.join(OUTPUT_DIR, target_file)
    size = os.path.getsize(file_path)
    metadata = probe(file_path)
    logger.info("[%s] Descarga completada: %s (%s bytes) %s", file_id, target_file, size, metadata)

    clip_min_seconds = req.clip_min_seconds if req.clip_min_seconds is not None else CLIP_MIN_SECONDS
    clip_max_seconds = req.clip_max_seconds if req.clip_max_seconds is not None else CLIP_MAX_SECONDS

    return {
        "status": "success",
        "file_id": file_id,
        "filename": target_file,
        "path": file_path,
        "clip_min_seconds": clip_min_seconds,
        "clip_max_seconds": clip_max_seconds,
        **metadata,
    }
