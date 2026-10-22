"""Tests del runner manual (`python -m flows.run`)."""

import flows.run as run


def test_cli_pasa_config_y_overrides(monkeypatch):
    capturado = {}
    monkeypatch.setattr(run, "process_video", lambda **kw: capturado.update(kw))

    run.main(["mi-trabajo.yml", "--clip-max", "120"])

    assert capturado["config_path"] == "mi-trabajo.yml"
    assert capturado["clip_max_seconds"] == 120.0
    # Lo no indicado va como None para que decida el fichero/flow.
    assert capturado["clip_min_seconds"] is None
    assert capturado["publish"] is None


def test_cli_con_flags_sueltos(monkeypatch):
    capturado = {}
    monkeypatch.setattr(run, "process_video", lambda **kw: capturado.update(kw))

    run.main(["--url", "http://v", "--clip-min", "45", "--clip-max", "90", "--publish", "--mode", "direct"])

    assert capturado["url"] == "http://v"
    assert capturado["clip_min_seconds"] == 45.0
    assert capturado["clip_max_seconds"] == 90.0
    assert capturado["publish"] is True
    assert capturado["mode"] == "direct"
    assert capturado["config_path"] is None


def test_cli_flags_de_cortes_y_titulo(monkeypatch):
    capturado = {}
    monkeypatch.setattr(run, "process_video", lambda **kw: capturado.update(kw))

    run.main(
        [
            "--minutes-per-cut",
            "2",
            "--extra-rules",
            "prioriza momentos polémicos",
            "--mentions",
            "@cuenta",
            "--hashtags",
            "#politica",
        ]
    )

    assert capturado["minutes_per_cut"] == 2.0
    assert capturado["extra_rules"] == "prioriza momentos polémicos"
    assert capturado["mentions"] == "@cuenta"
    assert capturado["hashtags"] == "#politica"


def test_cli_flag_config_equivale_al_posicional(monkeypatch):
    capturado = {}
    monkeypatch.setattr(run, "process_video", lambda **kw: capturado.update(kw))

    run.main(["--config", "otro.yml"])

    assert capturado["config_path"] == "otro.yml"


def test_cli_no_publish_anula_el_fichero(monkeypatch):
    capturado = {}
    monkeypatch.setattr(run, "process_video", lambda **kw: capturado.update(kw))

    run.main(["mi-trabajo.yml", "--no-publish"])

    assert capturado["publish"] is False
