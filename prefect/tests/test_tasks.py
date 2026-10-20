"""Tests de las tasks: políticas declaradas, cuerpo y guard de borradores."""

import contextlib

import httpx
import pytest
import respx

from flows import tasks


@pytest.fixture
def sin_concurrencia(monkeypatch):
    monkeypatch.setattr(tasks, "concurrency", lambda *a, **k: contextlib.nullcontext())


def test_politicas_declaradas():
    assert tasks.download_video.retries == 2
    assert tasks.transcribe_video.retries == 2
    assert tasks.plan_cuts.retries == 3
    assert tasks.render_clip.retries == 1
    assert tasks.publish_clip.retries == 3
    assert tasks.download_video.timeout_seconds == int(tasks.settings.DOWNLOAD_TIMEOUT)
    assert tasks.render_clip.timeout_seconds == int(tasks.settings.RENDER_TIMEOUT)
    # La publicación no debe reintentar spam ni la ventana llena de borradores.
    assert tasks.publish_clip.retry_condition_fn is tasks._retry_publish
    # transcribe/plan/render llevan caché por inputs (evita repetir trabajo pesado).
    assert "Inputs" in type(tasks.transcribe_video.cache_policy).__name__
    assert "Inputs" in type(tasks.plan_cuts.cache_policy).__name__
    assert "Inputs" in type(tasks.render_clip.cache_policy).__name__


class _FakeState:
    """Imita Prefect: con raise_on_failure=False, `result()` devuelve la
    excepción (no la lanza), por eso `str(result())` contiene el mensaje."""

    def __init__(self, value=None, error=None):
        self._value = value
        self._error = error

    def result(self, raise_on_failure=False):
        if self._error is not None and raise_on_failure:
            raise self._error
        return self._error if self._error is not None else self._value


class _EstadoQueRevienta:
    def result(self, raise_on_failure=False):
        raise RuntimeError("no se pudo leer el estado")


def test_retry_publish_no_reintenta_spam():
    assert tasks._retry_publish(None, None, _FakeState(error="TikTok: [spam_risk_too_many_posts]")) is False


def test_retry_publish_no_reintenta_ventana_llena():
    assert tasks._retry_publish(None, None, _FakeState(error=tasks.PublishBlocked("lleno"))) is False


def test_retry_publish_reintenta_otros():
    assert tasks._retry_publish(None, None, _FakeState(error="TikTok: [network_error]")) is True
    assert tasks._retry_publish(None, None, _FakeState(value="todo ok")) is True
    # Si no se puede leer el estado, se reintenta por defecto.
    assert tasks._retry_publish(None, None, _EstadoQueRevienta()) is True


@respx.mock
def test_cuerpo_transcribe(sin_concurrencia, monkeypatch):
    monkeypatch.setattr(tasks.settings, "TRANSCRIBER_URL", "http://transcriber:8003")
    route = respx.post("http://transcriber:8003/transcribe").mock(
        return_value=httpx.Response(
            200,
            json={"status": "success", "path": "/data/videos/v.mp4", "language": "es", "sentences": [], "words": []},
        )
    )
    out = tasks.transcribe_video.fn("/data/videos/v.mp4")
    assert out["language"] == "es"
    assert route.called


@respx.mock
def test_cuerpo_render_clip(sin_concurrencia, monkeypatch):
    monkeypatch.setattr(tasks.settings, "EDITOR_URL", "http://editor:8001")
    respx.post("http://editor:8001/make-clip").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "success",
                "clip_id": "c1",
                "source_key": "v",
                "path": "/data/videos/clips/v/c1.mp4",
                "start": 0.0,
                "end": 40.0,
                "duration": 40.0,
                "width": 1080,
                "height": 1920,
            },
        )
    )
    out = tasks.render_clip.fn("/data/videos/v.mp4", 0.0, 40.0, None)
    assert out["width"] == 1080 and out["height"] == 1920


@respx.mock
def test_publish_clip_bloqueado_por_ventana(sin_concurrencia, ledger_tmp, monkeypatch):
    monkeypatch.setattr(tasks.settings, "MAX_INBOX_DRAFTS", 1)
    monkeypatch.setattr(tasks.settings, "UPLOADER_URL", "http://uploader:8002")
    ledger_tmp.record_publish("/clips/a.mp4", "inbox", "pid", "SEND_TO_USER_INBOX")
    route = respx.post("http://uploader:8002/upload").mock(
        return_value=httpx.Response(200, json={"status": "success"})
    )
    with pytest.raises(tasks.PublishBlocked):
        tasks.publish_clip.fn("/clips/b.mp4")
    assert not route.called


@respx.mock
def test_publish_clip_429_de_ventana_se_convierte_en_bloqueo(sin_concurrencia, ledger_tmp, monkeypatch):
    monkeypatch.setattr(tasks.settings, "MAX_INBOX_DRAFTS", 5)
    monkeypatch.setattr(tasks.settings, "UPLOADER_URL", "http://uploader:8002")
    respx.post("http://uploader:8002/upload").mock(
        return_value=httpx.Response(429, text="TikTok rechaza: spam_risk_too_many_pending_share")
    )
    with pytest.raises(tasks.PublishBlocked):
        tasks.publish_clip.fn("/clips/a.mp4")


@respx.mock
def test_publish_clip_registra_en_ledger(sin_concurrencia, ledger_tmp, monkeypatch):
    monkeypatch.setattr(tasks.settings, "MAX_INBOX_DRAFTS", 5)
    monkeypatch.setattr(tasks.settings, "UPLOADER_URL", "http://uploader:8002")
    respx.post("http://uploader:8002/upload").mock(
        return_value=httpx.Response(
            200,
            json={"status": "success", "mode": "inbox", "publish_id": "p", "publish_status": "SEND_TO_USER_INBOX"},
        )
    )
    out = tasks.publish_clip.fn("/clips/a.mp4", "cap")
    assert out["publish_id"] == "p"
    assert ledger_tmp.inbox_drafts_last_24h() == 1
