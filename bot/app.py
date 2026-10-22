"""Bot de Telegram de tk-clip.

- Paso 1: `/health` + bot escuchando (`/start`, `/id`).
- Paso 2: envío de vídeos locales por Telegram.
- Paso 3: el worker manda la tanda renderizada a `POST /render-complete`.
- Paso 4: **aprobación clip por clip**: cada vídeo lleva sus botones
  `Aprobar` / `Rechazar` y su propio estado persistente. La tanda es solo un
  contenedor; su estado se agrega a partir de los clips.

El bot corre su propio event loop en un hilo aparte; los endpoints HTTP (que
corren en el loop de uvicorn) le encargan los envíos con
`asyncio.run_coroutine_threadsafe`.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, time as dt_time, timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

import store

logger = logging.getLogger("bot")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    logger.propagate = False

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
STATE_PATH = os.getenv("BOT_STATE_PATH", "/app/state/approvals.json")
VIDEO_DIR = "/data/videos"
# Marcador para verificar qué código está cargado (ver /health).
CODE_VERSION = "e2e-2"
APPROVAL_MODE = "per_clip_queue"
TZ = ZoneInfo(os.getenv("TZ", "Europe/Madrid"))
# Separación entre subidas consecutivas de la cola.
UPLOAD_INTERVAL_HOURS = float(os.getenv("UPLOAD_INTERVAL_HOURS", "8"))
PREFECT_API_URL = os.getenv("PREFECT_API_URL", "http://prefect-server:4200/api").rstrip("/")
CONTROL_URL = os.getenv("CONTROL_URL", "http://control:8005").rstrip("/")
CONTROL_TOKEN = os.getenv("CONTROL_TOKEN", "change-me")

# Estados de la conversación /nuevo.
ASK_URL, ASK_DURATION, ASK_CAPTION, CONFIRM = range(4)
# Límite de la Bot API: un bot no puede enviar vídeos de más de 50 MB.
MAX_TELEGRAM_VIDEO = 50 * 1024 * 1024

# Referencias al bot y a su loop, para encargarle envíos desde los endpoints.
_bot_loop: asyncio.AbstractEventLoop | None = None
_ptb_app: Application | None = None
_bot_status: dict = {"running": False, "error": None, "username": None}
# True cuando el usuario ha pulsado "Otra hora" y esperamos que escriba.
_awaiting_time = False


# --- Helpers ---
def _chat_id() -> int | str:
    if not CHAT_ID:
        raise RuntimeError("TELEGRAM_CHAT_ID no configurado.")
    return int(CHAT_ID) if CHAT_ID.lstrip("-").isdigit() else CHAT_ID


def safe_video_path(path: str) -> str:
    """Resuelve y valida que el fichero esté dentro de /data/videos."""
    resolved = os.path.realpath(path)
    if not resolved.startswith(os.path.realpath(VIDEO_DIR) + os.sep):
        raise HTTPException(status_code=400, detail="path fuera de /data/videos.")
    if not os.path.isfile(resolved):
        raise HTTPException(status_code=404, detail="El vídeo no existe.")
    return resolved


def _run_on_bot_loop(coro, timeout: float):
    if _bot_loop is None or _ptb_app is None or not _bot_status.get("running"):
        raise RuntimeError("El bot todavía no está listo; reintenta en unos segundos.")
    future = asyncio.run_coroutine_threadsafe(coro, _bot_loop)
    return future.result(timeout=timeout)


def _batch_fingerprint(paths: list[str]) -> str:
    """Id estable de la tanda: reintentar el aviso no duplica el envío."""
    joined = "\n".join(sorted(paths))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def _clip_caption(index: int, total: int, clip: "ClipInfo") -> str:
    bits = [f"Clip {index}/{total}"]
    if clip.duration:
        bits.append(f"{clip.duration:.1f}s")
    if clip.sign:
        bits.append(clip.sign.strip())
    return " · ".join(bits)[:1024]


def _clip_keyboard(batch_id: str, clip_index: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "✅ Aprobar", callback_data=f"approve:{batch_id}:{clip_index}"
                ),
                InlineKeyboardButton(
                    "❌ Rechazar", callback_data=f"reject:{batch_id}:{clip_index}"
                ),
            ]
        ]
    )


def _now() -> datetime:
    return datetime.now(TZ)


def _fmt(when: datetime) -> str:
    return when.astimezone(TZ).strftime("%d/%m/%Y %H:%M")


def _combine(day, hour: int, minute: int) -> datetime:
    try:
        return datetime.combine(day, dt_time(hour, minute), tzinfo=TZ)
    except ValueError as exc:
        raise ValueError(f"hora inválida: {exc}") from exc


def _time_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Ahora", callback_data="when:now"),
                InlineKeyboardButton("En 1 hora", callback_data="when:1h"),
            ],
            [
                InlineKeyboardButton("Mañana 09:00", callback_data="when:tomorrow9"),
                InlineKeyboardButton("Otra hora", callback_data="when:custom"),
            ],
        ]
    )


def _resolve_preset(choice: str) -> datetime:
    now = _now()
    if choice == "now":
        return now + timedelta(minutes=1)
    if choice == "1h":
        return now + timedelta(hours=1)
    if choice == "tomorrow9":
        return _combine(now.date() + timedelta(days=1), 9, 0)
    raise ValueError(f"opción de hora desconocida: {choice}")


def parse_when(text: str) -> datetime:
    """Acepta HH:MM, 'mañana HH:MM', DD/MM HH:MM o ISO 8601."""
    raw = (text or "").strip()
    lower = raw.lower()
    now = _now()

    try:
        parsed = datetime.fromisoformat(raw)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=TZ)
    except ValueError:
        pass

    match = re.fullmatch(r"(?:mañana|manana)\s+(\d{1,2}):(\d{2})", lower)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        return _combine(now.date() + timedelta(days=1), hour, minute)

    match = re.fullmatch(r"(\d{1,2}):(\d{2})", lower)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        target = _combine(now.date(), hour, minute)
        return target if target > now else _combine(now.date() + timedelta(days=1), hour, minute)

    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})", lower)
    if match:
        day, month, hour, minute = map(int, match.groups())
        year = now.year
        target = _combine(datetime(year, month, day).date(), hour, minute)
        if target <= now:
            target = _combine(datetime(year + 1, month, day).date(), hour, minute)
        return target

    raise ValueError("usa HH:MM, 'mañana HH:MM', DD/MM HH:MM o ISO 8601")


async def _create_flow_run(
    deployment_name: str,
    parameters: dict,
    scheduled_time: str | None = None,
) -> dict:
    """Crea un flow run en Prefect (opcionalmente en estado SCHEDULED)."""
    async with httpx.AsyncClient(timeout=20) as client:
        dep = await client.get(f"{PREFECT_API_URL}/deployments/name/{deployment_name}")
        dep.raise_for_status()
        deployment = dep.json()
        merged = {**(deployment.get("parameters") or {}), **parameters}
        payload: dict = {"parameters": merged}
        if scheduled_time:
            payload["state"] = {
                "type": "SCHEDULED",
                "name": "Scheduled",
                "state_details": {"scheduled_time": scheduled_time},
            }
        run = await client.post(
            f"{PREFECT_API_URL}/deployments/{deployment['id']}/create_flow_run",
            json=payload,
        )
        run.raise_for_status()
        return run.json()


async def _launch_process_video(params: dict) -> dict:
    return await _create_flow_run("process-video/process-video", params)


async def _cancel_flow_run(flow_run_id: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                f"{PREFECT_API_URL}/flow_runs/{flow_run_id}/set_state",
                json={"state": {"type": "CANCELLED", "name": "Cancelled"}},
            )
            response.raise_for_status()
    except Exception:  # noqa: BLE001 - no bloquear el rechazo
        logger.exception("No se pudo cancelar el flow run %s", flow_run_id)


async def _schedule_one(
    batch_id: str,
    clip_index: int,
    clip_path: str,
    caption: str,
    when: datetime,
) -> str | None:
    """Crea el run programado de un clip; devuelve la hora o None si falla."""
    try:
        run = await _create_flow_run(
            "upload-scheduled/upload-scheduled",
            {
                "batch_id": batch_id,
                "clip_index": clip_index,
                "clip_path": clip_path,
                "caption": caption or "",
                "mode": "inbox",
            },
            scheduled_time=when.isoformat(),
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("No se pudo programar %s/%s", batch_id, clip_index)
        store.update_clip(batch_id, clip_index, status="approved", schedule_error=str(exc))
        return None
    store.update_clip(
        batch_id,
        clip_index,
        status="scheduled",
        scheduled_time=when.isoformat(),
        flow_run_id=run.get("id"),
        schedule_error=None,
    )
    return when.isoformat()


async def _schedule_pending(start: datetime) -> tuple[list[dict], list[dict]]:
    """Programa los clips aprobados pendientes, separados por el intervalo."""
    pending = store.approved_clips()
    scheduled: list[dict] = []
    failed: list[dict] = []
    for offset, clip in enumerate(pending):
        when = start + timedelta(hours=UPLOAD_INTERVAL_HOURS * offset)
        when_iso = await _schedule_one(
            clip["batch_id"],
            clip["clip_index"],
            clip["path"],
            clip.get("upload_caption") or "",
            when,
        )
        if when_iso:
            scheduled.append({**clip, "scheduled_time": when_iso})
        else:
            failed.append(clip)
    return scheduled, failed


def _schedule_summary(scheduled: list[dict]) -> str:
    if not scheduled:
        return "No había clips aprobados pendientes de hora."
    lines = [f"🗓️ {len(scheduled)} clip(s) en cola:"]
    for clip in scheduled:
        label = clip.get("sign") or os.path.basename(clip.get("path", "")) or "clip"
        lines.append(f"• {label} → {_fmt(datetime.fromisoformat(clip['scheduled_time']))}")
    return "\n".join(lines)


# --- Integración con control (web + bot) ---
def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _control_clip_keyboard(clip_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Aprobar", callback_data=f"capprove:{clip_id}"),
                InlineKeyboardButton("❌ Rechazar", callback_data=f"creject:{clip_id}"),
            ]
        ]
    )


async def _control_decision(clip_id: str, action: str) -> dict:
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            f"{CONTROL_URL}/internal/clips/{clip_id}/decision",
            json={"action": action, "via": "telegram"},
            headers={"X-Internal-Token": CONTROL_TOKEN},
        )
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail") or response.text
        except Exception:  # noqa: BLE001
            detail = response.text
        raise RuntimeError(str(detail))
    return response.json()


def _decision_label(result: dict) -> str:
    clip = result.get("clip") or {}
    status = clip.get("status")
    if status == "scheduled":
        scheduled = clip.get("scheduled_at")
        if scheduled:
            return f"✅ Aprobado · programado para {_fmt(_parse_iso(scheduled))}"
        return "✅ Aprobado"
    if status == "rejected":
        return "❌ Rechazado"
    if status == "uploaded":
        return "✅ Ya estaba subido a TikTok"
    if status == "blocked":
        return "⏸️ Aplazado por el límite de TikTok"
    if status == "upload_failed":
        return "⚠️ Falló la subida"
    return f"Estado: {status or 'desconocido'}"


async def _edit_message_async(message_id: int, text: str) -> None:
    try:
        await _ptb_app.bot.edit_message_caption(
            chat_id=_chat_id(), message_id=message_id, caption=text[:1024]
        )
    except Exception:  # noqa: BLE001 - puede ser un mensaje de texto
        await _ptb_app.bot.edit_message_text(
            chat_id=_chat_id(), message_id=message_id, text=text[:4096]
        )


async def _send_control_clips_async(req: "SendClipsRequest") -> dict:
    header = (
        f"🎬 {req.campaign_name}\n{req.video_title}\n\n"
        f"{len(req.clips)} clip(s) listos. Aprueba o rechaza cada uno; "
        "también puedes hacerlo en la web."
    )
    await _send_text_async(header[:4096])
    messages: list[dict] = []
    for index, clip in enumerate(req.clips, start=1):
        try:
            path = safe_video_path(clip.path)
            size = os.path.getsize(path)
            if size > MAX_TELEGRAM_VIDEO:
                await _send_text_async(
                    f"⚠️ Clip {index} demasiado grande para Telegram "
                    f"({size / 1024 / 1024:.1f} MB). Revísalo en la web."
                )
                continue
            caption = (clip.caption or f"Clip {index}")[:1024]
            message_id = await _send_video_async(
                path,
                caption,
                reply_markup=_control_clip_keyboard(clip.clip_id),
            )
            messages.append(
                {"clip_id": clip.clip_id, "message_id": message_id, "index": index}
            )
        except HTTPException as exc:
            await _send_text_async(
                f"⚠️ No pude enviar el clip {index}: {exc.detail}"
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Fallo enviando clip %s a Telegram", clip.clip_id)
            await _send_text_async(f"⚠️ No pude enviar el clip {index}: {exc}")

    if messages:
        await _send_text_async(
            "Puedes cambiar la decisión volviendo a pulsar. "
            "La hora se asigna según las reglas de la campaña."
        )
    return {"status": "ok", "messages": messages}


async def _send_control_clip_async(req: "SendClipRequest") -> dict:
    """Manda un único clip, nada más terminar su render."""
    path = safe_video_path(req.clip.path)
    size = os.path.getsize(path)
    if size > MAX_TELEGRAM_VIDEO:
        raise HTTPException(
            status_code=413,
            detail=(
                f"el clip pesa {size / 1024 / 1024:.1f} MB; "
                "Telegram admite 50 MB"
            ),
        )
    caption = (req.clip.caption or "Clip")[:1024]
    message_id = await _send_video_async(
        path,
        caption,
        reply_markup=_control_clip_keyboard(req.clip.clip_id),
    )
    return {"status": "ok", "message_id": message_id}


async def _on_control_decision(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Botones de los clips enviados por control (web/Prefect)."""
    query = update.callback_query
    if query is None:
        return
    parts = (query.data or "").split(":", 1)
    if len(parts) != 2:
        await query.answer("Acción inválida.", show_alert=True)
        return
    raw_action, clip_id = parts
    if raw_action not in ("capprove", "creject"):
        await query.answer("Acción desconocida.", show_alert=True)
        return

    await query.answer("Procesando…")
    action = "approve" if raw_action == "capprove" else "reject"
    try:
        result = await _control_decision(clip_id, action)
    except Exception as exc:  # noqa: BLE001
        logger.exception("No se pudo decidir el clip %s", clip_id)
        if query.message:
            try:
                await query.edit_message_text(
                    f"No pude actualizar el clip en control:\n{exc}"
                )
            except Exception:  # noqa: BLE001
                pass
        return

    label = _decision_label(result)
    clip = result.get("clip") or {}
    base = (clip.get("sign") or "").strip()
    if not base and query.message:
        base = (query.message.caption or "Clip").strip()
    text = f"{base or 'Clip'}\n\n{label}"
    if query.message:
        try:
            await query.edit_message_caption(
                caption=text[:1024],
                reply_markup=query.message.reply_markup,
            )
        except Exception:  # noqa: BLE001
            try:
                await query.edit_message_text(text=text[:4096])
            except Exception:  # noqa: BLE001
                pass


