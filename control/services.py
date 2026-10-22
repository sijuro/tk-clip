"""Lógica de negocio: lanzar vídeos, programar clips y sincronizar estado."""

from __future__ import annotations

import glob
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from bot_client import notify, send_clip, update_clip_message
from db import Campaign, Clip, Video, utcnow
from prefect_client import cancel_flow_run, create_flow_run
from scheduler import next_slot
from serializers import clip_to_dict, parse_rules

logger = logging.getLogger("control.services")
VIDEO_DIR = os.path.realpath(os.getenv("VIDEO_DIR", "/data/videos"))
CLIPS_DIR = os.path.join(VIDEO_DIR, "clips")
TRANSCRIPTS_DIR = os.path.join(VIDEO_DIR, "transcripts")
# Estados de clip cuyo fichero ya no hace falta conservar.
TERMINAL_CLIP_STATUSES = ("uploaded", "rejected")
# Estados con decisión tomada: ya no se necesita el vídeo original para
# renderizar más clips. Incluye aprobados aunque la subida siga pendiente.
SOURCE_DONE_CLIP_STATUSES = (
    "approved",
    "scheduled",
    "uploading",
    "uploaded",
    "rejected",
    "blocked",
    "upload_failed",
)

# Estados de vídeo que ocupan la fase pesada de generación (transcripción,
# cortes y render). Solo puede haber uno en todo el sistema a la vez.
ACTIVE_VIDEO_STATUSES = ("downloading", "transcribing", "planning", "rendering")
# Clips que todavía cuentan como "pendientes" para decidir cuándo arrancar el
# siguiente vídeo de la campaña. `blocked` sigue pendiente de reintento.
REMAINING_CLIP_STATUSES = ("rendered", "approved", "scheduled", "uploading", "blocked")
# Se lanza el siguiente vídeo cuando al vídeo actual le queda este número de
# clips o menos (p. ej. al subir el penúltimo, queda 1).
NEXT_VIDEO_REMAINING_THRESHOLD = 1

_dispatch_lock = threading.Lock()
# Si Prefect no responde, no reintentar en bucle ni marcar en cadena todos los
# vídeos de la cola: se espera un poco antes del siguiente intento.
_dispatch_retry_after = 0.0
DISPATCH_ERROR_BACKOFF_SECONDS = 60.0


def new_id() -> str:
    return str(uuid4())


def video_title(url: str, index: int) -> str:
    host = urlparse(url).netloc.replace("www.", "") or "vídeo"
    return f"Vídeo {index} · {host}"


def create_videos(
    db: Session, campaign: Campaign, urls: list[str], caption: str
) -> list[Video]:
    start = len(campaign.videos) + 1
    videos: list[Video] = []
    for offset, url in enumerate(urls):
        video = Video(
            id=new_id(),
            campaign_id=campaign.id,
            url=url,
            title=video_title(url, start + offset),
            caption=caption,
            status="queued",
        )
        db.add(video)
        videos.append(video)
    db.flush()
    return videos


def launch_video(db: Session, campaign: Campaign, video: Video) -> Video:
    """Crea el flow run de process-video. Si Prefect falla, queda en cola con error."""
    rules = parse_rules(campaign)
    params = {
        # El deployment trae config_path=default.yml por defecto; lo vaciamos
        # para que todos los valores vengan de las reglas de la campaña.
        "config_path": "",
        "campaign_id": campaign.id,
        "video_id": video.id,
        "url": video.url,
        "publish": False,
        "send_to_telegram": False,
        "caption": video.caption or "",
        "language": rules.get("language") or None,
        "clip_min_seconds": rules.get("clip_min_seconds"),
        "clip_max_seconds": rules.get("clip_max_seconds"),
        # La campaña trabaja en minutos por corte; el worker lo convierte
        # internamente a clips por minuto para DeepSeek.
        "minutes_per_cut": rules.get("minutes_per_cut") or 5.0,
        # El título de cada clip se compone en el worker con estas reglas.
        "extra_rules": str(rules.get("extra_rules") or ""),
        "mentions": str(rules.get("mentions") or ""),
        "hashtags": str(rules.get("hashtags") or ""),
        "mode": rules.get("mode") or "inbox",
    }
    try:
        run = create_flow_run("process-video/process-video", params)
    except Exception as exc:  # noqa: BLE001
        logger.exception("No se pudo lanzar process-video para %s", video.id)
        # Se queda en cola para reintentar más tarde; no se marca failed para no
        # encadenar fallos si Prefect está caído.
        video.status = "queued"
        video.error = f"No se pudo lanzar el pipeline: {exc}"
        video.flow_run_id = None
        db.flush()
        return video

    flow_run_id = run.get("id")
    if not flow_run_id:
        video.status = "queued"
        video.error = "Prefect no devolvió flow_run_id"
        video.flow_run_id = None
        db.flush()
        return video

    video.status = "queued"
    video.error = None
    video.flow_run_id = flow_run_id
    db.flush()
    return video


