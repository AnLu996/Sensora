"""Hora y día como entradas del modelo, iguales en el entrenamiento y en producción."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

# Hora del campus (Perú, sin horario de verano). Los contenedores corren en UTC.
CAMPUS_TZ = timezone(timedelta(hours=-5))


def time_features(weekday: int, hour: float) -> dict[str, float]:
    """weekday: 0 = lunes. hour: 0 a 24, con decimales."""
    angle = 2 * math.pi * hour / 24
    return {
        "hour_sin": round(math.sin(angle), 6),
        "hour_cos": round(math.cos(angle), 6),
        "is_weekend": int(weekday >= 5),
    }


def current_time_features(now: datetime | None = None) -> dict[str, float]:
    local = (now or datetime.now(timezone.utc)).astimezone(CAMPUS_TZ)
    return time_features(local.weekday(), local.hour + local.minute / 60)