async def _ask_time() -> None:
    await _ptb_app.bot.send_message(
        chat_id=_chat_id(),
        text="La cola de subidas está vacía.\n¿A qué hora subo el primer clip aprobado?",
        reply_markup=_time_keyboard(),
    )


def _new_job_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🆕 Generar otro", callback_data="new:start")]]
    )


def _confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🚀 Lanzar", callback_data="new:launch"),
                InlineKeyboardButton("❌ Cancelar", callback_data="new:cancel"),
            ]
        ]
    )


async def _send_new_job_prompt() -> None:
    await _ptb_app.bot.send_message(
        chat_id=_chat_id(),
        text="🚨 La cola de subidas está vacía. ¿Generamos otro vídeo?",
        reply_markup=_new_job_keyboard(),
    )


def _parse_duration(raw: str) -> tuple[float, float]:
    match = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*-\s*(\d+(?:[.,]\d+)?)", raw.strip())
    if match:
        low = float(match.group(1).replace(",", "."))
        high = float(match.group(2).replace(",", "."))
    else:
        match = re.fullmatch(r"(\d+(?:[.,]\d+)?)", raw.strip())
        if not match:
            raise ValueError("usa min-max, p. ej. 30-60")
        low = high = float(match.group(1).replace(",", "."))
    if low <= 0 or high <= 0:
        raise ValueError("las duraciones deben ser positivas")
    if low > high:
        low, high = high, low
    return low, high


