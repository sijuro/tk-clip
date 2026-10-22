"""Tests de la orquestación del flow principal (sin motor de Prefect).

Se ejecuta `process_video.fn` con las tasks sustituidas por dobles, de modo que
se comprueba el *orden*, la *tolerancia a fallos*, el *registro en el ledger* y
la *configuración por fichero/parámetro*.
"""

import pytest

import flows.process_video as pv


class _RenderFake:
    def __init__(self, registrados, fallan=()):
        self._registrados = registrados
        self._fallan = set(fallan)
        self._index = 0

    def __call__(self, path, start, end, sign=None):
        index = self._index
        self._index += 1
        self._registrados.append(("render", start))
        if index in self._fallan:
            raise RuntimeError("renderboom")
        return {"path": f"/clips/{index}.mp4", "start": start, "end": end, "sign": sign}


def _instalar(monkeypatch, registrados, *, fallan=(), publi_bloqueado=()):
    def download(url, clip_min_seconds=None, clip_max_seconds=None):
        registrados.append(("download", url, clip_min_seconds, clip_max_seconds))
        return {
            "path": "/d/v.mp4",
            "clip_min_seconds": clip_min_seconds if clip_min_seconds is not None else 30.0,
            "clip_max_seconds": clip_max_seconds if clip_max_seconds is not None else 60.0,
        }

    def transcribe(path, language=None):
        registrados.append(("transcribe", path))

    def plan(path, mn, mx, cpm=None, extra_rules=""):
        registrados.append(("plan", path, cpm, extra_rules))
        return {
            "cuts": [
                {"start": 0, "end": 40, "sign": "a"},
                {"start": 40, "end": 80, "sign": "b", "title": "Título custom"},
            ]
        }

    def publish(path, caption, mode=None):
        registrados.append(("publish", path))
        if path in publi_bloqueado:
            raise pv.PublishBlocked("ventana llena")
        return {"status": "success"}

    monkeypatch.setattr(pv, "download_video", download)
    monkeypatch.setattr(pv, "transcribe_video", transcribe)
    monkeypatch.setattr(pv, "plan_cuts", plan)
    monkeypatch.setattr(pv, "render_clip", _RenderFake(registrados, fallan=fallan))
    monkeypatch.setattr(pv, "publish_clip", publish)


def test_orden_completo_con_publicacion(monkeypatch, ledger_tmp):
    registrados = []
    _instalar(monkeypatch, registrados)
    resultado = pv.process_video.fn(url="http://video", publish=True, caption="cap")

    assert [r[0] for r in registrados] == ["download", "transcribe", "plan", "render", "render", "publish", "publish"]
    assert registrados[0] == ("download", "http://video", None, None)  # sin clip_min/max -> defaults
    assert [r[1] for r in registrados if r[0] == "render"] == [0, 40]
    assert len(resultado["clips"]) == 2
    assert resultado["failed"] == 0
    assert resultado["deferred"] == []
    assert resultado["video"]["path"] == "/d/v.mp4"


def test_sin_publicacion_no_publica(monkeypatch, ledger_tmp):
    registrados = []
    _instalar(monkeypatch, registrados)
    pv.process_video.fn(url="http://video", publish=False)
    assert "publish" not in [r[0] for r in registrados]


def test_un_clip_fallido_se_registra_y_no_tumba_el_flow(monkeypatch, ledger_tmp):
    registrados = []
    _instalar(monkeypatch, registrados, fallan={1})
    resultado = pv.process_video.fn(url="http://video", publish=True)

    assert resultado["failed"] == 1
    assert len(resultado["clips"]) == 1
    # Solo se publica el clip que se renderizó bien.
    assert [r for r in registrados if r[0] == "publish"] == [("publish", "/clips/0.mp4")]
    # El fallo queda registrado para reconciliarlo con `retry-failed`.
    fallidos = ledger_tmp.list_failed_renders()
    assert len(fallidos) == 1
    assert fallidos[0]["start"] == 40.0 and fallidos[0]["end"] == 80.0


