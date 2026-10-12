from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from typing import Literal
import subprocess
import os
import uuid

app = FastAPI(title="ffmpeg-service")

VIDEO_DIR = "/data/videos"
CLIPS_DIR = os.path.join(VIDEO_DIR, "clips")
os.makedirs(CLIPS_DIR, exist_ok=True)


class ClipRequest(BaseModel):
    input_path: str
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    mode: Literal["crop", "blur"] = "crop"
    width: int = 1080
    height: int = 1920


def safe_input_path(path: str) -> str:
    resolved = os.path.realpath(path)
    if not resolved.startswith(os.path.realpath(VIDEO_DIR) + os.sep):
        raise HTTPException(status_code=400, detail="input_path fuera del directorio permitido.")
    if not os.path.isfile(resolved):
        raise HTTPException(status_code=404, detail="El archivo de entrada no existe.")
    return resolved


def build_filter(mode: str, width: int, height: int) -> str:
    cover = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    if mode == "crop":
        return cover
    blur_bg = f"{cover},boxblur=luma_radius=20:luma_power=1[bg]"
    fg = f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease[fg]"
    return f"{fg};[0:v]{blur_bg};[bg][fg]overlay=(W-w)/2:(H-h)/2"


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/clip")
def clip_video(req: ClipRequest):
    if req.end <= req.start:
        raise HTTPException(status_code=400, detail="'end' debe ser mayor que 'start'.")

    input_path = safe_input_path(req.input_path)
    clip_id = str(uuid.uuid4())
    output_path = os.path.join(CLIPS_DIR, f"{clip_id}.mp4")
    duration = req.end - req.start

    vf = build_filter(req.mode, req.width, req.height)
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(req.start),
        "-i", input_path,
        "-t", str(duration),
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        output_path,
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise HTTPException(status_code=500, detail=result.stderr)

    return {
        "status": "success",
        "clip_id": clip_id,
        "path": output_path,
        "start": req.start,
        "end": req.end,
        "duration": duration,
        "mode": req.mode,
        "width": req.width,
        "height": req.height,
    }