# --- Envíos (se ejecutan en el loop del bot) ---
async def _send_video_async(
    path: str,
    caption: str | None,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> int:
    with open(path, "rb") as handle:
        message = await _ptb_app.bot.send_video(
            chat_id=_chat_id(),
            video=InputFile(handle, filename=os.path.basename(path)),
            caption=(caption or "")[:1024] or None,
            supports_streaming=True,
            reply_markup=reply_markup,
        )
    return message.message_id


async def _send_text_async(text: str) -> int:
    message = await _ptb_app.bot.send_message(chat_id=_chat_id(), text=text)
    return message.message_id


async def _send_batch_async(items: list[dict], header: str, batch_id: str) -> list[int]:
    """Cabecera + un vídeo por clip, cada uno con sus propios botones."""
    await _ptb_app.bot.send_message(chat_id=_chat_id(), text=header[:4096])
    message_ids: list[int] = []
    for index, item in enumerate(items):
        message_ids.append(
            await _send_video_async(
                item["path"],
                item.get("caption"),
                reply_markup=_clip_keyboard(batch_id, index),
            )
        )
    await _ptb_app.bot.send_message(
        chat_id=_chat_id(),
        text=(
            f"Aprueba o rechaza cada clip ({len(items)}). "
            "Los aprobados se programarán para subir a TikTok. "
            "Puedes cambiar una decisión volviendo a pulsar."
        ),
    )
    return message_ids


# --- Comandos y callbacks de Telegram ---
async def _start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat is None or update.message is None:
        return
    await update.message.reply_text(
        "Bot de tk-clip activo.\n"
        f"chat_id: {chat.id}\n\n"
        "Crea las campañas y revisa el estado en la web. Aquí recibirás los clips "
        "para aprobarlos o rechazarlos y un aviso cuando se suban a TikTok."
    )


async def _id_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat is None or update.message is None:
        return
    await update.message.reply_text(str(update.effective_chat.id))


async def _programar_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    pending = store.approved_clips()
    if not pending:
        await update.message.reply_text("No hay clips aprobados pendientes de hora.")
        return
    await update.message.reply_text(
        f"Hay {len(pending)} clip(s) aprobados sin hora. ¿Cuándo los subo?",
        reply_markup=_time_keyboard(),
    )


# --- Conversación /nuevo: lanzar el pipeline desde Telegram ---
async def _new_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    global _awaiting_time
    _awaiting_time = False
    context.user_data["job"] = {}
    text = "Pásame la URL del vídeo (YouTube, TikTok...).\n/cancelar para salir."
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text)
    else:
        await update.message.reply_text(text)
    return ASK_URL


