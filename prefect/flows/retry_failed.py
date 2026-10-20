"""Reintenta renderizar clips que fallaron en ejecuciones anteriores.

Es un deployment manual (no programado): re-renderizar es caro y conviene
ejecutarlo a conciencia. Con `publish=True` también publica lo recuperado.
"""

from prefect import flow

from flows import ledger
from flows.tasks import PublishBlocked, publish_clip, render_clip


@flow(name="retry-failed", log_prints=True)
def retry_failed(publish: bool = False, caption: str = "") -> dict:
    fallidos = ledger.list_failed_renders()
    if not fallidos:
        print("[retry-failed] No hay renders fallidos.")
        return {"recovered": [], "still_failed": 0}

    recovered: list[str] = []
    still = 0
    for item in fallidos:
        source = item["source"]
        start = item["start"]
        end = item["end"]
        sign = item.get("sign")
        try:
            clip = render_clip(source, start, end, sign)
        except Exception as exc:  # noqa: BLE001
            still += 1
            ledger.add_failed_render(source, start, end, sign, error=str(exc))
            print(f"[retry-failed] {source} {start}-{end} sigue fallando: {exc}")
            continue

        ledger.remove_failed_render(source, start, end)
        recovered.append(clip["path"])
        if publish:
            try:
                publish_clip(clip["path"], caption)
            except PublishBlocked as exc:
                ledger.add_pending(clip["path"], caption)
                print(f"[retry-failed] {clip['path']} pendiente de publicar: {exc}")

    print(f"[retry-failed] recuperados={len(recovered)} siguen_fallando={still}")
    return {"recovered": recovered, "still_failed": still}
