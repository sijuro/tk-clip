"""Sube un clip aprobado a la bandeja de TikTok a la hora programada.

El bot crea este flow run en estado SCHEDULED con los parámetros
`batch_id`, `clip_index`, `clip_path`, `caption` y `mode`.

Antes de subir comprueba que el clip siga programado (por si lo rechazaste
después) y al terminar avisa al bot con `POST /upload-complete`.
"""

from prefect import flow

from flows import clients, ledger
from flows.tasks import PublishBlocked, publish_clip


@flow(name="upload-scheduled", log_prints=True)
def upload_scheduled(
    batch_id: str,
    clip_index: int,
    clip_path: str,
    caption: str = "",
    mode: str = "inbox",
) -> dict:
    clip = clients.get_clip(batch_id, clip_index)
    if clip.get("status") != "scheduled":
        print(
            f"[upload-scheduled] {batch_id}/{clip_index} ya no está programado "
            f"({clip.get('status')}); se omite."
        )
        return {"status": "skipped", "clip_status": clip.get("status")}

    status = "uploaded"
    detail: str | None = None
    try:
        publish_clip(clip_path, caption, mode)
    except PublishBlocked as exc:
        # Ventana de 5 borradores llena: queda en el ledger del worker para
        # que lo recoja `publish-pending`.
        ledger.add_pending(clip_path, caption, mode)
        status = "blocked"
        detail = str(exc)
    except Exception as exc:  # noqa: BLE001 - se avisa al bot y se relanza
        status = "failed"
        detail = str(exc)

    clients.notify_upload_complete(batch_id, clip_index, status, detail)
    if status == "failed":
        raise RuntimeError(detail)
    print(f"[upload-scheduled] {batch_id}/{clip_index}: {status}")
    return {"status": status, "detail": detail}