async def _new_url(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    url = (update.message.text or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        await update.message.reply_text(
            "Eso no parece una URL válida. Debe empezar por http:// o https://."
        )
        return ASK_URL
    context.user_data.setdefault("job", {})["url"] = url
    await update.message.reply_text(
        "¿Duración de cada clip? Escribe min-max en segundos, p. ej. 30-60."
    )
    return ASK_DURATION


async def _new_duration(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        low, high = _parse_duration(update.message.text or "")
    except ValueError as exc:
        await update.message.reply_text(f"No entiendo la duración: {exc}.")
        return ASK_DURATION
    job = context.user_data.setdefault("job", {})
    job["clip_min_seconds"] = low
    job["clip_max_seconds"] = high
    await update.message.reply_text(
        "¿Título/descripción para TikTok? Envía /saltar si no quieres."
    )
    return ASK_CAPTION


async def _new_caption(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = (update.message.text or "").strip()
    if text.startswith("/saltar"):
        text = ""
    job = context.user_data.setdefault("job", {})
    job["caption"] = text
    summary = (
        "Voy a lanzar el pipeline con:\n"
        f"• URL: {job.get('url')}\n"
        f"• Duración: {job.get('clip_min_seconds'):g}-{job.get('clip_max_seconds'):g} s\n"
        f"• Título: {job.get('caption') or '(vacío)'}"
    )
    await update.message.reply_text(summary, reply_markup=_confirm_keyboard())
    return CONFIRM


async def _new_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    if query is None:
        return ConversationHandler.END
    await query.answer()
    if query.data == "new:cancel":
        context.user_data.pop("job", None)
        await query.edit_message_text("Cancelado.")
        return ConversationHandler.END

    job = context.user_data.pop("job", None) or {}
    params = {
        "url": job.get("url"),
        "clip_min_seconds": job.get("clip_min_seconds"),
        "clip_max_seconds": job.get("clip_max_seconds"),
        "caption": job.get("caption") or "",
        "send_to_telegram": True,
        "publish": False,
    }
    try:
        run = await _launch_process_video(params)
    except Exception as exc:  # noqa: BLE001
        logger.exception("No se pudo lanzar process-video")
        await query.edit_message_text(f"No pude lanzar el proceso:\n{exc}")
        return ConversationHandler.END
    await query.edit_message_text(
        f"🚀 Proceso lanzado (flow run {run.get('id')}).\n"
        "Te mandaré los clips cuando terminen de renderizarse."
    )
    return ConversationHandler.END


async def _new_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("job", None)
    if update.message:
        await update.message.reply_text("Cancelado.")
    return ConversationHandler.END


async def _cancelar_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Cancelación global (también resetea la espera de hora)."""
    global _awaiting_time
    _awaiting_time = False
    context.user_data.pop("job", None)
    if update.message:
        await update.message.reply_text("Cancelado.")


async def _on_approval(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Callback de los botones de un clip concreto."""
    query = update.callback_query
    if query is None:
        return

    parts = (query.data or "").split(":")
    if len(parts) != 3:
        await query.answer("Acción inválida.", show_alert=True)
        return
    action, batch_id, index_raw = parts
    if action not in ("approve", "reject"):
        await query.answer("Acción desconocida.", show_alert=True)
        return
    try:
        clip_index = int(index_raw)
    except ValueError:
        await query.answer("Clip inválido.", show_alert=True)
        return

    batch = store.get_batch(batch_id)
    clips = (batch or {}).get("clips") or []
    if batch is None or not 0 <= clip_index < len(clips):
        await query.answer("Clip no encontrado.", show_alert=True)
        return

    current = clips[clip_index].get("status")

    # Responder al callback cuanto antes (Telegram corta a los 3 s).
    if action == "approve":
        if current in ("approved", "scheduled", "uploaded"):
            await query.answer("Ya estaba aprobado.")
            return
        await query.answer("Aprobado")
    else:
        if current == "rejected":
            await query.answer("Ya estaba rechazado.")
            return
        if current == "uploaded":
            await query.answer("Ya se subió; no se puede rechazar.")
            return
        await query.answer("Rechazado")

    clip = clips[clip_index]
    clip_path = clip.get("path") or ""
    clip_caption = clip.get("upload_caption") or ""

    if action == "approve":
        store.update_clip(
            batch_id,
            clip_index,
            status="approved",
            approved_at=time.time(),
            decided_at=time.time(),
        )
        queue = store.scheduled_clips()
        if queue:
            # Ya hay cola: este clip va 8 h después del último programado.
            last = datetime.fromisoformat(queue[-1]["scheduled_time"])
            when = last + timedelta(hours=UPLOAD_INTERVAL_HOURS)
            when_iso = await _schedule_one(
                batch_id, clip_index, clip_path, clip_caption, when
            )
            if when_iso:
                label = f"✅ Aprobado · en cola para {_fmt(when)}"
                await _send_text_async(
                    f"🗓️ Clip programado para {_fmt(when)} "
                    f"({UPLOAD_INTERVAL_HOURS:g} h después del anterior)."
                )
            else:
                label = "✅ Aprobado · error al programar"
                await _send_text_async(
                    "⚠️ No pude programar la subida. El clip queda aprobado; "
                    "revisa los logs y usa /programar."
                )
        else:
            # Cola vacía: pedimos la hora del primer clip aprobado.
            pending = store.approved_clips()
            if len(pending) == 1:
                label = "✅ Aprobado · elige la hora de subida"
                await _ask_time()
            else:
                label = "✅ Aprobado · esperando la hora del primer clip"
    else:
        if current == "scheduled" and clip.get("flow_run_id"):
            await _cancel_flow_run(clip["flow_run_id"])
        store.update_clip(batch_id, clip_index, status="rejected", decided_at=time.time())
        label = "❌ Rechazado"

    base = clip.get("caption") or f"Clip {clip_index + 1}/{len(clips)}"
    suffix = f"\n\n{label}"
    try:
        await query.edit_message_caption(
            caption=base[: 1024 - len(suffix)] + suffix,
            reply_markup=_clip_keyboard(batch_id, clip_index),
        )
    except Exception:  # noqa: BLE001 - el vídeo puede ser demasiado antiguo para editar
        logger.warning("No se pudo editar el pie de %s/%d", batch_id, clip_index)


async def _on_when(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Botones del selector de hora (cuando la cola está vacía)."""
    global _awaiting_time
    query = update.callback_query
    if query is None:
        return
    choice = (query.data or "").split(":", 1)[-1]
    if choice == "custom":
        _awaiting_time = True
        await query.answer()
        await query.edit_message_text(
            "Escribe la hora: 'HH:MM', 'mañana HH:MM', 'DD/MM HH:MM' "
            "o '2026-10-21T09:00'."
        )
        return
    try:
        start = _resolve_preset(choice)
    except ValueError:
        await query.answer("Opción inválida.", show_alert=True)
        return
    await query.answer()
    _awaiting_time = False
    scheduled, failed = await _schedule_pending(start)
    text = _schedule_summary(scheduled)
    if failed:
        text += f"\n\n⚠️ No se pudieron programar {len(failed)} clip(s). Revisa los logs."
    await query.edit_message_text(text)


async def _on_time_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Texto libre cuando el usuario pulsó 'Otra hora'."""
    global _awaiting_time
    if not _awaiting_time or update.message is None:
        return
    try:
        start = parse_when(update.message.text or "")
    except ValueError as exc:
        await update.message.reply_text(f"No entiendo la hora: {exc}")
        return
    _awaiting_time = False
    scheduled, failed = await _schedule_pending(start)
    text = _schedule_summary(scheduled)
    if failed:
        text += f"\n\n⚠️ No se pudieron programar {len(failed)} clip(s). Revisa los logs."
    await update.message.reply_text(text)


def _run_bot() -> None:
    """Arranca el polling de Telegram en su propio event loop.

    No usamos `run_polling()` porque instala manejadores de señales y solo se
    puede llamar desde el hilo principal; aquí uvicorn ocupa ese hilo.
    """
    global _bot_loop, _ptb_app

    if not BOT_TOKEN:
        _bot_status["error"] = "TELEGRAM_BOT_TOKEN vacío"
        logger.warning("Sin TELEGRAM_BOT_TOKEN: el bot no arranca (pero /health responde).")
        return

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    _bot_loop = loop

    ptb_app = Application.builder().token(BOT_TOKEN).build()
    conversation = ConversationHandler(
        entry_points=[
            CommandHandler("nuevo", _new_start),
            CallbackQueryHandler(_new_start, pattern=r"^new:start$"),
        ],
        states={
            ASK_URL: [MessageHandler(filters.TEXT & ~filters.COMMAND, _new_url)],
            ASK_DURATION: [MessageHandler(filters.TEXT & ~filters.COMMAND, _new_duration)],
            ASK_CAPTION: [
                CommandHandler("saltar", _new_caption),
                MessageHandler(filters.TEXT & ~filters.COMMAND, _new_caption),
            ],
            CONFIRM: [CallbackQueryHandler(_new_confirm, pattern=r"^new:(launch|cancel)$")],
        },
        fallbacks=[CommandHandler("cancelar", _new_cancel)],
        name="new-job",
        persistent=False,
    )
    # Las campañas se lanzan solo desde la web. El bot queda para avisos y
    # aprobación de clips.
    ptb_app.add_handler(CommandHandler("cancelar", _cancelar_cmd))
    ptb_app.add_handler(CommandHandler("start", _start_cmd))
    ptb_app.add_handler(CommandHandler("id", _id_cmd))
    ptb_app.add_handler(CallbackQueryHandler(_on_when, pattern=r"^when:"))
    ptb_app.add_handler(
        CallbackQueryHandler(_on_control_decision, pattern=r"^c(approve|reject):")
    )
    ptb_app.add_handler(CallbackQueryHandler(_on_approval, pattern=r"^(approve|reject):"))
    ptb_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, _on_time_text))
    _ptb_app = ptb_app

    async def _main() -> None:
        await ptb_app.initialize()
        await ptb_app.start()
        await ptb_app.updater.start_polling()
        me = await ptb_app.bot.get_me()
        _bot_status.update(running=True, error=None, username=me.username)
        logger.info(
            "Bot @%s escuchando (chat configurado: %s)",
            me.username,
            CHAT_ID or "—",
        )
        await asyncio.Event().wait()  # se queda vivo hasta que muera el proceso

    try:
        loop.run_until_complete(_main())
    except Exception as exc:  # noqa: BLE001 - reflejarlo en /health
        _bot_status.update(running=False, error=repr(exc))
        logger.exception("El bot se detuvo")


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info("Arrancando bot de Telegram en segundo plano...")
    threading.Thread(target=_run_bot, name="telegram-bot", daemon=True).start()
    yield


app = FastAPI(title="tk-clip bot", lifespan=lifespan)


# --- Modelos de los endpoints ---
class SendVideoRequest(BaseModel):
    path: str
    caption: str | None = None


class SendTextRequest(BaseModel):
    text: str


class ClipInfo(BaseModel):
    path: str
    start: float | None = None
    end: float | None = None
    duration: float | None = None
    sign: str | None = None


class RenderCompleteRequest(BaseModel):
    clips: list[ClipInfo]
    source: str | None = None
    caption: str | None = None
    batch_id: str | None = None


class UploadCompleteRequest(BaseModel):
    batch_id: str
    clip_index: int
    status: str
    detail: str | None = None


class TelegramClip(BaseModel):
    clip_id: str
    path: str
    caption: str | None = None


class SendClipsRequest(BaseModel):
    campaign_name: str
    video_title: str
    clips: list[TelegramClip]


class SendClipRequest(BaseModel):
    campaign_name: str
    video_title: str
    clip: TelegramClip


class NotifyRequest(BaseModel):
    text: str


class UpdateClipMessageRequest(BaseModel):
    message_id: int
    text: str


# --- Endpoints ---
@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "code_version": CODE_VERSION,
        "approval_mode": APPROVAL_MODE,
        "configured": bool(BOT_TOKEN),
        "chat_id": CHAT_ID or None,
        "state_path": STATE_PATH,
        "video_dir": VIDEO_DIR,
        "control_url": CONTROL_URL,
        "upload_interval_hours": UPLOAD_INTERVAL_HOURS,
        "bot": dict(_bot_status),
    }


@app.post("/debug/send-video")
def debug_send_video(req: SendVideoRequest) -> dict:
    """Envía un mp4 local a TELEGRAM_CHAT_ID. Solo para pruebas."""
    path = safe_video_path(req.path)
    size = os.path.getsize(path)
    if size > MAX_TELEGRAM_VIDEO:
        raise HTTPException(
            status_code=413,
            detail=f"El vídeo pesa {size / 1024 / 1024:.1f} MB; Telegram admite 50 MB.",
        )
    try:
        message_id = _run_on_bot_loop(_send_video_async(path, req.caption), timeout=180)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("Fallo enviando %s", path)
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}") from exc
    return {"status": "ok", "path": path, "size": size, "message_id": message_id}


@app.post("/debug/send-text")
def debug_send_text(req: SendTextRequest) -> dict:
    """Envía un mensaje de texto a TELEGRAM_CHAT_ID. Solo para pruebas."""
    try:
        message_id = _run_on_bot_loop(_send_text_async(req.text), timeout=60)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("Fallo enviando texto")
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}") from exc
    return {"status": "ok", "message_id": message_id}


