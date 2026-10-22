"""Clientes HTTP finos hacia los servicios de cómputo.

Cada función lanza una excepción si el servicio responde >= 400, de modo que
Prefect pueda reintentar según la política de cada task.
"""

import httpx

from flows import settings
from flows.models import (
    DownloadedVideo,
    PlannedCuts,
    PublishResult,
    RenderedClip,
    Transcription,
)


class ServiceError(RuntimeError):
    """Error devuelto por un servicio de cómputo (>= 400)."""


def _post(base_url: str, path: str, payload: dict, timeout: float) -> dict:
    with httpx.Client(timeout=timeout) as client:
        response = client.post(f"{base_url}{path}", json=payload)
    if response.status_code >= 400:
        raise ServiceError(f"POST {path} -> HTTP {response.status_code}: {response.text[:1000]}")
    return response.json()


def download(
    url: str,
    clip_min_seconds: float | None = None,
    clip_max_seconds: float | None = None,
) -> dict:
    payload: dict = {"url": url}
    if clip_min_seconds is not None:
        payload["clip_min_seconds"] = clip_min_seconds
    if clip_max_seconds is not None:
        payload["clip_max_seconds"] = clip_max_seconds
    data = _post(settings.DOWNLOADER_URL, "/download", payload, settings.DOWNLOAD_TIMEOUT)
    return DownloadedVideo.model_validate(data).model_dump()


def transcribe(path: str, language: str | None = None) -> dict:
    payload: dict = {"path": path}
    if language:
        payload["language"] = language
    data = _post(settings.TRANSCRIBER_URL, "/transcribe", payload, settings.TRANSCRIBE_TIMEOUT)
    return Transcription.model_validate(data).model_dump()


def plan_cuts(
    path: str,
    clip_min_seconds: float,
    clip_max_seconds: float,
    clips_per_minute: float | None = None,
    extra_rules: str | None = None,
) -> dict:
    payload: dict = {
        "path": path,
        "clip_min_seconds": clip_min_seconds,
        "clip_max_seconds": clip_max_seconds,
    }
    if clips_per_minute is not None:
        payload["clips_per_minute"] = clips_per_minute
    if extra_rules:
        payload["extra_rules"] = extra_rules
    data = _post(
        settings.TRANSCRIBER_URL,
        "/plan-cuts",
        payload,
        settings.PLAN_TIMEOUT,
    )
    return PlannedCuts.model_validate(data).model_dump()


def make_clip(input_path: str, start: float, end: float, sign: str | None = None) -> dict:
    payload = {"input_path": input_path, "start": start, "end": end}
    if sign:
        payload["sign"] = sign
    data = _post(settings.EDITOR_URL, "/make-clip", payload, settings.RENDER_TIMEOUT)
    return RenderedClip.model_validate(data).model_dump()


def upload(clip_path: str, caption: str = "", mode: str | None = None) -> dict:
    # `caption` es el nombre histórico; `title` deja explícito que es el título
    # de TikTok. Se envían ambos para no romper versiones antiguas del uploader.
    payload: dict = {"clip_path": clip_path, "caption": caption, "title": caption}
    if mode:
        payload["mode"] = mode
    data = _post(settings.UPLOADER_URL, "/upload", payload, settings.PUBLISH_TIMEOUT)
    return PublishResult.model_validate(data).model_dump()


def notify_render(
    clips: list[dict],
    source: str | None = None,
    caption: str = "",
) -> dict:
    """Envía la tanda renderizada al bot de Telegram (modo legacy sin campaña)."""
    payload: dict = {"clips": clips}
    if source:
        payload["source"] = source
    if caption:
        payload["caption"] = caption
    return _post(settings.BOT_URL, "/render-complete", payload, settings.NOTIFY_TIMEOUT)


# --- Control: fuente de verdad de campañas, vídeos y clips ---
def _control_headers() -> dict[str, str]:
    return {"X-Internal-Token": settings.CONTROL_TOKEN}


def _post_control(path: str, payload: dict, timeout: float | None = None) -> dict:
    with httpx.Client(timeout=timeout or settings.CONTROL_TIMEOUT) as client:
        response = client.post(
            f"{settings.CONTROL_URL}{path}",
            json=payload,
            headers=_control_headers(),
        )
    if response.status_code >= 400:
        raise ServiceError(
            f"POST control {path} -> HTTP {response.status_code}: {response.text[:1000]}"
        )
    return response.json()


def _get_control(path: str, timeout: float | None = None) -> dict:
    with httpx.Client(timeout=timeout or settings.CONTROL_TIMEOUT) as client:
        response = client.get(
            f"{settings.CONTROL_URL}{path}", headers=_control_headers()
        )
    if response.status_code >= 400:
        raise ServiceError(
            f"GET control {path} -> HTTP {response.status_code}: {response.text[:1000]}"
        )
    return response.json()


def report_video_status(video_id: str, status: str, **fields) -> dict:
    payload = {"status": status, **{key: value for key, value in fields.items() if value is not None}}
    return _post_control(f"/internal/videos/{video_id}/status", payload)


def report_clips(
    video_id: str,
    clips: list[dict],
    failed: list[dict],
    complete: bool = True,
    source_path: str | None = None,
) -> dict:
    payload: dict = {"clips": clips, "failed": failed, "complete": complete}
    if source_path:
        payload["source_path"] = source_path
    return _post_control(
        f"/internal/videos/{video_id}/clips",
        payload,
        timeout=settings.CONTROL_TIMEOUT,
    )


def get_control_clip(clip_id: str) -> dict:
    return _get_control(f"/internal/clips/{clip_id}")


def report_upload_status(clip_id: str, status: str, detail: str | None = None) -> dict:
    payload: dict = {"status": status}
    if detail:
        payload["detail"] = detail
    return _post_control(f"/internal/clips/{clip_id}/upload-status", payload)


def get_clip(batch_id: str, clip_index: int) -> dict:
    """Lee el estado actual de un clip desde el bot."""
    with httpx.Client(timeout=settings.NOTIFY_TIMEOUT) as client:
        response = client.get(f"{settings.BOT_URL}/batches/{batch_id}")
    if response.status_code >= 400:
        raise ServiceError(
            f"GET /batches/{batch_id} -> HTTP {response.status_code}: {response.text[:500]}"
        )
    batch = response.json()
    clips = batch.get("clips") or []
    if not 0 <= clip_index < len(clips):
        raise ServiceError(f"El clip {clip_index} no existe en la tanda {batch_id}.")
    return clips[clip_index]


def notify_upload_complete(
    batch_id: str,
    clip_index: int,
    status: str,
    detail: str | None = None,
) -> dict:
    """Avisa al bot de que un clip programado ya se ha procesado."""
    payload: dict = {"batch_id": batch_id, "clip_index": clip_index, "status": status}
    if detail:
        payload["detail"] = detail
    return _post(settings.BOT_URL, "/upload-complete", payload, settings.NOTIFY_TIMEOUT)
