"""Tests del cargador de configuración por ejecución."""

import pytest

from flows import config


def test_sin_fichero_devuelve_vacio():
    assert config.load_config(None) == {}


def test_yaml_y_json(tmp_path):
    yml = tmp_path / "a.yml"
    yml.write_text("clip_min_seconds: 45\nclip_max_seconds: 90\n", encoding="utf-8")
    assert config.load_config(str(yml)) == {"clip_min_seconds": 45, "clip_max_seconds": 90}

    js = tmp_path / "b.json"
    js.write_text('{"publish": true, "caption": "hola"}', encoding="utf-8")
    assert config.load_config(str(js)) == {"publish": True, "caption": "hola"}


def test_ruta_relativa_usa_config_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    (tmp_path / "job.yml").write_text("language: es\n", encoding="utf-8")
    assert config.load_config("job.yml") == {"language": "es"}


def test_fichero_inexistente(tmp_path):
    with pytest.raises(FileNotFoundError):
        config.load_config(str(tmp_path / "no-existe.yml"))


def test_claves_de_titulo_y_cortes(tmp_path):
    f = tmp_path / "nuevas.yml"
    f.write_text(
        "minutes_per_cut: 2\n"
        "extra_rules: prioriza momentos polémicos\n"
        "mentions: '@cuenta'\n"
        "hashtags: '#politica'\n",
        encoding="utf-8",
    )
    assert config.load_config(str(f)) == {
        "minutes_per_cut": 2,
        "extra_rules": "prioriza momentos polémicos",
        "mentions": "@cuenta",
        "hashtags": "#politica",
    }


def test_clave_desconocida(tmp_path):
    f = tmp_path / "c.yml"
    f.write_text("clip_min: 45\n", encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        config.load_config(str(f))
    assert "clip_min" in str(exc.value)


def test_no_es_objeto(tmp_path):
    f = tmp_path / "d.yml"
    f.write_text("- 1\n- 2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        config.load_config(str(f))


def test_resolve_sin_fichero_descarta_los_none():
    assert config.resolve({"url": "x", "caption": None}, None) == {"url": "x"}


def test_resolve_parametros_ganan_al_fichero(tmp_path):
    f = tmp_path / "job.yml"
    f.write_text("caption: del-fichero\nlanguage: es\n", encoding="utf-8")
    merged = config.resolve({"caption": "explícito"}, str(f))
    assert merged == {"caption": "explícito", "language": "es"}
