from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import os

app = FastAPI(title="upload-service")

VIDEO_DIR = "/data/videos"


class UploadRequest(BaseModel):
    clip_path: str
    caption: str = ""


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/upload")
def upload_video(req: UploadRequest):
    resolved = os.path.realpath(req.clip_path)
    if not resolved.startswith(os.path.realpath(VIDEO_DIR) + os.sep):
        raise HTTPException(status_code=400, detail="clip_path fuera del directorio permitido.")
    if not os.path.isfile(resolved):
        raise HTTPException(status_code=404, detail="El clip no existe.")

    # TODO: implementar publicación con la Content Posting API de TikTok
    # (OAuth + POST /v2/post/publish/video/init_upload/ + subida por chunks)
    raise HTTPException(status_code=501, detail="Upload a TikTok aún no implementado.")