def _check_internal(token: str | None) -> None:
    if not CONTROL_TOKEN or token != CONTROL_TOKEN:
        raise HTTPException(status_code=401, detail="token interno inválido")


@app.post("/telegram/send-clips")
def telegram_send_clips(
    req: SendClipsRequest,
    x_internal_token: str | None = Header(default=None),
) -> dict:
    """Control manda los clips renderizados con sus botones de decisión."""
    _check_internal(x_internal_token)
    try:
        return _run_on_bot_loop(_send_control_clips_async(req), timeout=900)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("Fallo enviando clips de control a Telegram")
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}") from exc


@app.post("/telegram/send-clip")
def telegram_send_clip(
    req: SendClipRequest,
    x_internal_token: str | None = Header(default=None),
) -> dict:
    """Control manda un clip en cuanto termina de renderizarse."""
    _check_internal(x_internal_token)
    try:
        return _run_on_bot_loop(_send_control_clip_async(req), timeout=300)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Fallo enviando clip de control a Telegram")
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}") from exc


@app.post("/telegram/notify")
def telegram_notify(
    req: NotifyRequest,
    x_internal_token: str | None = Header(default=None),
) -> dict:
    """Aviso de texto de control (subida, bloqueo, fallo...)."""
    _check_internal(x_internal_token)
    try:
        message_id = _run_on_bot_loop(_send_text_async(req.text), timeout=60)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}") from exc
    return {"status": "ok", "message_id": message_id}


