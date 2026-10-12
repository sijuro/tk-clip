from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import subprocess
import os
import re
import glob
import json
import uuid
import logging

logger = logging.getLogger("download-service")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    logger.propagate = False

app = FastAPI(title="download-service")

OUTPUT_DIR = "/data/videos"
TRANSCRIPTS_DIR = os.path.join(OUTPUT_DIR, "transcripts")
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(TRANSCRIPTS_DIR, exist_ok=True)

TIMESTAMP_RE = re.compile(r"^(?P<start>\d{1,2}:\d{2}:\d{2}\.\d{3,})\s*-->\s*(?P<end>\d{1,2}:\d{2}:\d{2}\.\d{3,})")
TAG_RE = re.compile(r"<[^>]+>")
ENTITIES = {"&nbsp;": " ", "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'"}


class VideoRequest(BaseModel):
    url: str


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


def timestamp_to_seconds(value: str) -> float:
    parts = value.split(":")
    hours, minutes, seconds = 0, 0, 0.0
    if len(parts) == 3:
        hours, minutes, seconds = int(parts[0]), int(parts[1]), float(parts[2])
    elif len(parts) == 2:
        minutes, seconds = int(parts[0]), float(parts[1])
    else:
        seconds = float(parts[0])
    return hours * 3600 + minutes * 60 + seconds


def clean_text(text: str) -> str:
    text = TAG_RE.sub("", text)
    for entity, char in ENTITIES.items():
        text = text.replace(entity, char)
    return text.strip()


def parse_vtt(path: str) -> dict:
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        lines = handle.read().splitlines()

    language = None
    segments = []
    current = None

    for raw_line in lines:
        line = raw_line.strip()
        if not language and line.lower().startswith("language:"):
            language = line.split(":", 1)[1].strip()
            continue
        match = TIMESTAMP_RE.match(line)
        if match:
            if current and current["text"]:
                segments.append(current)
            current = {
                "start": timestamp_to_seconds(match.group("start")),
                "end": timestamp_to_seconds(match.group("end")),
                "text": "",
            }
            continue
        if current is not None:
            if not line:
                if current["text"]:
                    segments.append(current)
                current = None
            else:
                text = clean_text(line)
                if text:
                    current["text"] = f'{current["text"]} {text}'.strip()

    if current and current["text"]:
        segments.append(current)

    return {"language": language, "segments": segments}


def collect_transcripts(file_id: str) -> dict:
    files = sorted(glob.glob(os.path.join(TRANSCRIPTS_DIR, f"{file_id}*.vtt")))
    if not files:
        return {"languages": [], "primary": None, "segments": [], "all": {}, "files": {}}

    all_segments = {}
    file_map = {}
    for path in files:
        parsed = parse_vtt(path)
        lang = parsed["language"]
        if not lang:
            name = os.path.basename(path)[len(file_id):].lstrip(".").rsplit(".", 1)[0]
            lang = name or "unknown"
        lang = lang.strip().lower()
        if lang in all_segments:
            continue
        all_segments[lang] = parsed["segments"]
        file_map[lang] = path

    languages = list(all_segments.keys())
    primary = languages[0] if languages else None
    return {
        "languages": languages,
        "primary": primary,
        "segments": all_segments.get(primary, []),
        "all": all_segments,
        "files": file_map,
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

    cmd = [
        "yt-dlp",
        "--newline",
        "--no-color",
        "--ignore-errors",
        "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "--merge-output-format", "mp4",
        "-o", output_template,
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs", "es.*",
        "--sub-format", "vtt",
        "-o", f"subtitle:{TRANSCRIPTS_DIR}/{file_id}.%(ext)s",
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

    transcript = collect_transcripts(file_id)
    if transcript["languages"]:
        transcript_path = os.path.join(TRANSCRIPTS_DIR, f"{file_id}.json")
        with open(transcript_path, "w", encoding="utf-8") as handle:
            json.dump(transcript, handle, ensure_ascii=False, indent=2)
        logger.info(
            "[%s] Transcripción guardada: %s idioma(s) %s",
            file_id, len(transcript["languages"]), transcript["languages"],
        )
    else:
        logger.warning("[%s] No se encontraron subtítulos para este vídeo", file_id)

    return {
        "status": "success",
        "file_id": file_id,
        "filename": target_file,
        "path": file_path,
        **metadata,
        "transcript": transcript,
    }
