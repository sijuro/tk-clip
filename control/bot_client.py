"""Notificaciones al bot de Telegram.

El bot es transporte: aquí se le envían los clips y los textos. La decisión
(aprobar/rechazar) vuelve por los endpoints internos de control.
"""

from __future__ import annotations

import logging
import os

import httpx

logger = logging.getLogger("control.bot")
BOT_URL = os.getenv("BOT_URL", "http://bot:8004").rstrip("/")
INTERNAL_TOKEN = os.getenv("CONTROL_TOKEN", "change-me")
TIMEOUT = float(os.getenv("BOT_TIMEOUT", "600"))


def _headers() -> dict[str, str]:
    return {"X-Internal-Token": INTERNAL_TOKEN}


def send_clip(campaign_name: str, video_title: str, clip: dict) -> dict | None:
    """Manda un único clip recién renderizado, con sus botones de decisión."""
    if not clip.get("path"):
        return None
    payload = {
        "campaign_name": campaign_name,
        "video_title": video_title,
        "clip": {
            "clip_id": clip["id"],
            "path": clip["path"],
            "caption": clip.get("caption") or clip.get("sign") or "",
        },
    }
    try:
        response = httpx.post(
            f"{BOT_URL}/telegram/send-clip",
            json=payload,
            headers=_headers(),
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        return response.json()
    except Exception:  # noqa: BLE001 - Telegram nunca bloquea el render
        logger.exception("No se pudo enviar el clip %s a Telegram", clip.get("id"))
        return None


def send_clips(campaign_name: str, video_title: str, clips: list[dict]) -> dict | None:
    """Manda cada clip con sus botones de aprobar/rechazar."""
    if not clips:
        return None
    payload = {
        "campaign_name": campaign_name,
        "video_title": video_title,
        "clips": [
            {
                "clip_id": clip["id"],
                "path": clip.get("path"),
                "caption": clip.get("caption") or clip.get("sign") or "",
            }
            for clip in clips
            if clip.get("path")
        ],
    }
    if not payload["clips"]:
        return None
    try:
        response = httpx.post(
            f"{BOT_URL}/telegram/send-clips",
            json=payload,
            headers=_headers(),
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        return response.json()
    except Exception:  # noqa: BLE001 - Telegram nunca bloquea el pipeline
        logger.exception("No se pudieron enviar los clips a Telegram")
        return None


def notify(text: str) -> None:
    try:
        response = httpx.post(
            f"{BOT_URL}/telegram/notify",
            json={"text": text},
            headers=_headers(),
            timeout=30,
        )
        response.raise_for_status()
    except Exception:  # noqa: BLE001
        logger.warning("No se pudo enviar la notificación a Telegram: %s", text[:120])


def update_clip_message(message_id: int, text: str) -> None:
    """Edita el pie del vídeo cuando la decisión se toma desde la web."""
    try:
        response = httpx.post(
            f"{BOT_URL}/telegram/update-clip",
            json={"message_id": message_id, "text": text[:1024]},
            headers=_headers(),
            timeout=30,
        )
        response.raise_for_status()
    except Exception:  # noqa: BLE001
        logger.warning("No se pudo actualizar el mensaje %s de Telegram", message_id)
