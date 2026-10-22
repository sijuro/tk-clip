"""Reintenta publicar los clips que quedaron pendientes por la ventana de TikTok.

Se puede lanzar a mano o programar cada hora. Si el pendiente tiene `clip_id`,
el resultado se reporta a control para que la web y Telegram queden alineados.
"""

from prefect import flow

from flows import clients, ledger
from flows.tasks import PublishBlocked, publish_clip


def _report(item: dict, status: str, detail: str | None = None) -> None:
    clip_id = item.get("clip_id")
    if not clip_id:
        return
    try:
        clients.report_upload_status(clip_id, status, detail)
    except Exception as exc:  # noqa: BLE001 - no bloquear el resto de la cola
        print(f"[publish-pending] No se pudo reportar {clip_id}: {exc}")


@flow(name="publish-pending", log_prints=True)
def publish_pending() -> dict:
    pendientes = ledger.list_pending()
    if not pendientes:
        print("[publish-pending] Nada pendiente.")
        return {"published": [], "still_pending": 0}

    published: list[str] = []
    still = 0
    for item in pendientes:
        clip_path = item["clip_path"]
        try:
            publish_clip(clip_path, item.get("caption") or "", item.get("mode"))
        except PublishBlocked as exc:
            # La ventana sigue llena: no insistir con el resto en este ciclo.
            still += 1
            _report(item, "blocked", str(exc))
            print(f"[publish-pending] {clip_path} sigue bloqueado: {exc}")
            break
        except Exception as exc:  # noqa: BLE001
            still += 1
            _report(item, "upload_failed", str(exc))
            print(f"[publish-pending] {clip_path} falló: {exc}")
            continue
        ledger.remove_pending(clip_path)
        _report(item, "uploaded")
        published.append(clip_path)

    print(f"[publish-pending] publicados={len(published)} pendientes={still}")
    return {"published": published, "still_pending": still}
