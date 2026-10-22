"""Configuración *por ejecución* a partir de un fichero.

Las variables de entorno del worker son globales al contenedor, así que dos
ejecuciones en paralelo no pueden usar `clip_min`/`clip_max` distintos. Para eso
está este fichero: se pasa `config_path` al lanzar el flow y sus claves se
mezclan con los parámetros explícitos (estos tienen prioridad).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

# Directorio donde viven los ficheros de configuración (se monta desde el host).
CONFIG_DIR = Path(os.getenv("CONFIG_DIR", "/app/configs"))

# Claves admitidas en el fichero: las mismas que acepta `process_video`, salvo
# `config_path` (que es la ruta al propio fichero).
ALLOWED_KEYS = {
    "url",
    "publish",
    "caption",
    "language",
    "clip_min_seconds",
    "clip_max_seconds",
    "minutes_per_cut",
    "clips_per_minute",
    "extra_rules",
    "mentions",
    "hashtags",
    "mode",
    "send_to_telegram",
}


def _resolve_path(config_path: str) -> Path:
    path = Path(config_path)
    return path if path.is_absolute() else CONFIG_DIR / path


def load_config(config_path: str | None) -> dict:
    """Lee un YAML/JSON y valida sus claves. Devuelve `{}` si no hay fichero."""
    if not config_path:
        return {}

    path = _resolve_path(config_path)
    if not path.is_file():
        raise FileNotFoundError(f"No existe el fichero de configuración: {path}")

    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".yml", ".yaml"):
        import yaml  # PyYAML ya viene con Prefect

        data = yaml.safe_load(text) or {}
    else:
        data = json.loads(text or "{}")

    if not isinstance(data, dict):
        raise ValueError(
            f"La configuración de {path} debe ser un objeto/dict, no {type(data).__name__}."
        )

    unknown = sorted(set(data) - ALLOWED_KEYS)
    if unknown:
        raise ValueError(
            f"Claves no soportadas en {path}: {unknown}. Válidas: {sorted(ALLOWED_KEYS)}."
        )
    return data


def resolve(explicit: dict, config_path: str | None = None) -> dict:
    """Mezcla el fichero con los parámetros explícitos.

    Los parámetros explícitos que no sean `None` tienen prioridad sobre el fichero.
    """
    merged = dict(load_config(config_path))
    for key, value in explicit.items():
        if value is not None:
            merged[key] = value
    return merged
