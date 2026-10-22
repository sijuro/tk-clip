"""Estado persistente del worker: publicaciones, pendientes y renders fallidos.

Es un único JSON con escritura atómica (`os.replace`) y un `flock` de fichero,
porque el work pool `process` ejecuta cada flow run en un proceso distinto y
varios flows pueden coincidir en el tiempo.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

LEDGER_PATH = Path(os.getenv("LEDGER_PATH", "/app/state/ledger.json"))
# Ventana en la que TikTok cuenta los borradores pendientes.
INBOX_WINDOW_SECONDS = float(os.getenv("INBOX_WINDOW_SECONDS", str(24 * 3600)))


@contextmanager
def _locked():
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock_path = LEDGER_PATH.with_suffix(".lock")
    with open(lock_path, "w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _empty() -> dict:
    return {"publishes": [], "pending": [], "failed_renders": []}


def _load() -> dict:
    if not LEDGER_PATH.is_file():
        return _empty()
    try:
        data = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty()
    for key, default in _empty().items():
        data.setdefault(key, default)
    return data


def _save(data: dict) -> None:
    tmp = LEDGER_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, LEDGER_PATH)


# --- Publicaciones ---
def record_publish(clip_path: str, mode: str, publish_id: str | None = None,
                   status: str | None = None) -> None:
    with _locked():
        data = _load()
        data["publishes"].append(
            {
                "clip_path": clip_path,
                "mode": mode,
                "publish_id": publish_id,
                "status": status,
                "at": time.time(),
            }
        )
        _save(data)


def inbox_drafts_last_24h(now: float | None = None) -> int:
    """Nº de clips enviados a la bandeja en la ventana (aproximación propia).

    TikTok no expone cuántos borradores siguen pendientes, así que se cuenta lo
    que nosotros hemos enviado: es conservador (puede bloquear de más si el
    usuario ya los publicó, pero nunca se pasa del límite).
    """
    now = time.time() if now is None else now
    with _locked():
        data = _load()
    return sum(
        1
        for item in data["publishes"]
        if item.get("mode") == "inbox" and now - float(item.get("at", 0)) < INBOX_WINDOW_SECONDS
    )


# --- Publicaciones pendientes (ventana de TikTok llena) ---
def add_pending(
    clip_path: str,
    caption: str = "",
    mode: str | None = None,
    clip_id: str | None = None,
) -> None:
    with _locked():
        data = _load()
        if not any(item.get("clip_path") == clip_path for item in data["pending"]):
            data["pending"].append(
                {
                    "clip_path": clip_path,
                    "caption": caption,
                    "mode": mode,
                    "clip_id": clip_id,
                    "at": time.time(),
                }
            )
        _save(data)


def list_pending() -> list[dict]:
    with _locked():
        return list(_load()["pending"])


def remove_pending(clip_path: str) -> None:
    with _locked():
        data = _load()
        data["pending"] = [item for item in data["pending"] if item.get("clip_path") != clip_path]
        _save(data)


# --- Renders fallidos (reconciliación) ---
def _render_key(source: str, start: float, end: float) -> str:
    return f"{source}|{start}|{end}"


def add_failed_render(source: str, start: float, end: float, sign: str | None = None,
                      error: str = "") -> None:
    with _locked():
        data = _load()
        key = _render_key(source, start, end)
        data["failed_renders"] = [
            item for item in data["failed_renders"] if item.get("key") != key
        ]
        data["failed_renders"].append(
            {
                "key": key,
                "source": source,
                "start": start,
                "end": end,
                "sign": sign,
                "error": error,
                "at": time.time(),
            }
        )
        _save(data)


def list_failed_renders() -> list[dict]:
    with _locked():
        return list(_load()["failed_renders"])


def remove_failed_render(source: str, start: float, end: float) -> None:
    with _locked():
        data = _load()
        key = _render_key(source, start, end)
        data["failed_renders"] = [
            item for item in data["failed_renders"] if item.get("key") != key
        ]
        _save(data)
