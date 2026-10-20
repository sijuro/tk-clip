"""Flow principal: URL de vídeo -> transcripción -> cortes -> clips -> (publicación).

La configuración de cada ejecución (`clip_min`/`clip_max`, `publish`, `caption`,
`mode`...) se puede pasar como parámetros sueltos o en un fichero YAML/JSON vía
`config_path`. Así dos ejecuciones en paralelo pueden usar valores distintos (las
variables de entorno del worker son globales y no lo permiten).

Los clips que fallan al renderizar se registran para reconciliarlos con el
deployment `retry-failed`; los que no se pueden publicar por la ventana de
TikTok se dejan pendientes para `publish-pending`.
"""

from prefect import flow

from flows import config, ledger
from flows.tasks import (
    PublishBlocked,
    download_video,
    notify_render,
    plan_cuts,
    publish_clip,
    render_clip,
    transcribe_video,
)


def _error_text(state) -> str:
    try:
        return str(state.result(raise_on_failure=False))
    except Exception:
        return "fallo desconocido"


@flow(name="process-video", log_prints=True)
def process_video(
    url: str | None = None,
    publish: bool | None = None,
    send_to_telegram: bool | None = None,
    caption: str | None = None,
    language: str | None = None,
    clip_min_seconds: float | None = None,
    clip_max_seconds: float | None = None,
    mode: str | None = None,
    config_path: str | None = None,
) -> dict:
    """Procesa un vídeo de principio a fin.

    Args:
        url: URL del vídeo (YouTube, TikTok, etc.). Obligatoria (aquí o en el fichero).
        publish: si es True, publica cada clip renderizado en TikTok.
        send_to_telegram: si es True, NO publica y manda los clips al bot de
            Telegram para que los apruebes (luego se programará la subida).
            Es incompatible con `publish`.
        caption: título/descripción a usar al publicar.
        language: idioma forzado para Whisper (opcional, autodetectado si es None).
        clip_min_seconds / clip_max_seconds: duración mínima/máxima de cada corte;
            si se omiten, el downloader usa sus valores por defecto.
        mode: `inbox` (borrador) o `direct`, solo al publicar.
        config_path: fichero YAML/JSON con estos mismos ajustes (ruta absoluta o
            relativa a CONFIG_DIR). Los parámetros explícitos tienen prioridad.
    """
    cfg = config.resolve(
        {
            "url": url,
            "publish": publish,
            "send_to_telegram": send_to_telegram,
            "caption": caption,
            "language": language,
            "clip_min_seconds": clip_min_seconds,
            "clip_max_seconds": clip_max_seconds,
            "mode": mode,
        },
        config_path,
    )

    url = cfg.get("url")
    if not url:
        raise ValueError(
            "Falta 'url': pásala con --param url=... o inclúyela en el fichero de config."
        )
    publish = bool(cfg.get("publish", False))
    send_to_telegram = bool(cfg.get("send_to_telegram", False))
    caption = cfg.get("caption") or ""
    language = cfg.get("language")
    clip_min_seconds = cfg.get("clip_min_seconds")
    clip_max_seconds = cfg.get("clip_max_seconds")
    mode = cfg.get("mode")
    if publish and send_to_telegram:
        raise ValueError("'publish' y 'send_to_telegram' no pueden ser True a la vez.")
    print(f"[process-video] configuración efectiva: {cfg}")

    video = download_video(url, clip_min_seconds, clip_max_seconds)
    path = video["path"]

    transcribe_video(path, language)
    planned = plan_cuts(path, video["clip_min_seconds"], video["clip_max_seconds"])
    cuts = planned["cuts"]
    print(f"[process-video] {len(cuts)} corte(s) planificado(s) para {path}")

    if not cuts:
        return {
            "url": url,
            "video": video,
            "cuts": [],
            "clips": [],
            "failed": 0,
            "published": [],
            "deferred": [],
        }

    # `.map` lanza una task por corte. Aunque sean N, el gcl `editor-9x16=1`
    # hace que se rendericen de una en una (1 réplica de editor, sin GPU).
    states = render_clip.map(
        [path] * len(cuts),
        [c["start"] for c in cuts],
        [c["end"] for c in cuts],
        [c.get("sign") for c in cuts],
        return_state=True,
    )

    clips = []
    failed = 0
    for state, cut in zip(states, cuts):
        if state.is_completed():
            clips.append(state.result())
        else:
            failed += 1
            error = _error_text(state)
            ledger.add_failed_render(path, cut["start"], cut["end"], cut.get("sign"), error)
            print(f"[process-video] Clip {cut['start']}-{cut['end']} falló: {error}")

    published = []
    deferred = []
    if send_to_telegram:
        if clips:
            notified = notify_render(clips, source=path, caption=caption)
            print(
                f"[process-video] {len(clips)} clip(s) enviados a Telegram para "
                f"aprobación (batch_id={notified.get('batch_id')})."
            )
        else:
            print("[process-video] Nada que enviar a Telegram: no se renderizó ningún clip.")
    elif publish:
        for clip in clips:
            try:
                published.append(publish_clip(clip["path"], caption, mode))
            except PublishBlocked as exc:
                ledger.add_pending(clip["path"], caption, mode)
                deferred.append(clip["path"])
                print(f"[process-video] {clip['path']} pendiente de publicar: {exc}")

    print(
        f"[process-video] {len(clips)} clip(s) OK, {failed} fallido(s), "
        f"{len(deferred)} pendiente(s) de publicar."
    )
    return {
        "url": url,
        "video": video,
        "cuts": cuts,
        "clips": clips,
        "failed": failed,
        "published": published,
        "deferred": deferred,
    }
