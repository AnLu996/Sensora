"""Clave de la API de AWS: se lee de API_KEY y viaja en la cabecera x-api-key."""
from __future__ import annotations

import os


def api_key_headers() -> dict[str, str]:
    key = os.environ.get("API_KEY", "")
    return {"x-api-key": key} if key else {}
