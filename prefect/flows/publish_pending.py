"""Reintenta publicar los clips que quedaron pendientes por la ventana de TikTok.

Se programa cada hora: cuando la ventana de 24 h se libera, los clips se suben.
"""

from prefect import flow

from flows import ledger
from flows.tasks import PublishBlocked, publish_clip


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
            print(f"[publish-pending] {clip_path} sigue bloqueado: {exc}")
            break
        except Exception as exc:  # noqa: BLE001
            still += 1
            print(f"[publish-pending] {clip_path} falló: {exc}")
            continue
        ledger.remove_pending(clip_path)
        published.append(clip_path)

    print(f"[publish-pending] publicados={len(published)} pendientes={still}")
    return {"published": published, "still_pending": still}
