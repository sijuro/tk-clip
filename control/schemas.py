"""Contratos de entrada de la API de control."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
HTTP_RE = re.compile(r"^https?://", re.IGNORECASE)


class CampaignRules(BaseModel):
    model_config = ConfigDict(extra="ignore")

    clip_min_seconds: float = Field(default=30, gt=0)
    clip_max_seconds: float = Field(default=60, gt=0)
    # Minutos de vídeo original por cada corte. 5 = 1 corte cada 5 minutos.
    minutes_per_cut: float = Field(default=5.0, gt=0)
    # Instrucciones libres que se añaden al prompt de DeepSeek.
    extra_rules: str = Field(default="", max_length=4000)
    # Sufijo determinista del título de TikTok.
    mentions: str = Field(default="", max_length=500)
    hashtags: str = Field(default="", max_length=1000)
    language: str | None = None
    mode: Literal["inbox", "direct"] = "inbox"
    upload_interval_hours: float = Field(default=8, gt=0)
    upload_window_start: str = "09:00"
    upload_window_end: str = "23:00"
    max_uploads_24h: int = Field(default=5, ge=1, le=5)
    first_upload_at: datetime | None = None
    timezone: str = "Europe/Madrid"
    notify_telegram: bool = True

    @field_validator("upload_window_start", "upload_window_end")
    @classmethod
    def _valid_time(cls, value: str) -> str:
        if not TIME_RE.match(value):
            raise ValueError("la hora debe tener formato HH:MM")
        return value

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"zona horaria inválida: {value}") from exc
        return value

    @model_validator(mode="after")
    def _valid_range(self):
        if self.clip_min_seconds > self.clip_max_seconds:
            raise ValueError(
                "clip_min_seconds no puede ser mayor que clip_max_seconds"
            )
        # Sin solapamientos, cada corte debe caber en el intervalo elegido.
        # minutos_por_corte * 60 es el hueco disponible por corte.
        if self.minutes_per_cut * 60.0 < self.clip_min_seconds - 0.001:
            raise ValueError(
                "minutes_per_cut es demasiado bajo para clip_min_seconds: "
                "el intervalo entre cortes debe ser al menos la duración mínima"
            )
        return self


class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    rules: CampaignRules = Field(default_factory=CampaignRules)
    urls: list[str] = Field(default_factory=list)
    caption: str = ""

    @field_validator("urls")
    @classmethod
    def _valid_urls(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value.strip()]
        invalid = [value for value in cleaned if not HTTP_RE.match(value)]
        if invalid:
            raise ValueError(f"URLs no válidas: {invalid}")
        return cleaned


class CampaignPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    status: Literal["active", "paused", "draft", "archived"] | None = None
    rules: CampaignRules | None = None


class VideosCreate(BaseModel):
    urls: list[str] = Field(min_length=1)
    caption: str = ""

    @field_validator("urls")
    @classmethod
    def _valid_urls(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value.strip()]
        if not cleaned:
            raise ValueError("añade al menos una URL")
        invalid = [value for value in cleaned if not HTTP_RE.match(value)]
        if invalid:
            raise ValueError(f"URLs no válidas: {invalid}")
        return cleaned


class ClipReschedule(BaseModel):
    scheduled_at: datetime


class ProcessQueueRequest(BaseModel):
    video_id: str | None = None


class DecisionRequest(BaseModel):
    action: Literal["approve", "reject"]
    via: Literal["web", "telegram"] = "web"


class VideoStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: Literal[
        "queued",
        "downloading",
        "transcribing",
        "planning",
        "rendering",
        "rendered",
        "failed",
    ]
    title: str | None = None
    flow_run_id: str | None = None
    error: str | None = None


class ClipReport(BaseModel):
    model_config = ConfigDict(extra="ignore")

    path: str | None = None
    start: float
    end: float
    duration: float
    sign: str | None = None
    caption: str | None = None
    error: str | None = None


class ClipsReport(BaseModel):
    clips: list[ClipReport] = Field(default_factory=list)
    failed: list[ClipReport] = Field(default_factory=list)
    # False mientras el flow sigue renderizando: permite crear y enviar cada
    # clip a Telegram en cuanto está listo sin cerrar el vídeo todavía.
    complete: bool = True
    source_path: str | None = None


class UploadStatusRequest(BaseModel):
    status: Literal["uploading", "uploaded", "blocked", "upload_failed"]
    detail: str | None = None
