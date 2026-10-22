"""Tests de los clientes HTTP: payload correcto y mapeo de errores."""

import json

import httpx
import pytest
import respx

from flows import clients


@pytest.fixture
def urls(monkeypatch):
    monkeypatch.setattr(clients.settings, "DOWNLOADER_URL", "http://downloader:8000")
    monkeypatch.setattr(clients.settings, "TRANSCRIBER_URL", "http://transcriber:8003")
    monkeypatch.setattr(clients.settings, "EDITOR_URL", "http://editor:8001")
    monkeypatch.setattr(clients.settings, "UPLOADER_URL", "http://uploader:8002")


@respx.mock
def test_download_envia_la_url(urls):
    route = respx.post("http://downloader:8000/download").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "success",
                "file_id": "abc",
                "filename": "abc.mp4",
                "path": "/data/videos/abc.mp4",
                "clip_min_seconds": 30.0,
                "clip_max_seconds": 60.0,
                "duration": 120.0,
            },
        )
    )
    out = clients.download("https://youtu.be/x")
    assert out["path"] == "/data/videos/abc.mp4"
    assert json.loads(route.calls.last.request.content) == {"url": "https://youtu.be/x"}


@respx.mock
def test_download_incluye_clip_min_max_si_se_pasan(urls):
    route = respx.post("http://downloader:8000/download").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "success",
                "file_id": "abc",
                "filename": "abc.mp4",
                "path": "/data/videos/abc.mp4",
                "clip_min_seconds": 45.0,
                "clip_max_seconds": 90.0,
            },
        )
    )
    clients.download("https://youtu.be/x", 45.0, 90.0)
    assert json.loads(route.calls.last.request.content) == {
        "url": "https://youtu.be/x",
        "clip_min_seconds": 45.0,
        "clip_max_seconds": 90.0,
    }


@respx.mock
def test_transcribe_payload_minimo(urls):
    route = respx.post("http://transcriber:8003/transcribe").mock(
        return_value=httpx.Response(
            200,
            json={"status": "success", "path": "/data/videos/abc.mp4", "language": "es", "sentences": [], "words": []},
        )
    )
    out = clients.transcribe("/data/videos/abc.mp4")
    assert out["language"] == "es"
    assert json.loads(route.calls.last.request.content) == {"path": "/data/videos/abc.mp4"}


@respx.mock
def test_plan_cuts_valida_modelo(urls):
    route = respx.post("http://transcriber:8003/plan-cuts").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "success",
                "path": "/data/videos/abc.mp4",
                "duration": 120.0,
                "clips_per_minute": 0.2,
                "expected_cuts": 1,
                "cuts": [{"start": 0.0, "end": 40.0, "sign": "hola"}],
            },
        )
    )
    out = clients.plan_cuts(
        "/data/videos/abc.mp4",
        30.0,
        60.0,
        0.5,
        "prioriza momentos polémicos",
    )
    assert out["cuts"][0]["sign"] == "hola"
    assert json.loads(route.calls.last.request.content) == {
        "path": "/data/videos/abc.mp4",
        "clip_min_seconds": 30.0,
        "clip_max_seconds": 60.0,
        "clips_per_minute": 0.5,
        "extra_rules": "prioriza momentos polémicos",
    }


@respx.mock
def test_error_500_lanza_service_error(urls):
    respx.post("http://downloader:8000/download").mock(
        return_value=httpx.Response(500, text="boom")
    )
    with pytest.raises(clients.ServiceError) as exc:
        clients.download("https://youtu.be/x")
    assert "500" in str(exc.value)


@respx.mock
def test_upload_incluye_mode_si_se_pasa(urls):
    route = respx.post("http://uploader:8002/upload").mock(
        return_value=httpx.Response(200, json={"status": "success", "mode": "inbox"})
    )
    clients.upload("/data/videos/clips/x/1.mp4", caption="cap", mode="inbox")
    assert json.loads(route.calls.last.request.content) == {
        "clip_path": "/data/videos/clips/x/1.mp4",
        "caption": "cap",
        "title": "cap",
        "mode": "inbox",
    }