def _generation_busy(db: Session) -> bool:
    """True si ya hay un vídeo en la fase pesada o recién lanzado."""
    return (
        db.query(Video.id)
        .filter(
            or_(
                Video.status.in_(ACTIVE_VIDEO_STATUSES),
                and_(Video.status == "queued", Video.flow_run_id.isnot(None)),
            )
        )
        .first()
        is not None
    )


def _remaining_clips(db: Session, video: Video) -> int:
    return (
        db.query(Clip)
        .filter(
            Clip.video_id == video.id,
            Clip.status.in_(REMAINING_CLIP_STATUSES),
        )
        .count()
    )


def _campaign_ready_for_next(db: Session, video: Video) -> bool:
    """¿Toca lanzar este vídeo según el estado del vídeo anterior?"""
    previous = (
        db.query(Video)
        .filter(
            Video.campaign_id == video.campaign_id,
            or_(
                Video.created_at < video.created_at,
                and_(
                    Video.created_at == video.created_at,
                    Video.id < video.id,
                ),
            ),
        )
        .order_by(Video.created_at.desc(), Video.id.desc())
        .first()
    )
    if previous is None:
        # Primer vídeo de la campaña: puede empezar en cuanto haya hueco.
        return True
    if previous.status == "failed":
        # Si falló, no bloquear la campaña para siempre.
        return True
    if previous.status != "rendered":
        return False
    return _remaining_clips(db, previous) <= NEXT_VIDEO_REMAINING_THRESHOLD


def _next_eligible_video(db: Session) -> Video | None:
    candidates = (
        db.query(Video)
        .join(Campaign, Video.campaign_id == Campaign.id)
        .filter(
            Video.status == "queued",
            Video.flow_run_id.is_(None),
            Campaign.status == "active",
        )
        .order_by(Video.created_at, Video.id)
        .all()
    )
    for video in candidates:
        if _campaign_ready_for_next(db, video):
            return video
    return None


def dispatch_queued_videos(db: Session, force: bool = False) -> Video | None:
    """Lanza como máximo un vídeo si la fase de generación está libre.

    Es el único punto de entrada para arrancar `process-video`. Se llama tras
    crear/añadir vídeos, al terminar un render, al subir/rechazar el penúltimo
    clip y desde el bucle periódico de `control`.
    """
    global _dispatch_retry_after
    if not force and time.monotonic() < _dispatch_retry_after:
        return None
    if not _dispatch_lock.acquire(blocking=False):
        return None
    try:
        if _generation_busy(db):
            return None
        video = _next_eligible_video(db)
        if video is None:
            return None
        logger.info(
            "Lanzando vídeo %s de la campaña %s (generación secuencial)",
            video.id,
            video.campaign.name,
        )
        launched = launch_video(db, video.campaign, video)
        db.commit()
        if launched.flow_run_id:
            _dispatch_retry_after = 0.0
        else:
            _dispatch_retry_after = time.monotonic() + DISPATCH_ERROR_BACKOFF_SECONDS
        return launched
    finally:
        _dispatch_lock.release()


