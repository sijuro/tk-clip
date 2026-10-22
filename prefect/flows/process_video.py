"""Flow principal: URL de vídeo -> transcripción -> cortes -> clips -> (publicación).

La configuración de cada ejecución (`clip_min`/`clip_max`, `minutes_per_cut`,
`extra_rules`, `mentions`, `hashtags`, `publish`, `caption`, `mode`...) se puede
pasar como parámetros sueltos o en un fichero YAML/JSON vía `config_path`. Así dos
ejecuciones en paralelo pueden usar valores distintos (las variables de entorno
del worker son globales y no lo permiten).

Cuando la ejecución viene de la web (`campaign_id` + `video_id`), el flow reporta
cada etapa y los clips a `control`. Si no, mantiene el modo legacy que avisa al
bot de Telegram directamente.

Los clips que fallan al renderizar se registran para reconciliarlos con el
deployment `retry-failed`; los que no se pueden publicar por la ventana de
TikTok se dejan pendientes para `publish-pending`.
"""

from prefect import flow

from flows import clients, config, ledger
from flows.tasks import (
    PublishBlocked,
    download_video,
    notify_render,
    plan_cuts,
    publish_clip,
    render_clip,
    report_render,
    transcribe_video,
)
from flows.titles import title_for_cut


def _report_status(video_id: str | None, status: str, **fields) -> None:
    """Aviso de progreso best-effort: no debe tumbar el render."""
    if not video_id:
        return
    try:
        clients.report_video_status(video_id, status, **fields)
    except Exception as exc:  # noqa: BLE001
        print(f"[process-video] No se pudo reportar '{status}' a control: {exc}")