@app.post("/telegram/update-clip")
def telegram_update_clip(
    req: UpdateClipMessageRequest,
    x_internal_token: str | None = Header(default=None),
) -> dict:
    """Edita el pie de un clip cuando la decisión se toma desde la web."""
    _check_internal(x_internal_token)
    try:
        _run_on_bot_loop(_edit_message_async(req.message_id, req.text), timeout=60)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}") from exc
    return {"status": "ok"}


@app.get("/batches")
def list_batches(status: str | None = None) -> dict:
    """Lista las tandas (filtrable por estado). Útil para verificar."""
    return {"batches": store.list_batches(status)}


@app.get("/batches/{batch_id}")
def get_batch(batch_id: str) -> dict:
    batch = store.get_batch(batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Tanda no encontrada.")
    return batch


@app.get("/queue")
def get_queue() -> dict:
    """Cola de subidas: clips `scheduled` ordenados, y aprobados sin hora."""
    return {
        "queue": store.scheduled_clips(),
        "pending_time": store.approved_clips(),
        "interval_hours": UPLOAD_INTERVAL_HOURS,
    }


@app.post("/render-complete")
def render_complete(req: RenderCompleteRequest) -> dict:
    """Recibe la tanda renderizada, la guarda y manda cada clip por separado."""
    items: list[dict] = []
    clip_records: list[dict] = []
    for index, clip in enumerate(req.clips, start=1):
        path = safe_video_path(clip.path)
        size = os.path.getsize(path)
        if size > MAX_TELEGRAM_VIDEO:
            raise HTTPException(
                status_code=413,
                detail=f"{clip.path} pesa {size / 1024 / 1024:.1f} MB; Telegram admite 50 MB.",
            )
        caption = _clip_caption(index, len(req.clips), clip)
        items.append({"path": path, "caption": caption})
        clip_records.append(
            {
                "path": path,
                "start": clip.start,
                "end": clip.end,
                "duration": clip.duration,
                "sign": clip.sign,
                "caption": caption,
                "upload_caption": req.caption or "",
                "status": "awaiting_approval",
                "message_id": None,
                "decided_at": None,
            }
        )

    batch_id = req.batch_id or _batch_fingerprint([c["path"] for c in clip_records])
    existing = store.get_batch(batch_id)
    if existing and existing.get("status") not in ("sending", "send_failed"):
        return {
            "status": "ok",
            "batch_id": batch_id,
            "sent": 0,
            "deduplicated": True,
            "batch_status": existing.get("status"),
        }

    batch = {
        "id": batch_id,
        "source": req.source,
        "caption": req.caption,
        "clips": clip_records,
        "status": "sending",
        "created_at": (existing or {}).get("created_at", time.time()),
        "updated_at": time.time(),
        "scheduled_time": (existing or {}).get("scheduled_time"),
    }
    store.save_batch(batch)

    if not items:
        store.update_batch(batch_id, status="awaiting_approval")
        return {"status": "ok", "batch_id": batch_id, "sent": 0, "batch_status": "awaiting_approval"}

    header = f"🎬 {len(items)} clip(s) renderizado(s)"
    if req.source:
        header += f" de {os.path.basename(req.source)}"
    header += "."
    if req.caption:
        header += f"\n\n{req.caption}"
    header += "\n\nCada clip trae sus propios botones: apruébalo o recházalo por separado."

    try:
        message_ids = _run_on_bot_loop(_send_batch_async(items, header, batch_id), timeout=300)
    except RuntimeError as exc:
        store.update_batch(batch_id, status="send_failed", error=str(exc))
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        store.update_batch(batch_id, status="send_failed", error=str(exc))
        logger.exception("Fallo enviando la tanda a Telegram")
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}") from exc

    store.set_clip_messages(batch_id, message_ids)
    store.update_batch(batch_id, status="awaiting_approval")
    logger.info(
        "Tanda %s enviada a Telegram (%d clips), pendiente de aprobación clip a clip",
        batch_id,
        len(message_ids),
    )
    return {
        "status": "ok",
        "batch_id": batch_id,
        "sent": len(message_ids),
        "batch_status": "awaiting_approval",
    }


