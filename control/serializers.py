"""Serialización de modelos SQLAlchemy al contrato JSON del frontend."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from db import Campaign, Clip, Video


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_rules(campaign: Campaign) -> dict[str, Any]:
    try:
        data = json.loads(campaign.rules_json or "{}")
    except json.JSONDecodeError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    # Las campañas creadas antes de estas reglas no tienen las claves nuevas.
    # Se normalizan aquí para que API, scheduler y worker vean siempre lo mismo.
    rules = {
        "minutes_per_cut": 5.0,
        "extra_rules": "",
        "mentions": "",
        "hashtags": "",
        **data,
    }
    if "minutes_per_cut" not in data:
        # Compatibilidad con el campo antiguo `clips_per_minute`.
        legacy = data.get("clips_per_minute")
        try:
            legacy_value = float(legacy) if legacy is not None else 0.0
        except (TypeError, ValueError):
            legacy_value = 0.0
        if legacy_value > 0:
            rules["minutes_per_cut"] = 1.0 / legacy_value
    try:
        rules["minutes_per_cut"] = float(rules.get("minutes_per_cut") or 5.0)
    except (TypeError, ValueError):
        rules["minutes_per_cut"] = 5.0
    if rules["minutes_per_cut"] <= 0:
        rules["minutes_per_cut"] = 5.0
    rules.pop("clips_per_minute", None)
    for key in ("extra_rules", "mentions", "hashtags"):
        value = rules.get(key)
        rules[key] = "" if value is None else str(value)
    return rules


def clip_to_dict(clip: Clip) -> dict[str, Any]:
    return {
        "id": clip.id,
        "video_id": clip.video_id,
        "path": clip.path,
        "sign": clip.sign,
        "start": clip.start,
        "end": clip.end,
        "duration": clip.duration,
        "status": clip.status,
        "scheduled_at": iso(clip.scheduled_at),
        "caption": clip.caption,
        "error": clip.error,
        "created_at": iso(clip.created_at),
        "uploaded_at": iso(clip.uploaded_at),
        "decided_at": iso(clip.decided_at),
        "decided_via": clip.decided_via,
        "telegram_message_id": clip.telegram_message_id,
    }


def video_to_dict(video: Video) -> dict[str, Any]:
    return {
        "id": video.id,
        "campaign_id": video.campaign_id,
        "url": video.url,
        "title": video.title,
        "caption": video.caption,
        "status": video.status,
        "flow_run_id": video.flow_run_id,
        "error": video.error,
        "created_at": iso(video.created_at),
        "clips": [clip_to_dict(clip) for clip in video.clips],
    }


def campaign_to_dict(campaign: Campaign) -> dict[str, Any]:
    return {
        "id": campaign.id,
        "name": campaign.name,
        "status": campaign.status,
        "rules": parse_rules(campaign),
        "videos": [video_to_dict(video) for video in campaign.videos],
        "created_at": iso(campaign.created_at),
        "updated_at": iso(campaign.updated_at),
    }


def clip_context(clip: Clip) -> dict[str, Any]:
    campaign = clip.video.campaign
    return {
        "clip": clip_to_dict(clip),
        "video": {
            "id": clip.video.id,
            "title": clip.video.title,
            "caption": clip.video.caption,
        },
        "campaign": {
            "id": campaign.id,
            "name": campaign.name,
            "rules": parse_rules(campaign),
        },
    }