@flow(name="process-video", log_prints=True)
def process_video(
    url: str | None = None,
    publish: bool | None = None,
    send_to_telegram: bool | None = None,
    caption: str | None = None,
    language: str | None = None,
    clip_min_seconds: float | None = None,
    clip_max_seconds: float | None = None,
    minutes_per_cut: float | None = None,
    clips_per_minute: float | None = None,
    extra_rules: str | None = None,
    mentions: str | None = None,
    hashtags: str | None = None,
    mode: str | None = None,
    config_path: str | None = None,
    campaign_id: str | None = None,
    video_id: str | None = None,
) -> dict:
    """Procesa un vídeo de principio a fin.

    Args:
        url: URL del vídeo (YouTube, TikTok, etc.). Obligatoria (aquí o en el fichero).
        publish: si es True, publica cada clip renderizado en TikTok.
        send_to_telegram: modo legacy; si es True, manda los clips al bot.
        caption: título/descripción a usar al publicar.
        language: idioma forzado para Whisper (opcional, autodetectado si es None).
        clip_min_seconds / clip_max_seconds: duración mínima/máxima de cada corte.
        minutes_per_cut: minutos de vídeo por corte (5 = 1 corte cada 5 min).
        clips_per_minute: equivalente antiguo; solo si no se pasa minutes_per_cut.
        extra_rules: instrucciones adicionales para DeepSeek.
        mentions / hashtags: sufijo del título de TikTok de cada clip.
        mode: `inbox` (borrador) o `direct`, solo al publicar.
        config_path: fichero YAML/JSON con estos mismos ajustes.
        campaign_id / video_id: identificadores de control para reportar estado.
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
            "minutes_per_cut": minutes_per_cut,
            "clips_per_minute": clips_per_minute,
            "extra_rules": extra_rules,
            "mentions": mentions,
            "hashtags": hashtags,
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
    minutes_per_cut = cfg.get("minutes_per_cut")
    if minutes_per_cut is not None:
        try:
            minutes_per_cut = float(minutes_per_cut)
        except (TypeError, ValueError) as exc:
            raise ValueError("'minutes_per_cut' debe ser un número") from exc
        if minutes_per_cut <= 0:
            raise ValueError("'minutes_per_cut' debe ser mayor que cero")
        clips_per_minute = 1.0 / minutes_per_cut
    else:
        # Compatibilidad con ejecuciones antiguas que pasaban clips_per_minute.
        clips_per_minute = cfg.get("clips_per_minute")
    extra_rules = str(cfg.get("extra_rules") or "")
    mentions = str(cfg.get("mentions") or "")
    hashtags = str(cfg.get("hashtags") or "")
    mode = cfg.get("mode")
    if publish and send_to_telegram:
        raise ValueError("'publish' y 'send_to_telegram' no pueden ser True a la vez.")
    print(f"[process-video] configuración efectiva: {cfg}")

    try:
        _report_status(video_id, "downloading")
        video = download_video(url, clip_min_seconds, clip_max_seconds)
        path = video["path"]

        _report_status(video_id, "transcribing")
        transcribe_video(path, language)

        _report_status(video_id, "planning")
        planned = plan_cuts(
            path,
            video["clip_min_seconds"],
            video["clip_max_seconds"],
            clips_per_minute,
            extra_rules,
        )
        cuts = planned["cuts"]
        print(f"[process-video] {len(cuts)} corte(s) planificado(s) para {path}")

        if not cuts:
            if video_id:
                report_render(video_id, [], [], complete=True, source_path=path)
            return {
                "url": url,
                "video": video,
                "cuts": [],
                "clips": [],
                "failed": 0,
                "published": [],
                "deferred": [],
            }

        _report_status(video_id, "rendering")
        # Renderizamos de uno en uno: el límite `editor-9x16=1` ya serializa el
        # trabajo y así podemos avisar a control (y a Telegram) en cuanto termina
        # cada clip, sin esperar a que acaben todos.
        clips = []
        failed = 0
        failed_reports: list[dict] = []
        for cut in cuts:
            try:
                clip = render_clip(
                    path,
                    cut["start"],
                    cut["end"],
                    cut.get("sign"),
                )
            except Exception as exc:  # noqa: BLE001 - un clip no tumba el resto
                failed += 1
                error = str(exc)[:4000] or "fallo de render"
                failed_report = {
                    "start": cut["start"],
                    "end": cut["end"],
                    "duration": cut["end"] - cut["start"],
                    "sign": cut.get("sign"),
                    "error": error,
                }
                failed_reports.append(failed_report)
                ledger.add_failed_render(
                    path, cut["start"], cut["end"], cut.get("sign"), error
                )
                print(
                    f"[process-video] Clip {cut['start']}-{cut['end']} falló: {error}"
                )
                if video_id:
                    report_render(video_id, [], [failed_report], complete=False)
                continue

            # El título se compone fuera de DeepSeek: cuerpo (title/sign) +
            # menciones y hashtags de la campaña.
            clip["caption"] = title_for_cut(cut, mentions, hashtags, extra_rules)
            clips.append(clip)

            if video_id:
                # Aviso incremental: control guarda y manda este clip a Telegram
                # ya mismo, aunque queden cortes por renderizar.
                report_render(video_id, [clip], [], complete=False)
            elif send_to_telegram:
                notify_render([clip], source=path, caption=caption)

        if video_id:
            # Cierra el vídeo en control (estado `rendered`/`failed`, limpieza y
            # posible arranque del siguiente de la cola).
            report_render(video_id, [], [], complete=True, source_path=path)
        elif send_to_telegram:
            print(
                f"[process-video] {len(clips)} clip(s) enviados a Telegram para "
                "aprobación."
            )

        published = []
        deferred = []
        if publish:
            for clip in clips:
                clip_title = clip.get("caption") or caption
                try:
                    published.append(publish_clip(clip["path"], clip_title, mode))
                except PublishBlocked as exc:
                    ledger.add_pending(clip["path"], clip_title, mode)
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
    except Exception as exc:  # noqa: BLE001
        _report_status(video_id, "failed", error=str(exc)[:4000])
        raise