def queued_videos(db: Session) -> list[Video]:
    """Vídeos en cola de campañas activas, en orden de llegada."""
    return (
        db.query(Video)
        .join(Campaign, Video.campaign_id == Campaign.id)
        .filter(
            Video.status == "queued",
            Campaign.status == "active",
        )
        .order_by(Video.created_at, Video.id)
        .all()
    )


def generation_busy(db: Session) -> bool:
    return _generation_busy(db)


def process_queue(db: Session, video_id: str | None = None) -> Video:
    """Lanza un vídeo en cola a mano, sin esperar al dispatcher automático.

    Sin `video_id` toma el primero de la cola; con él permite elegir uno concreto.
    Se salta las reglas de orden de la campaña, pero nunca el límite global de
    una generación simultánea.
    """
    global _dispatch_retry_after
    if not _dispatch_lock.acquire(timeout=5):
        raise ValueError("el dispatcher está ocupado; reintenta en unos segundos")
    try:
        if _generation_busy(db):
            raise ValueError(
                "ya hay un vídeo generándose; espera a que termine para procesar la cola"
            )
        if video_id:
            video = db.get(Video, video_id)
            if video is None:
                raise ValueError("vídeo no encontrado")
            if video.status != "queued" or video.flow_run_id:
                raise ValueError("el vídeo ya no está esperando en la cola")
            if video.campaign.status != "active":
                raise ValueError("la campaña está pausada")
        else:
            waiting = [item for item in queued_videos(db) if not item.flow_run_id]
            video = waiting[0] if waiting else None
            if video is None:
                raise ValueError("no hay vídeos en cola")

        logger.info(
            "Procesando a mano el vídeo %s de la campaña %s",
            video.id,
            video.campaign.name,
        )
        launched = launch_video(db, video.campaign, video)
        db.commit()
        if launched.flow_run_id:
            _dispatch_retry_after = 0.0
        else:
            _dispatch_retry_after = time.monotonic() + DISPATCH_ERROR_BACKOFF_SECONDS
        return launched
    finally:
        _dispatch_lock.release()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _scheduled_times(db: Session) -> list[datetime]:
    rows = (
        db.query(Clip.scheduled_at)
        .filter(
            Clip.scheduled_at.isnot(None),
            Clip.status.in_(("scheduled", "uploading", "uploaded")),
        )
        .all()
    )
    return [_as_utc(row[0]) for row in rows if row[0] is not None]


def _format_when(clip: Clip, rules: dict) -> str:
    if not clip.scheduled_at:
        return "—"
    value = _as_utc(clip.scheduled_at)
    tz = ZoneInfo(str(rules.get("timezone") or "Europe/Madrid"))
    return value.astimezone(tz).strftime("%d/%m/%Y %H:%M")


def _sync_telegram(clip: Clip) -> None:
    """Mantiene el pie del vídeo de Telegram alineado con la web."""
    if not clip.telegram_message_id:
        return
    try:
        message_id = int(clip.telegram_message_id)
    except (TypeError, ValueError):
        return

    rules = parse_rules(clip.video.campaign)
    if clip.status == "scheduled":
        if clip.scheduled_at and _as_utc(clip.scheduled_at) <= datetime.now(
            timezone.utc
        ) + timedelta(minutes=2):
            label = "🚀 Subiendo a TikTok ahora…"
        else:
            label = f"✅ Programado para {_format_when(clip, rules)}"
    elif clip.status == "uploading":
        label = "⏳ Subiendo a TikTok…"
    elif clip.status == "rejected":
        label = "❌ Rechazado"
    elif clip.status == "uploaded":
        label = "✅ Subido a la bandeja de TikTok"
    elif clip.status == "blocked":
        label = "⏸️ Aplazado por el límite de TikTok"
    elif clip.status == "upload_failed":
        label = "⚠️ Falló la subida"
    elif clip.status == "rendered":
        label = "↩️ Devuelto a revisión"
    else:
        label = clip.status

    text = f"{clip.sign or 'Clip'}\n\n{label}"
    if clip.caption and clip.caption != clip.sign:
        text += f"\n\n🏷️ {clip.caption}"
    update_clip_message(message_id, text)


