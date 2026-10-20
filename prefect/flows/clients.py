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


def plan_cuts(path: str, clip_min_seconds: float, clip_max_seconds: float) -> dict:
    data = _post(
        settings.TRANSCRIBER_URL,
        "/plan-cuts",
        {
            "path": path,
            "clip_min_seconds": clip_min_seconds,
            "clip_max_seconds": clip_max_seconds,
        },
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
    payload: dict = {"clip_path": clip_path, "caption": caption}
    if mode:
        payload["mode"] = mode
    data = _post(settings.UPLOADER_URL, "/upload", payload, settings.PUBLISH_TIMEOUT)
    return PublishResult.model_validate(data).model_dump()


def notify_render(
    clips: list[dict],
    source: str | None = None,
    caption: str = "",
) -> dict:
    """Envía la tanda renderizada al bot de Telegram para su aprobación."""
    payload: dict = {"clips": clips}
    if source:
        payload["source"] = source
    if caption:
        payload["caption"] = caption
    return _post(settings.BOT_URL, "/render-complete", payload, settings.NOTIFY_TIMEOUT)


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
