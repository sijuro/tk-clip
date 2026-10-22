"""Tasks de Prefect: una por llamada a un servicio de cómputo.

La concurrencia se gobierna con límites globales (`concurrency`) creados en el
entrypoint del worker. Los límites y la caché hacen que reintentar un flow no
repita trabajo ya hecho.
"""

from prefect import task
from prefect.cache_policies import INPUTS
from prefect.concurrency.sync import concurrency
from prefect.tasks import exponential_backoff

from flows import clients, ledger, settings


class PublishBlocked(RuntimeError):
    """Publicación no intentada: la ventana de borradores de TikTok está llena.

    No es reintentable: el flow la trata como "pendiente" y la reprograma
    (deployment `publish-pending`).
    """


# Códigos de TikTok que significan "la ventana se llenó": se reprograman en vez
# de fallar. Otros `spam_risk*` (p. ej. baneo) son fatales y sí fallan.
_WINDOW_FULL_CODES = ("spam_risk_too_many_pending_share", "spam_risk_too_many_posts")


def _retry_publish(task, task_run, state) -> bool:
    """No reintentar ni el riesgo de spam ni la ventana llena de borradores."""
    try:
        result = state.result(raise_on_failure=False)
    except Exception:
        return True
    if isinstance(result, PublishBlocked):
        return False
    return "spam_risk" not in str(result)


@task(
    name="download-video",
    retries=2,
    retry_delay_seconds=10,
    timeout_seconds=int(settings.DOWNLOAD_TIMEOUT),
)
def download_video(
    url: str,
    clip_min_seconds: float | None = None,
    clip_max_seconds: float | None = None,
) -> dict:
    with concurrency("downloader", occupy=1):
        return clients.download(url, clip_min_seconds, clip_max_seconds)


@task(
    name="transcribe-video",
    retries=2,
    retry_delay_seconds=10,
    timeout_seconds=int(settings.TRANSCRIBE_TIMEOUT),
    cache_policy=INPUTS,
)
def transcribe_video(path: str, language: str | None = None) -> dict:
    with concurrency("whisper", occupy=1):
        return clients.transcribe(path, language)


@task(
    name="plan-cuts",
    retries=3,
    retry_delay_seconds=[10, 30, 60],
    timeout_seconds=int(settings.PLAN_TIMEOUT),
    cache_policy=INPUTS,
)
def plan_cuts(
    path: str,
    clip_min_seconds: float,
    clip_max_seconds: float,
    clips_per_minute: float | None = None,
    extra_rules: str = "",
) -> dict:
    with concurrency("deepseek", occupy=1):
        return clients.plan_cuts(
            path,
            clip_min_seconds,
            clip_max_seconds,
            clips_per_minute,
            extra_rules,
        )


@task(
    name="render-clip",
    retries=1,
    retry_delay_seconds=30,
    timeout_seconds=int(settings.RENDER_TIMEOUT),
    cache_policy=INPUTS,
)
def render_clip(input_path: str, start: float, end: float, sign: str | None = None) -> dict:
    with concurrency("editor-9x16", occupy=1):
        return clients.make_clip(input_path, start, end, sign)


@task(
    name="notify-render",
    retries=2,
    retry_delay_seconds=10,
    timeout_seconds=int(settings.NOTIFY_TIMEOUT),
)
def notify_render(clips: list[dict], source: str | None = None, caption: str = "") -> dict:
    """Manda los clips renderizados al bot de Telegram (modo legacy)."""
    return clients.notify_render(clips, source=source, caption=caption)


@task(
    name="report-render",
    retries=3,
    retry_delay_seconds=[10, 30, 60],
    timeout_seconds=int(settings.CONTROL_TIMEOUT),
)
def report_render(
    video_id: str,
    clips: list[dict],
    failed: list[dict],
    complete: bool = True,
    source_path: str | None = None,
) -> dict:
    """Guarda clips en control; con `complete=False` el render sigue en curso."""
    return clients.report_clips(
        video_id, clips, failed, complete=complete, source_path=source_path
    )


@task(
    name="publish-clip",
    retries=3,
    retry_delay_seconds=exponential_backoff(backoff_factor=3),
    retry_condition_fn=_retry_publish,
    timeout_seconds=int(settings.PUBLISH_TIMEOUT),
)
def publish_clip(clip_path: str, caption: str = "", mode: str | None = None) -> dict:
    effective_mode = (mode or "inbox").strip().lower()
    with concurrency("tiktok-publish", occupy=1):
        if effective_mode == "inbox":
            drafts = ledger.inbox_drafts_last_24h()
            if drafts >= settings.MAX_INBOX_DRAFTS:
                raise PublishBlocked(
                    f"{drafts} borrador(es) enviados en 24 h (máx {settings.MAX_INBOX_DRAFTS})"
                )
        result = _upload_or_block(clip_path, caption, mode)
        ledger.record_publish(
            clip_path,
            result.get("mode") or effective_mode,
            result.get("publish_id"),
            result.get("publish_status"),
        )
        return result


def _upload_or_block(clip_path: str, caption: str, mode: str | None) -> dict:
    """Sube el clip; si TikTok dice que la ventana está llena, lo marca como bloqueado."""
    try:
        return clients.upload(clip_path, caption, mode)
    except clients.ServiceError as exc:
        if any(code in str(exc) for code in _WINDOW_FULL_CODES):
            raise PublishBlocked(f"TikTok: ventana llena ({str(exc)[:200]})") from exc
        raise