def _source_key_for_clip(path: str | None) -> str | None:
    """`<source_key>` de `/data/videos/clips/<source_key>/<clip>.mp4`."""
    if not path:
        return None
    parent = os.path.dirname(os.path.realpath(path))
    if os.path.dirname(parent) != CLIPS_DIR:
        return None
    return os.path.basename(parent)


def _delete_clip_file(clip: Clip) -> str | None:
    """Borra el mp4 del clip y devuelve la clave del vídeo fuente.

    Solo toca ficheros dentro de `/data/videos`; si el borrado falla se conserva
    la ruta en la base de datos para poder reintentarlo más adelante.
    """
    if not clip.path:
        return None
    source_key = _source_key_for_clip(clip.path)
    path = os.path.realpath(clip.path)
    if not path.startswith(VIDEO_DIR + os.sep):
        logger.warning("No se borra %s: está fuera de %s", path, VIDEO_DIR)
        return None
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.warning("No se pudo borrar el clip %s: %s", path, exc)
        return None

    clip.path = None
    try:
        os.rmdir(os.path.dirname(path))
    except OSError:
        # Quedan otros clips en la misma carpeta.
        pass
    return source_key


def _source_key_for_source(path: str | None) -> str | None:
    """`<source_key>` de `/data/videos/<source_key>.mp4`."""
    if not path:
        return None
    resolved = os.path.realpath(path)
    if os.path.dirname(resolved) != VIDEO_DIR:
        return None
    return os.path.splitext(os.path.basename(resolved))[0]


def _cleanup_source(video: Video, source_key: str | None) -> None:
    """Borra el vídeo original y su transcripción cuando ya no hace falta.

    Solo se hace cuando el flow ha terminado de renderizar (`rendered`/`failed`)
    y todos los clips tienen decisión (aprobados o rechazados). Así no se borra
    el fuente mientras quedan clips por renderizar; da igual que la subida de un
    clip aprobado siga pendiente: su mp4 ya está renderizado.
    """
    if not source_key:
        return
    if video.status not in ("rendered", "failed"):
        return
    clips = list(video.clips)
    if not clips:
        return
    if any(clip.status not in SOURCE_DONE_CLIP_STATUSES for clip in clips):
        return

    for path in glob.glob(os.path.join(VIDEO_DIR, f"{source_key}.*")):
        if os.path.isfile(path) and os.path.realpath(path).startswith(
            VIDEO_DIR + os.sep
        ):
            try:
                os.remove(path)
                logger.info("Borrado vídeo fuente %s", path)
            except OSError as exc:
                logger.warning("No se pudo borrar %s: %s", path, exc)

    for suffix in (".json", ".cuts.json"):
        transcript = os.path.join(TRANSCRIPTS_DIR, f"{source_key}{suffix}")
        try:
            os.remove(transcript)
            logger.info("Borrada transcripción %s", transcript)
        except FileNotFoundError:
            pass
        except OSError as exc:
            logger.warning("No se pudo borrar %s: %s", transcript, exc)

    try:
        os.rmdir(os.path.join(CLIPS_DIR, source_key))
    except OSError:
        pass


def cleanup_terminal_clips(db: Session) -> None:
    """Red de seguridad al arrancar: limpia ficheros de clips ya cerrados."""
    clips = (
        db.query(Clip)
        .filter(
            Clip.status.in_(TERMINAL_CLIP_STATUSES),
            Clip.path.isnot(None),
        )
        .all()
    )
    pending: list[tuple[str, str]] = []
    for clip in clips:
        source_key = _delete_clip_file(clip)
        if source_key:
            pending.append((clip.video_id, source_key))
    if clips:
        db.commit()
    for video_id, source_key in pending:
        video = db.get(Video, video_id)
        if video is not None:
            _cleanup_source(video, source_key)

    # También puede que el vídeo ya esté cerrado y solo falte el fuente porque
    # sus clips se decidieron antes de terminar el render.
    for video in db.query(Video).filter(Video.status.in_(("rendered", "failed"))).all():
        source_key = next(
            (
                _source_key_for_clip(clip.path)
                for clip in video.clips
                if clip.path
            ),
            None,
        )
        if source_key:
            _cleanup_source(video, source_key)


