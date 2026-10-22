"""Sube un clip aprobado a la bandeja de TikTok a la hora programada.

Dos modos:

- **Nuevo (web/control)**: `clip_id` + `clip_path`. Antes de subir consulta el
  estado en control y, al terminar, reporta el resultado allí. Control actualiza
  la web y manda el aviso a Telegram.
- **Legacy (bot antiguo)**: `batch_id` + `clip_index`. Se mantiene para no
  romper flow runs ya programados con la versión anterior.
"""

from prefect import flow

from flows import clients, ledger
from flows.tasks import PublishBlocked, publish_clip


def _publish(clip_path: str, caption: str, mode: str) -> tuple[str, str | None]:
    try:
        publish_clip(clip_path, caption, mode)
        return "uploaded", None
    except PublishBlocked as exc:
        # Ventana de 5 borradores llena: el llamante lo guarda como pendiente.
        return "blocked", str(exc)
    except Exception as exc:  # noqa: BLE001
        return "upload_failed", str(exc)


@flow(name="upload-scheduled", log_prints=True)
def upload_scheduled(
    clip_id: str | None = None,
    clip_path: str | None = None,
    caption: str = "",
    mode: str = "inbox",
    batch_id: str | None = None,
    clip_index: int | None = None,
) -> dict:
    if clip_id:
        context = clients.get_control_clip(clip_id)
        clip = context.get("clip") or {}
        if clip.get("status") != "scheduled":
            print(
                f"[upload-scheduled] {clip_id} ya no está programado "
                f"({clip.get('status')}); se omite."
            )
            return {"status": "skipped", "clip_status": clip.get("status")}
        clip_path = clip_path or clip.get("path")
        if not clip_path:
            raise RuntimeError("El clip no tiene fichero para subir.")

        clients.report_upload_status(clip_id, "uploading")
        status, detail = _publish(clip_path, caption, mode)
        if status == "blocked":
            ledger.add_pending(clip_path, caption, mode, clip_id=clip_id)
        clients.report_upload_status(clip_id, status, detail)
        if status == "upload_failed":
            raise RuntimeError(detail)
        print(f"[upload-scheduled] {clip_id}: {status}")
        return {"status": status, "detail": detail}

    # --- Compatibilidad con flow runs programados por el bot antiguo ---
    if batch_id is None or clip_index is None:
        raise ValueError("Faltan 'clip_id' o 'batch_id'/'clip_index'.")
    clip = clients.get_clip(batch_id, clip_index)
    if clip.get("status") != "scheduled":
        print(
            f"[upload-scheduled] {batch_id}/{clip_index} ya no está programado "
            f"({clip.get('status')}); se omite."
        )
        return {"status": "skipped", "clip_status": clip.get("status")}
    clip_path = clip_path or clip.get("path")
    if not clip_path:
        raise RuntimeError("El clip no tiene fichero para subir.")

    status, detail = _publish(clip_path, caption, mode)
    if status == "blocked":
        ledger.add_pending(clip_path, caption, mode)
    legacy_status = "failed" if status == "upload_failed" else status
    clients.notify_upload_complete(batch_id, clip_index, legacy_status, detail)
    if status == "upload_failed":
        raise RuntimeError(detail)
    print(f"[upload-scheduled] {batch_id}/{clip_index}: {status}")
    return {"status": status, "detail": detail}