@app.post("/upload-complete")
def upload_complete(req: UploadCompleteRequest) -> dict:
    """El flow de subida avisa de que un clip programado ya se procesó."""
    batch = store.get_batch(req.batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Tanda no encontrada.")
    clips = batch.get("clips") or []
    if not 0 <= req.clip_index < len(clips):
        raise HTTPException(status_code=404, detail="Clip no encontrado.")

    status = req.status if req.status in ("uploaded", "blocked", "failed") else "failed"
    current = clips[req.clip_index].get("status")
    if current == status and status in ("uploaded", "blocked", "failed"):
        return {
            "status": "ok",
            "deduplicated": True,
            "queue": len(store.scheduled_clips()),
        }
    store.update_clip(
        req.batch_id,
        req.clip_index,
        status=status,
        uploaded_at=time.time() if status == "uploaded" else None,
        upload_detail=req.detail,
    )
    clip = clips[req.clip_index]
    label = clip.get("sign") or os.path.basename(clip.get("path", "")) or "clip"

    if status == "uploaded":
        text = (
            f"✅ Clip subido a la bandeja de TikTok: {label}.\n"
            "Ábrelo en la app para publicarlo."
        )
    elif status == "blocked":
        text = (
            f"⏸️ Clip aplazado por la ventana de borradores: {label}.\n"
            "Se reintentará con publish-pending."
        )
    else:
        text = f"⚠️ Falló la subida de {label}: {req.detail}"

    try:
        _run_on_bot_loop(_send_text_async(text), timeout=60)
    except Exception:  # noqa: BLE001
        logger.warning("No se pudo avisar de la subida %s/%s", req.batch_id, req.clip_index)

    queue = store.scheduled_clips()
    pending_time = store.approved_clips()
    pending_approval = store.list_batches("awaiting_approval")
    if status == "uploaded" and not queue and not pending_time and not pending_approval:
        try:
            _run_on_bot_loop(_send_new_job_prompt(), timeout=60)
        except Exception:  # noqa: BLE001
            logger.warning("No se pudo enviar el aviso de cola vacía")
    return {"status": "ok", "queue": len(queue)}