def schedule_clip(
    db: Session, clip: Clip, when: datetime, via: str
) -> str:
    campaign = clip.video.campaign
    rules = parse_rules(campaign)
    when_utc = _as_utc(when)
    if clip.status == "uploaded":
        raise ValueError("el clip ya se subió")
    if not clip.path:
        raise ValueError("el clip no tiene fichero para subir")
    if not os.path.isfile(clip.path):
        raise ValueError("el fichero del clip ya no existe en el almacenamiento")
    source_key = _source_key_for_clip(clip.path)
    if clip.upload_flow_run_id:
        cancel_flow_run(clip.upload_flow_run_id)

    run = create_flow_run(
        "upload-scheduled/upload-scheduled",
        {
            "clip_id": clip.id,
            "clip_path": clip.path,
            "caption": clip.caption or "",
            "mode": rules.get("mode") or "inbox",
        },
        scheduled_time=when_utc.isoformat(),
    )
    clip.status = "scheduled"
    clip.scheduled_at = when_utc
    clip.upload_flow_run_id = run.get("id")
    clip.decided_via = via
    clip.decided_at = utcnow()
    clip.error = None
    clip.uploaded_at = None
    db.commit()
    _cleanup_source(clip.video, source_key)
    return clip.id


def upload_now(db: Session, clip: Clip, via: str) -> Clip:
    """Sube el clip en cuanto haya worker, sin esperar hueco en la agenda.

    A diferencia de `approve_clip`, no pasa por `next_slot`: se salta la ventana,
    el intervalo y el orden de la cola. El límite de borradores de TikTok lo
    sigue aplicando el uploader, que puede dejar el clip `blocked`.
    """
    if clip.status == "uploaded":
        raise ValueError("el clip ya se subió")
    if clip.status == "uploading":
        raise ValueError("el clip se está subiendo")
    if clip.status == "render_failed" or not clip.path:
        raise ValueError("el clip no tiene fichero para subir")
    if not os.path.isfile(clip.path):
        raise ValueError("el fichero del clip ya no existe en el almacenamiento")

    if clip.upload_flow_run_id:
        cancel_flow_run(clip.upload_flow_run_id)

    campaign = clip.video.campaign
    rules = parse_rules(campaign)
    now = datetime.now(timezone.utc)
    source_key = _source_key_for_clip(clip.path)
    previous = (
        clip.status,
        clip.scheduled_at,
        clip.upload_flow_run_id,
        clip.decided_via,
        clip.decided_at,
        clip.error,
        clip.uploaded_at,
    )

    # Se marca como `scheduled` y se confirma ANTES de crear el flow run: si el
    # worker lo arranca al instante, `upload-scheduled` ya verá el estado bueno.
    clip.status = "scheduled"
    clip.scheduled_at = now
    clip.upload_flow_run_id = None
    clip.decided_via = via
    clip.decided_at = utcnow()
    clip.error = None
    clip.uploaded_at = None
    db.commit()

    try:
        # Sin `scheduled_time`, Prefect crea el run en PENDING y el worker lo
        # toma de inmediato.
        run = create_flow_run(
            "upload-scheduled/upload-scheduled",
            {
                "clip_id": clip.id,
                "clip_path": clip.path,
                "caption": clip.caption or "",
                "mode": rules.get("mode") or "inbox",
            },
        )
    except Exception as exc:
        # Dejar el clip como estaba para no bloquear la agenda si Prefect falla.
        (
            clip.status,
            clip.scheduled_at,
            clip.upload_flow_run_id,
            clip.decided_via,
            clip.decided_at,
            clip.error,
            clip.uploaded_at,
        ) = previous
        clip.error = f"No se pudo subir ahora: {exc}"[:4000]
        db.commit()
        raise

    clip.upload_flow_run_id = run.get("id")
    db.commit()
    db.refresh(clip)
    if clip.status == "scheduled":
        _sync_telegram(clip)
        _cleanup_source(clip.video, source_key)
    return clip


