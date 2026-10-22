"""API del servicio control: campañas, vídeos, clips y agenda.

- La web consume `/api/*`.
- El worker de Prefect y el bot consumen `/internal/*` con token compartido.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from bot_client import BOT_URL
from db import Campaign, Clip, SessionLocal, Video, get_db, init_db
from prefect_client import PREFECT_API_URL, PrefectError
from schemas import (
    CampaignCreate,
    CampaignPatch,
    ClipReschedule,
    ClipsReport,
    DecisionRequest,
    ProcessQueueRequest,
    UploadStatusRequest,
    VideoStatusUpdate,
    VideosCreate,
)
from serializers import campaign_to_dict, clip_context, clip_to_dict, video_to_dict
from services import (
    VIDEO_DIR,
    approve_clip,
    cleanup_terminal_clips,
    create_videos,
    dispatch_queued_videos,
    generation_busy,
    new_id,
    process_queue,
    queued_videos,
    reject_clip,
    report_clips,
    report_video_status,
    reschedule_clip,
    restore_clip,
    upload_now,
    upload_status,
)

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("control")

INTERNAL_TOKEN = os.getenv("CONTROL_TOKEN", "change-me")
PIPELINE_DISPATCH_SECONDS = float(os.getenv("PIPELINE_DISPATCH_SECONDS", "15"))


def _dispatch_with_new_session() -> None:
    db = SessionLocal()
    try:
        dispatch_queued_videos(db)
    finally:
        db.close()


async def _pipeline_loop() -> None:
    """Red de seguridad: arranca vídeos en cola aunque se pierda un evento."""
    while True:
        try:
            await asyncio.to_thread(_dispatch_with_new_session)
        except Exception:  # noqa: BLE001 - el bucle no debe morir
            logger.exception("Fallo en el dispatcher periódico de generación")
        await asyncio.sleep(PIPELINE_DISPATCH_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        cleanup_terminal_clips(db)
    except Exception:  # noqa: BLE001 - nunca impedir el arranque
        logger.exception("Fallo limpiando ficheros de clips cerrados")
    finally:
        db.close()
    task = asyncio.create_task(_pipeline_loop())
    logger.info(
        "control listo (db=%s, prefect=%s, dispatch=%ss)",
        os.getenv("DATABASE_URL"),
        PREFECT_API_URL,
        PIPELINE_DISPATCH_SECONDS,
    )
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="tk-clip control", lifespan=lifespan)

# La web se sirve en otro puerto en desarrollo (Vite). En producción puede
# servirse desde el mismo origen; el proxy de Vite evita CORS, pero lo dejamos
# abierto para pruebas locales.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def require_internal(x_internal_token: str | None = Header(default=None)) -> None:
    if x_internal_token != INTERNAL_TOKEN:
        raise HTTPException(status_code=401, detail="token interno inválido")


def _campaign(db: Session, campaign_id: str) -> Campaign:
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaña no encontrada")
    return campaign


def _video(db: Session, video_id: str) -> Video:
    video = db.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Vídeo no encontrado")
    return video


def _clip(db: Session, clip_id: str) -> Clip:
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise HTTPException(status_code=404, detail="Clip no encontrado")
    return clip


@app.exception_handler(ValueError)
async def _value_error(_: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(PrefectError)
async def _prefect_error(_: Request, exc: PrefectError) -> JSONResponse:
    logger.error("Prefect: %s", exc)
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.get("/api/health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {
        "status": "ok",
        "database": os.getenv("DATABASE_URL", "sqlite"),
        "prefect": PREFECT_API_URL,
        "bot": BOT_URL,
        "dispatch_seconds": PIPELINE_DISPATCH_SECONDS,
        "now": datetime.now(timezone.utc).isoformat(),
    }


# --- Campañas ---
@app.get("/api/campaigns")
def list_campaigns(db: Session = Depends(get_db)) -> list[dict]:
    campaigns = db.query(Campaign).order_by(Campaign.updated_at.desc()).all()
    return [campaign_to_dict(campaign) for campaign in campaigns]


@app.post("/api/campaigns")
def create_campaign(
    payload: CampaignCreate, db: Session = Depends(get_db)
) -> dict:
    rules = payload.rules.model_dump(mode="json")
    campaign = Campaign(
        id=new_id(),
        name=payload.name.strip(),
        status="active" if payload.urls else "draft",
        rules_json=json.dumps(rules, ensure_ascii=False),
    )
    db.add(campaign)
    db.flush()
    create_videos(db, campaign, payload.urls, payload.caption)
    db.commit()
    db.refresh(campaign)

    # Solo arranca el primer vídeo. El resto espera a que se vayan acabando
    # los clips del anterior (lo decide el dispatcher).
    dispatch_queued_videos(db, force=True)
    db.refresh(campaign)
    logger.info(
        "Campaña %s creada con %d vídeo(s)", campaign.id, len(campaign.videos)
    )
    return campaign_to_dict(campaign)


@app.get("/api/campaigns/{campaign_id}")
def get_campaign(campaign_id: str, db: Session = Depends(get_db)) -> dict:
    return campaign_to_dict(_campaign(db, campaign_id))


@app.patch("/api/campaigns/{campaign_id}")
def patch_campaign(
    campaign_id: str, payload: CampaignPatch, db: Session = Depends(get_db)
) -> dict:
    campaign = _campaign(db, campaign_id)
    if payload.name is not None:
        campaign.name = payload.name.strip()
    if payload.status is not None:
        campaign.status = payload.status
    if payload.rules is not None:
        campaign.rules_json = json.dumps(
            payload.rules.model_dump(mode="json"), ensure_ascii=False
        )
    db.commit()
    db.refresh(campaign)
    if payload.status == "active" and campaign.status == "active":
        dispatch_queued_videos(db, force=True)
        db.refresh(campaign)
    return campaign_to_dict(campaign)


@app.post("/api/campaigns/{campaign_id}/videos")
def add_videos(
    campaign_id: str, payload: VideosCreate, db: Session = Depends(get_db)
) -> dict:
    campaign = _campaign(db, campaign_id)
    create_videos(db, campaign, payload.urls, payload.caption)
    if campaign.status == "draft":
        campaign.status = "active"
    db.commit()
    db.refresh(campaign)
    dispatch_queued_videos(db, force=True)
    db.refresh(campaign)
    return campaign_to_dict(campaign)


# --- Vídeos ---
@app.post("/api/videos/{video_id}/retry")
def retry_video(video_id: str, db: Session = Depends(get_db)) -> dict:
    video = _video(db, video_id)
    video.clips.clear()
    video.status = "queued"
    video.error = None
    video.flow_run_id = None
    db.commit()
    dispatch_queued_videos(db, force=True)
    db.refresh(video)
    return video_to_dict(video)


# --- Cola de procesamiento ---
def _queue_payload(db: Session) -> dict:
    return {
        "busy": generation_busy(db),
        "videos": [
            video_to_dict(video)
            for video in queued_videos(db)
            if not video.flow_run_id
        ],
    }


def _launched_or_error(video: Video) -> dict:
    if not video.flow_run_id:
        raise HTTPException(
            status_code=502,
            detail=video.error or "No se pudo lanzar el vídeo en Prefect",
        )
    return video_to_dict(video)


@app.get("/api/queue")
def api_queue(db: Session = Depends(get_db)) -> dict:
    return _queue_payload(db)


@app.post("/api/queue/process")
def api_process_queue(
    payload: ProcessQueueRequest | None = None, db: Session = Depends(get_db)
) -> dict:
    video = process_queue(db, payload.video_id if payload else None)
    return _launched_or_error(video)


@app.get("/internal/queue")
def internal_queue(
    db: Session = Depends(get_db),
    _: None = Depends(require_internal),
) -> dict:
    return _queue_payload(db)


@app.post("/internal/queue/process")
def internal_process_queue(
    payload: ProcessQueueRequest | None = None,
    db: Session = Depends(get_db),
    _: None = Depends(require_internal),
) -> dict:
    video = process_queue(db, payload.video_id if payload else None)
    return _launched_or_error(video)


# --- Clips ---
@app.post("/api/clips/{clip_id}/approve")
def api_approve_clip(clip_id: str, db: Session = Depends(get_db)) -> dict:
    clip = _clip(db, clip_id)
    approve_clip(db, clip, "web")
    return clip_to_dict(clip)


@app.post("/api/clips/{clip_id}/reject")
def api_reject_clip(clip_id: str, db: Session = Depends(get_db)) -> dict:
    clip = _clip(db, clip_id)
    reject_clip(db, clip, "web")
    return clip_to_dict(clip)


@app.post("/api/clips/{clip_id}/restore")
def api_restore_clip(clip_id: str, db: Session = Depends(get_db)) -> dict:
    clip = _clip(db, clip_id)
    restore_clip(db, clip)
    return clip_to_dict(clip)


@app.post("/api/clips/{clip_id}/reschedule")
def api_reschedule_clip(
    clip_id: str, payload: ClipReschedule, db: Session = Depends(get_db)
) -> dict:
    clip = _clip(db, clip_id)
    reschedule_clip(db, clip, payload.scheduled_at, "web")
    return clip_to_dict(clip)


@app.post("/api/clips/{clip_id}/upload-now")
def api_upload_now(clip_id: str, db: Session = Depends(get_db)) -> dict:
    clip = _clip(db, clip_id)
    upload_now(db, clip, "web")
    return clip_to_dict(clip)


@app.post("/internal/clips/{clip_id}/upload-now")
def internal_upload_now(
    clip_id: str,
    db: Session = Depends(get_db),
    _: None = Depends(require_internal),
) -> dict:
    clip = _clip(db, clip_id)
    upload_now(db, clip, "telegram")
    return {"status": "ok", "clip": clip_to_dict(clip)}


@app.get("/api/clips/{clip_id}/media")
def clip_media(clip_id: str, db: Session = Depends(get_db)):
    clip = _clip(db, clip_id)
    if not clip.path:
        raise HTTPException(status_code=404, detail="El clip no tiene fichero")
    path = os.path.realpath(clip.path)
    if not path.startswith(VIDEO_DIR + os.sep):
        raise HTTPException(status_code=400, detail="Ruta fuera de /data/videos")
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="El fichero no existe")
    return FileResponse(path, media_type="video/mp4", filename=os.path.basename(path))


# --- API interna (worker de Prefect y bot) ---
@app.post("/internal/videos/{video_id}/status")
def internal_video_status(
    video_id: str,
    payload: VideoStatusUpdate,
    db: Session = Depends(get_db),
    _: None = Depends(require_internal),
) -> dict:
    video = _video(db, video_id)
    report_video_status(
        db,
        video,
        payload.status,
        title=payload.title,
        flow_run_id=payload.flow_run_id,
        error=payload.error,
    )
    return {"status": "ok", "video": video_to_dict(video)}


@app.post("/internal/videos/{video_id}/clips")
def internal_video_clips(
    video_id: str,
    payload: ClipsReport,
    db: Session = Depends(get_db),
    _: None = Depends(require_internal),
) -> dict:
    video = _video(db, video_id)
    clips = report_clips(
        db,
        video,
        [item.model_dump() for item in payload.clips],
        [item.model_dump() for item in payload.failed],
        complete=payload.complete,
        source_path=payload.source_path,
    )
    return {"status": "ok", "clips": [clip_to_dict(clip) for clip in clips]}


@app.get("/internal/clips/{clip_id}")
def internal_get_clip(
    clip_id: str,
    db: Session = Depends(get_db),
    _: None = Depends(require_internal),
) -> dict:
    return clip_context(_clip(db, clip_id))


@app.post("/internal/clips/{clip_id}/decision")
def internal_clip_decision(
    clip_id: str,
    payload: DecisionRequest,
    db: Session = Depends(get_db),
    _: None = Depends(require_internal),
) -> dict:
    clip = _clip(db, clip_id)
    if payload.action == "approve":
        approve_clip(db, clip, payload.via)
    else:
        reject_clip(db, clip, payload.via)
    return clip_context(clip)


@app.post("/internal/clips/{clip_id}/upload-status")
def internal_upload_status(
    clip_id: str,
    payload: UploadStatusRequest,
    db: Session = Depends(get_db),
    _: None = Depends(require_internal),
) -> dict:
    clip = upload_status(db, _clip(db, clip_id), payload.status, payload.detail)
    return {"status": "ok", "clip": clip_to_dict(clip)}
