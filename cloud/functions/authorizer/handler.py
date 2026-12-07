"""Autorizador de API Gateway (HTTP API, respuestas simples): valida `x-api-key`."""
from __future__ import annotations

import hmac
import os
from typing import Any


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, bool]:
    expected = os.environ.get("API_KEY", "")
    received = (event.get("headers") or {}).get("x-api-key", "")
    return {"isAuthorized": bool(expected) and hmac.compare_digest(received.encode(), expected.encode())}