def approve_clip(db: Session, clip: Clip, via: str) -> Clip:
    if clip.status == "uploaded":
        raise ValueError("el clip ya se subió")
    if clip.status == "scheduled" and clip.scheduled_at:
        return clip
    if clip.status == "render_failed":
        raise ValueError("el render de este clip falló; reintenta el vídeo")
    campaign = clip.video.campaign
    rules = parse_rules(campaign)
    when = next_slot(rules, _scheduled_times(db))
    try:
        schedule_clip(db, clip, when, via)
    except Exception as exc:
        clip.error = f"No se pudo programar: {exc}"
        db.commit()
        raise
    _sync_telegram(clip)
    return clip


def reject_clip(db: Session, clip: Clip, via: str) -> Clip:
    if clip.status == "uploaded":
        raise ValueError("el clip ya se subió; no se puede rechazar")
    if clip.status == "uploading":
        raise ValueError("el clip se está subiendo; espera a que termine")
    if clip.upload_flow_run_id:
        cancel_flow_run(clip.upload_flow_run_id)
    clip.status = "rejected"
    clip.scheduled_at = None
    clip.upload_flow_run_id = None
    clip.decided_via = via
    clip.decided_at = utcnow()
    clip.error = None
    source_key = _delete_clip_file(clip)
    db.commit()
    _cleanup_source(clip.video, source_key)
    _sync_telegram(clip)
    dispatch_queued_videos(db)
    return clip


def reschedule_clip(db: Session, clip: Clip, when: datetime, via: str) -> Clip:
    if clip.status == "uploaded":
        raise ValueError("el clip ya se subió")
    when_utc = _as_utc(when)
    if when_utc <= datetime.now(timezone.utc) + timedelta(minutes=1):
        raise ValueError("la nueva hora debe ser al menos un minuto en el futuro")
    schedule_clip(db, clip, when_utc, via)
    _sync_telegram(clip)
    return clip


def restore_clip(db: Session, clip: Clip) -> Clip:
    if clip.status == "uploaded":
        raise ValueError("el clip ya se subió")
    if clip.status != "render_failed" and not clip.path:
        raise ValueError("el fichero del clip se eliminó del almacenamiento")
    if clip.upload_flow_run_id:
        cancel_flow_run(clip.upload_flow_run_id)
    clip.status = "rendered"
    clip.scheduled_at = None
    clip.upload_flow_run_id = None
    clip.decided_via = None
    clip.decided_at = None
    clip.uploaded_at = None
    clip.error = None
    db.commit()
    _sync_telegram(clip)
    return clip


def report_video_status(
    db: Session,
    video: Video,
    status: str,
    title: str | None = None,
    flow_run_id: str | None = None,
    error: str | None = None,
) -> Video:
    video.status = status
    if title:
        video.title = title[:300]
    if flow_run_id:
        video.flow_run_id = flow_run_id
    if error:
        video.error = error[:4000]
    elif status != "failed":
        video.error = None
    db.commit()
    if status in ("rendered", "failed"):
        dispatch_queued_videos(db)
    return video


