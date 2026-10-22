"""Configuración de los flows: URLs internas de los servicios y timeouts.

Los timeouts deben ser holgadamente mayores que los timeouts internos de cada
servicio, porque envuelven la llamada HTTP completa.
"""

import os


def _url(name: str, default: str) -> str:
    return os.getenv(name, default).rstrip("/")


DOWNLOADER_URL = _url("DOWNLOADER_URL", "http://downloader:8000")
TRANSCRIBER_URL = _url("TRANSCRIBER_URL", "http://transcriber:8003")
EDITOR_URL = _url("EDITOR_URL", "http://editor:8001")
UPLOADER_URL = _url("UPLOADER_URL", "http://uploader:8002")
BOT_URL = _url("BOT_URL", "http://bot:8004")
CONTROL_URL = _url("CONTROL_URL", "http://control:8005")
CONTROL_TOKEN = os.getenv("CONTROL_TOKEN", "change-me")

DOWNLOAD_TIMEOUT = float(os.getenv("FLOW_DOWNLOAD_TIMEOUT", "1800"))
TRANSCRIBE_TIMEOUT = float(os.getenv("FLOW_TRANSCRIBE_TIMEOUT", "3600"))
PLAN_TIMEOUT = float(os.getenv("FLOW_PLAN_TIMEOUT", "300"))
RENDER_TIMEOUT = float(os.getenv("FLOW_RENDER_TIMEOUT", "1800"))
PUBLISH_TIMEOUT = float(os.getenv("FLOW_PUBLISH_TIMEOUT", "900"))
NOTIFY_TIMEOUT = float(os.getenv("FLOW_NOTIFY_TIMEOUT", "300"))
CONTROL_TIMEOUT = float(os.getenv("FLOW_CONTROL_TIMEOUT", "600"))

# Ventana de borradores de TikTok: si ya hay este número de clips enviados a la
# bandeja en las últimas 24 h, se posponen las publicaciones en vez de fallar.
MAX_INBOX_DRAFTS = int(os.getenv("MAX_INBOX_DRAFTS", "5"))