def test_publicacion_bloqueada_queda_pendiente(monkeypatch, ledger_tmp):
    registrados = []
    _instalar(monkeypatch, registrados, publi_bloqueado={"/clips/1.mp4"})
    resultado = pv.process_video.fn(url="http://video", publish=True, caption="cap")

    assert resultado["deferred"] == ["/clips/1.mp4"]
    assert len(resultado["published"]) == 1
    assert [p["clip_path"] for p in ledger_tmp.list_pending()] == ["/clips/1.mp4"]


def test_sin_cortes_no_renderiza(monkeypatch, ledger_tmp):
    registrados = []
    monkeypatch.setattr(
        pv, "download_video",
        lambda url, mn=None, mx=None: {"path": "/d/v.mp4", "clip_min_seconds": 30.0, "clip_max_seconds": 60.0},
    )
    monkeypatch.setattr(pv, "transcribe_video", lambda path, language=None: None)
    monkeypatch.setattr(pv, "plan_cuts", lambda path, mn, mx, cpm=None, extra_rules="": {"cuts": []})
    monkeypatch.setattr(pv, "render_clip", _RenderFake(registrados))

    resultado = pv.process_video.fn(url="http://video")
    assert resultado["clips"] == []
    assert "render" not in [r[0] for r in registrados]


def test_minutos_por_corte_reglas_y_titulo(monkeypatch, ledger_tmp):
    registrados = []
    _instalar(monkeypatch, registrados)
    reportes = []
    monkeypatch.setattr(pv.clients, "report_video_status", lambda *args, **kwargs: {})
    monkeypatch.setattr(
        pv,
        "report_render",
        lambda video_id, clips, failed, complete=True, source_path=None: reportes.append(
            (video_id, clips, failed, complete)
        )
        or {"status": "ok"},
    )

    pv.process_video.fn(
        url="http://video",
        video_id="video-1",
        minutes_per_cut=2,
        extra_rules="usa títulos directos",
        mentions="@cuenta1 @cuenta2",
        hashtags="#politica #entrevista",
    )

    plan = next(item for item in registrados if item[0] == "plan")
    assert plan[2] == 0.5
    assert plan[3] == "usa títulos directos"

    clips = [clip for _, reported, _, _ in reportes for clip in reported]
    assert clips[0]["caption"] == "a @cuenta1 @cuenta2 #politica #entrevista"
    assert clips[1]["caption"] == (
        "Título custom @cuenta1 @cuenta2 #politica #entrevista"
    )
    # Cada clip se avisa por separado y el último cierre no lleva clips.
    assert [len(reported) for _, reported, _, _ in reportes] == [1, 1, 0]
    assert reportes[-1][3] is True


def test_config_por_fichero(monkeypatch, ledger_tmp, tmp_path):
    registrados = []
    _instalar(monkeypatch, registrados)
    cfg = tmp_path / "job.yml"
    cfg.write_text("clip_min_seconds: 45\nclip_max_seconds: 90\n", encoding="utf-8")

    pv.process_video.fn(url="http://video", config_path=str(cfg))

    assert registrados[0] == ("download", "http://video", 45, 90)


def test_parametro_gana_al_fichero(monkeypatch, ledger_tmp, tmp_path):
    registrados = []
    _instalar(monkeypatch, registrados)
    cfg = tmp_path / "job.yml"
    cfg.write_text("clip_min_seconds: 45\nclip_max_seconds: 90\n", encoding="utf-8")

    pv.process_video.fn(url="http://video", config_path=str(cfg), clip_min_seconds=15)

    assert registrados[0] == ("download", "http://video", 15, 90)


def test_url_desde_fichero(monkeypatch, ledger_tmp, tmp_path):
    registrados = []
    _instalar(monkeypatch, registrados)
    cfg = tmp_path / "job.yml"
    cfg.write_text("url: http://desde-fichero\n", encoding="utf-8")

    pv.process_video.fn(config_path=str(cfg))

    assert registrados[0][1] == "http://desde-fichero"


def test_sin_url_falla(monkeypatch, ledger_tmp):
    registrados = []
    _instalar(monkeypatch, registrados)
    with pytest.raises(ValueError):
        pv.process_video.fn()
