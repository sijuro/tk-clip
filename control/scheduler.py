"""Scheduler global de subidas.

Reglas:
- Se reserva la siguiente hora libre de la *cuenta*, no solo de la campaña.
- Se respeta el intervalo entre clips, la ventana horaria y el máximo móvil de
  24 h (el límite de TikTok es de 5 borradores).
- Se guarda en UTC; los cálculos se hacen en la zona horaria de la campaña.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

MAX_ATTEMPTS = 60


def next_slot(
    rules: dict,
    occupied: list[datetime],
    now: datetime | None = None,
) -> datetime:
    tz = ZoneInfo(str(rules.get("timezone") or "Europe/Madrid"))
    now_utc = _as_utc(now or datetime.now(timezone.utc))
    interval = timedelta(hours=float(rules.get("upload_interval_hours", 8)))
    max_uploads = int(rules.get("max_uploads_24h", 5))
    window_start = str(rules.get("upload_window_start") or "09:00")
    window_end = str(rules.get("upload_window_end") or "23:00")

    occupied_utc = sorted(_as_utc(value) for value in occupied if value is not None)
    candidate = now_utc + timedelta(minutes=5)

    first_raw = rules.get("first_upload_at")
    if first_raw:
        first = _parse_datetime(first_raw)
        if first is not None:
            candidate = max(candidate, first)

    if occupied_utc:
        candidate = max(candidate, occupied_utc[-1] + interval)

    for _ in range(MAX_ATTEMPTS):
        local = candidate.astimezone(tz)

        if not _inside_window(local.time(), window_start, window_end):
            candidate = _next_window_start(local, window_start, tz)
            continue

        rolling = [
            value
            for value in occupied_utc
            if candidate - timedelta(hours=24) < value <= candidate
        ]
        if len(rolling) >= max_uploads:
            candidate = _next_window_start(local, window_start, tz)
            continue

        previous = max((value for value in occupied_utc if value <= candidate), default=None)
        if previous is not None and candidate < previous + interval:
            candidate = previous + interval
            continue

        return _as_utc(candidate)

    return _as_utc(candidate)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_datetime(value) -> datetime | None:
    if isinstance(value, datetime):
        return _as_utc(value)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return _as_utc(parsed)


def _parse_time(value: str) -> time:
    hours, minutes = value.split(":")
    return time(hour=int(hours), minute=int(minutes))


def _inside_window(current: time, start: str, end: str) -> bool:
    start_time = _parse_time(start)
    end_time = _parse_time(end)
    if start_time == end_time:
        return True
    if start_time < end_time:
        return start_time <= current <= end_time
    # Ventana que cruza medianoche, p. ej. 22:00–06:00.
    return current >= start_time or current <= end_time


def _next_window_start(local: datetime, start: str, tz: ZoneInfo) -> datetime:
    """Siguiente ocurrencia de `start` en la zona de la campaña, en UTC."""
    start_time = _parse_time(start)
    today_start = datetime.combine(local.date(), start_time, tzinfo=tz)
    if local < today_start:
        next_local = today_start
    else:
        next_local = datetime.combine(
            local.date() + timedelta(days=1), start_time, tzinfo=tz
        )
    return next_local.astimezone(timezone.utc)


def day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Utilidad para tests: inicio y fin del día en UTC."""
    start = datetime.combine(day, time(0, 0), tzinfo=tz)
    end = start + timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)
