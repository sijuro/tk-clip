"""Contratos de datos espejo de las respuestas HTTP de los servicios.

Todos los modelos permiten campos extra (`extra="allow"`) para no romperse si
un servicio añade metadatos nuevos (p. ej. width/height de ffprobe).
"""

from pydantic import BaseModel, ConfigDict


class _Base(BaseModel):
    model_config = ConfigDict(extra="allow")


class Cut(_Base):
    start: float
    end: float
    sign: str | None = None
    # Título de TikTok propuesto por DeepSeek (solo si hay reglas adicionales).
    title: str | None = None


class DownloadedVideo(_Base):
    status: str
    file_id: str
    filename: str
    path: str
    clip_min_seconds: float
    clip_max_seconds: float


class Transcription(_Base):
    status: str
    path: str
    language: str | None = None
    # `sentences` y `words` son listas grandes; se dejan como dicts crudos.
    sentences: list[dict] = []
    words: list[dict] = []


class PlannedCuts(_Base):
    status: str
    path: str
    duration: float
    clips_per_minute: float
    expected_cuts: int
    cuts: list[Cut]


class RenderedClip(_Base):
    status: str
    clip_id: str
    source_key: str
    path: str
    start: float
    end: float
    duration: float
    sign: str | None = None


class PublishResult(_Base):
    status: str
    mode: str | None = None
    publish_id: str | None = None
    publish_status: str | None = None
    message: str | None = None