def report_clips(
    db: Session,
    video: Video,
    clips: list[dict],
    failed: list[dict],
    complete: bool = True,
    source_path: str | None = None,
) -> list[Clip]:
    """Guarda clips conforme se renderizan y manda cada uno a Telegram.

    `complete=False` se usa en los avisos incrementales: el vídeo sigue en
    `rendering` y no se lanza el siguiente de la cola. El último aviso cierra el
    vídeo y permite limpiar el fuente cuando todos los clips ya tienen decisión.
    """
    created: list[Clip] = []
    to_notify: list[Clip] = []

    for item in clips:
        path = item.get("path")
        if not path:
            continue
        clip = (
            db.query(Clip)
            .filter(Clip.video_id == video.id, Clip.path == path)
            .first()
        )
        if clip is None:
            clip = Clip(
                id=new_id(),
                video_id=video.id,
                path=path,
                start=float(item.get("start") or 0),
                end=float(item.get("end") or 0),
                duration=float(item.get("duration") or 0),
                sign=item.get("sign"),
                # El worker manda ya el título final (sign + menciones y hashtags).
                # `Video.caption` es histórico y no participa en el título.
                caption=(item.get("caption") or item.get("sign") or "").strip(),
                status="rendered",
            )
            db.add(clip)
            created.append(clip)
        if not clip.telegram_message_id:
            to_notify.append(clip)

    for item in failed:
        start = float(item.get("start") or 0)
        end = float(item.get("end") or 0)
        sign = item.get("sign")
        existing = (
            db.query(Clip.id)
            .filter(
                Clip.video_id == video.id,
                Clip.status == "render_failed",
                Clip.start == start,
                Clip.end == end,
                Clip.sign == sign,
            )
            .first()
        )
        if existing is not None:
            continue
        clip = Clip(
            id=new_id(),
            video_id=video.id,
            path=None,
            start=start,
            end=end,
            duration=float(item.get("duration") or 0),
            sign=sign,
            caption=(item.get("caption") or item.get("sign") or ""),
            status="render_failed",
            error=(item.get("error") or "fallo de render")[:4000],
        )
        db.add(clip)
        created.append(clip)

    db.flush()

    if complete:
        successful = (
            db.query(Clip)
            .filter(Clip.video_id == video.id, Clip.status != "render_failed")
            .count()
        )
        video.status = "rendered" if successful else "failed"
        video.error = None if successful else "No se generó ningún clip"

    db.commit()
    db.refresh(video)

    campaign = video.campaign
    rules = parse_rules(campaign)
    notify_telegram = bool(rules.get("notify_telegram", True))
    if notify_telegram:
        # En el cierre se reintentan los clips cuyo mensaje falló antes.
        if complete:
            to_notify.extend(
                db.query(Clip)
                .filter(
                    Clip.video_id == video.id,
                    Clip.path.isnot(None),
                    Clip.telegram_message_id.is_(None),
                )
                .all()
            )
        seen: set[str] = set()
        for clip in to_notify:
            if clip.id in seen or not clip.path:
                continue
            seen.add(clip.id)
            result = send_clip(campaign.name, video.title, clip_to_dict(clip))
            message_id = (result or {}).get("message_id")
            if message_id:
                clip.telegram_message_id = str(message_id)
        if seen:
            db.commit()

    if complete:
        source_key = _source_key_for_source(source_path)
        if not source_key:
            source_key = next(
                (
                    _source_key_for_clip(clip.path)
                    for clip in video.clips
                    if clip.path
                ),
                None,
            )
        _cleanup_source(video, source_key)
        dispatch_queued_videos(db)
    return created


def upload_status(
    db: Session, clip: Clip, status: str, detail: str | None = None
) -> Clip:
    clip.status = status
    if status == "uploaded":
        clip.uploaded_at = utcnow()
        clip.error = None
    elif status in ("blocked", "upload_failed"):
        clip.error = (detail or status)[:4000]
    db.commit()

    source_key = None
    if status == "uploaded":
        had_path = bool(clip.path)
        source_key = _delete_clip_file(clip)
        if had_path and not clip.path:
            db.commit()
        if source_key:
            _cleanup_source(clip.video, source_key)
    _sync_telegram(clip)

    label = clip.sign or os.path.basename(clip.path or "") or "clip"
    campaign = clip.video.campaign
    title_line = (
        f"\n🏷️ {clip.caption}"
        if clip.caption and clip.caption != clip.sign
        else ""
    )
    if status == "uploaded":
        notify(
            f"✅ Clip subido a la bandeja de TikTok: {label}\n"
            f"Campaña: {campaign.name}. Ábrelo en la app para publicarlo."
            f"{title_line}"
        )
    if status in ("uploaded", "upload_failed"):
        dispatch_queued_videos(db)
    return clip
