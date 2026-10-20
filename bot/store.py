"""Estado persistente de las tandas renderizadas y la aprobación por clip.

Vive en `BOT_STATE_PATH` (volumen `bot_state`). El bot es un único proceso con
varios hilos (uvicorn + el loop de Telegram), así que basta un `threading.Lock`;
la escritura es atómica con `os.replace` para no dejar el JSON a medias.

Cada clip tiene su propio `status` (`awaiting_approval` / `approved` /
`rejected`). El `status` de la tanda es un agregado que se recalcula solo.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

STATE_PATH = Path(os.getenv("BOT_STATE_PATH", "/app/state/approvals.json"))
_LOCK = threading.Lock()


def _empty() -> dict:
    return {"batches": []}


def _load() -> dict:
    if not STATE_PATH.is_file():
        return _empty()
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty()
    data.setdefault("batches", [])
    # Tolerancia con estados antiguos (sin status por clip).
    for batch in data["batches"]:
        for clip in batch.get("clips", []):
            clip.setdefault("status", "awaiting_approval")
            clip.setdefault("message_id", None)
            clip.setdefault("decided_at", None)
    return data


def _save(data: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def aggregate_status(clips: list[dict]) -> str:
    """Estado de la tanda a partir de los estados de sus clips."""
    statuses = [c.get("status", "awaiting_approval") for c in clips]
    if not statuses:
        return "awaiting_approval"
    if any(status == "awaiting_approval" for status in statuses):
        return "awaiting_approval"
    if any(status == "approved" for status in statuses):
        return "approved"  # aprobado, pendiente de hora (cola vacía)
    if all(status == "uploaded" for status in statuses):
        return "uploaded"
    if all(status == "rejected" for status in statuses):
        return "rejected"
    if any(status == "scheduled" for status in statuses):
        return "scheduled"
    return "partial"


def _iter_clips(data: dict):
    for batch in data.get("batches", []):
        for index, clip in enumerate(batch.get("clips", [])):
            yield batch, index, clip


def _sort_key(clip: dict) -> datetime:
    raw = clip.get("scheduled_time")
    return datetime.fromisoformat(raw) if raw else datetime.max.replace(tzinfo=timezone.utc)


def scheduled_clips() -> list[dict]:
    """Clips en cola (status `scheduled`), ordenados por hora de subida."""
    with _LOCK:
        clips = [
            {**clip, "batch_id": batch["id"], "clip_index": index}
            for batch, index, clip in _iter_clips(_load())
            if clip.get("status") == "scheduled"
        ]
    return sorted(clips, key=_sort_key)


def approved_clips() -> list[dict]:
    """Clips aprobados pendientes de asignarles hora (cola vacía)."""
    with _LOCK:
        clips = [
            {**clip, "batch_id": batch["id"], "clip_index": index}
            for batch, index, clip in _iter_clips(_load())
            if clip.get("status") == "approved"
        ]
    return sorted(clips, key=lambda c: c.get("approved_at") or 0)


def save_batch(batch: dict) -> dict:
    """Inserta o reemplaza una tanda por su `id`."""
    with _LOCK:
        data = _load()
        data["batches"] = [b for b in data["batches"] if b.get("id") != batch["id"]]
        data["batches"].append(batch)
        _save(data)
    return batch


def get_batch(batch_id: str) -> dict | None:
    with _LOCK:
        for batch in _load()["batches"]:
            if batch.get("id") == batch_id:
                return dict(batch)
    return None


def update_batch(batch_id: str, **fields) -> dict | None:
    with _LOCK:
        data = _load()
        for batch in data["batches"]:
            if batch.get("id") == batch_id:
                batch.update(fields)
                batch["updated_at"] = time.time()
                _save(data)
                return dict(batch)
    return None


def update_clip(batch_id: str, clip_index: int, **fields) -> dict | None:
    """Actualiza un clip y recalcula el estado agregado de la tanda."""
    with _LOCK:
        data = _load()
        for batch in data["batches"]:
            if batch.get("id") != batch_id:
                continue
            clips = batch.get("clips") or []
            if not 0 <= clip_index < len(clips):
                return None
            clips[clip_index].update(fields)
            clips[clip_index]["updated_at"] = time.time()
            batch["status"] = aggregate_status(clips)
            batch["updated_at"] = time.time()
            _save(data)
            return dict(batch)
    return None


def set_clip_messages(batch_id: str, message_ids: list[int]) -> None:
    """Guarda el id del mensaje de Telegram de cada clip."""
    with _LOCK:
        data = _load()
        for batch in data["batches"]:
            if batch.get("id") != batch_id:
                continue
            for clip, message_id in zip(batch.get("clips", []), message_ids):
                clip["message_id"] = message_id
            batch["updated_at"] = time.time()
            _save(data)
            return


def list_batches(status: str | None = None) -> list[dict]:
    with _LOCK:
        batches = [dict(b) for b in _load()["batches"]]
    if status:
        batches = [b for b in batches if b.get("status") == status]
    return batches
