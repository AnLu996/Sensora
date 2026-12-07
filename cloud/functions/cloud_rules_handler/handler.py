"""Lambda `cloud_rules_handler` — POST /v1/decisions.

Aplica en la nube las mismas reglas de automatización que el motor Fog para el modo
`cloud-only` (usado en el experimento E1 de comparación de latencia Cloud-only vs
Fog-Cloud):
1. CO₂ > 1000 ppm → activar ventilación (histéresis de apagado < 800 ppm).
2. Temperatura > 28 °C → activar AC (histéresis de apagado < 25 °C).
3. Ocupación == 0 y consumo eléctrico > 100 W → apagar iluminación.
4. Sin lecturas de sensor por >= 10 s → emitir alerta `sensor_offline`.

Opcionalmente, si el payload incluye `"persist": true`, guarda el comando o anomalía
resultante en DynamoDB (`DYNAMODB_TABLE`) para trazabilidad.
"""
from __future__ import annotations

import json
import logging
import math
import os
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Protocol
from uuid import uuid4

import boto3
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

# ── Umbrales de reglas (alineados con README.md y docs/PLAN.md) ───────────────
CO2_HIGH_THRESHOLD = 1000.0
CO2_LOW_THRESHOLD = 800.0
TEMP_HIGH_THRESHOLD = 28.0
TEMP_LOW_THRESHOLD = 25.0
EMPTY_ROOM_ENERGY_THRESHOLD_W = 100.0
SENSOR_TIMEOUT_SECONDS = 10.0
TTL_DAYS = 7


# ── Excepciones de dominio ────────────────────────────────────────────────────
class RulesError(Exception):
    """Excepción base para errores controlados en `cloud_rules_handler`."""

    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ValidationError(RulesError):
    """El cuerpo de la solicitud no contiene una lectura evaluable válida."""

    status_code = 400
    error_code = "VALIDATION_ERROR"


class PersistenceError(RulesError):
    """Fallo al registrar la decisión generada en DynamoDB."""

    status_code = 502
    error_code = "PERSISTENCE_ERROR"


# ── Utilidades ────────────────────────────────────────────────────────────────
def _to_decimal(obj: Any) -> Any:
    """Convierte floats a `Decimal` antes de escribir en DynamoDB."""
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _to_decimal(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_to_decimal(v) for v in obj]
    return obj


def _require_finite_number(value: Any, field_name: str) -> float:
    """Valida que un campo sea numérico finito (no booleano, ni NaN/Inf)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValidationError(f"El campo '{field_name}' debe ser un número finito.")
    return float(value)


# ── Capa de acceso a datos opcional (DIP) ─────────────────────────────────────
class DecisionRepository(Protocol):
    """Interfaz para persistir eventos de decisión/anomalía en almacenamiento."""

    def save(self, item: dict[str, Any]) -> None:
        """Persiste el evento resultante de la evaluación de reglas."""


class DynamoDecisionRepository:
    """Persiste las decisiones generadas en la tabla `campuspulse-events`."""

    def __init__(self, table: Any) -> None:
        self._table = table

    def save(self, item: dict[str, Any]) -> None:
        """Escribe el evento de decisión/alerta en DynamoDB con TTL de 7 días."""
        enriched = dict(item)
        enriched["ttl"] = int(time.time()) + TTL_DAYS * 86400
        try:
            self._table.put_item(Item=_to_decimal(enriched))
        except (ClientError, BotoCoreError) as exc:
            raise PersistenceError(f"No se pudo guardar la decisión en DynamoDB: {exc}") from exc


# ── Motor de reglas (SRP / OCP) ───────────────────────────────────────────────
class CloudRulesEngine:
    """Evalúa lecturas de sensores o estado combinado de un aula y emite decisiones."""

    @staticmethod
    def _build_decision(
        *,
        building_id: str,
        room_id: str,
        rule_name: str,
        actuator: str | None,
        action: str,
        triggered: bool,
        metric: str,
        value: float,
        threshold: float,
        trace_id: str,
    ) -> dict[str, Any]:
        """Construye una estructura uniforme de decisión compatible con ActuatorCommand/Anomaly."""
        return {
            "event_id": str(uuid4()),
            "trace_id": trace_id,
            "event_type": "actuator_command" if actuator else "anomaly_detected",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": "cloud-only",
            "building_id": building_id,
            "room_id": room_id,
            "rule_name": rule_name,
            "actuator": actuator,
            "action": action,
            "triggered": triggered,
            "metric": metric,
            "value": value,
            "threshold": threshold,
        }

    def evaluate(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Evalúa las 4 reglas del sistema sobre una lectura puntual o estado de aula.

        Soporta:
        - Lectura individual: `{"building_id": "A", "room_id": "A-101", "metric": "co2", "value": 1200}`
        - Estado combinado de aula (para regla ocupación + energía y timeout):
          `{"building_id": "A", "room_id": "A-101", "occupancy": 0, "energy": 185.0, "seconds_since_last_reading": 12}`
        """
        building_id = str(payload.get("building_id") or "").strip()
        room_id = str(payload.get("room_id") or "").strip()
        if not building_id or not room_id:
            raise ValidationError("Los campos 'building_id' y 'room_id' son obligatorios.")

        trace_id = str(payload.get("trace_id") or uuid4())
        decisions: list[dict[str, Any]] = []

        metric = payload.get("metric")
        raw_value = payload.get("value")

        # 1. Regla de CO2 (> 1000 ppm activa ventilación; < 800 ppm apaga)
        co2_val = raw_value if metric == "co2" else payload.get("co2")
        if co2_val is not None:
            co2 = _require_finite_number(co2_val, "co2")
            if co2 > CO2_HIGH_THRESHOLD:
                decisions.append(self._build_decision(
                    building_id=building_id,
                    room_id=room_id,
                    rule_name="high_co2_ventilation",
                    actuator="ventilation",
                    action="on",
                    triggered=True,
                    metric="co2",
                    value=co2,
                    threshold=CO2_HIGH_THRESHOLD,
                    trace_id=trace_id,
                ))
            elif co2 < CO2_LOW_THRESHOLD:
                decisions.append(self._build_decision(
                    building_id=building_id,
                    room_id=room_id,
                    rule_name="normal_co2_ventilation",
                    actuator="ventilation",
                    action="off",
                    triggered=False,
                    metric="co2",
                    value=co2,
                    threshold=CO2_LOW_THRESHOLD,
                    trace_id=trace_id,
                ))

        # 2. Regla de temperatura (> 28 °C activa AC; < 25 °C apaga)
        temp_val = raw_value if metric == "temperature" else payload.get("temperature")
        if temp_val is not None:
            temp = _require_finite_number(temp_val, "temperature")
            if temp > TEMP_HIGH_THRESHOLD:
                decisions.append(self._build_decision(
                    building_id=building_id,
                    room_id=room_id,
                    rule_name="high_temperature_ac",
                    actuator="ac",
                    action="on",
                    triggered=True,
                    metric="temperature",
                    value=temp,
                    threshold=TEMP_HIGH_THRESHOLD,
                    trace_id=trace_id,
                ))
            elif temp < TEMP_LOW_THRESHOLD:
                decisions.append(self._build_decision(
                    building_id=building_id,
                    room_id=room_id,
                    rule_name="normal_temperature_ac",
                    actuator="ac",
                    action="off",
                    triggered=False,
                    metric="temperature",
                    value=temp,
                    threshold=TEMP_LOW_THRESHOLD,
                    trace_id=trace_id,
                ))

        # 3. Regla de ahorro energético: aula vacía (ocupación == 0) y consumo > 100 W → apagar iluminación
        occupancy_val = raw_value if metric == "occupancy" else payload.get("occupancy")
        energy_val = raw_value if metric == "energy" else payload.get("energy")
        if occupancy_val is not None and energy_val is not None:
            occupancy = _require_finite_number(occupancy_val, "occupancy")
            energy = _require_finite_number(energy_val, "energy")
            if occupancy == 0 and energy > EMPTY_ROOM_ENERGY_THRESHOLD_W:
                decisions.append(self._build_decision(
                    building_id=building_id,
                    room_id=room_id,
                    rule_name="empty_room_energy_waste",
                    actuator="lighting",
                    action="off",
                    triggered=True,
                    metric="energy",
                    value=energy,
                    threshold=EMPTY_ROOM_ENERGY_THRESHOLD_W,
                    trace_id=trace_id,
                ))

        # 4. Regla de timeout de sensor (>= 10 s sin lecturas → alerta a Cloud)
        timeout_val = payload.get("seconds_since_last_reading")
        if timeout_val is None and metric == "sensor_timeout":
            timeout_val = raw_value
        if timeout_val is not None:
            elapsed = _require_finite_number(timeout_val, "seconds_since_last_reading")
            if elapsed >= SENSOR_TIMEOUT_SECONDS:
                decisions.append(self._build_decision(
                    building_id=building_id,
                    room_id=room_id,
                    rule_name="sensor_timeout_alert",
                    actuator=None,
                    action="alert_sensor_offline",
                    triggered=True,
                    metric="sensor_timeout",
                    value=elapsed,
                    threshold=SENSOR_TIMEOUT_SECONDS,
                    trace_id=trace_id,
                ))

        return decisions


# ── Capa de servicio ──────────────────────────────────────────────────────────
class CloudRulesService:
    """Orquesta la validación del payload, evaluación de reglas y persistencia opcional."""

    def __init__(
        self,
        engine: CloudRulesEngine,
        repository: DecisionRepository | None = None,
    ) -> None:
        self._engine = engine
        self._repository = repository

    @staticmethod
    def _parse_body(raw_body: Any) -> dict[str, Any]:
        """Parsea el cuerpo JSON de API Gateway."""
        if raw_body is None or raw_body == "":
            raise ValidationError("El cuerpo de la petición no puede estar vacío.")
        if isinstance(raw_body, dict):
            return dict(raw_body)
        if not isinstance(raw_body, str):
            raise ValidationError("El cuerpo de la petición debe ser texto JSON.")
        try:
            parsed = json.loads(raw_body)
        except json.JSONDecodeError as exc:
            raise ValidationError(f"JSON inválido: {exc.msg}") from exc
        if not isinstance(parsed, dict):
            raise ValidationError("El payload JSON debe ser un objeto.")
        return parsed

    def evaluate_request(self, raw_body: Any) -> dict[str, Any]:
        """Evalúa las reglas, mide la latencia interna y persiste si `persist=True`."""
        started = time.perf_counter()
        payload = self._parse_body(raw_body)
        decisions = self._engine.evaluate(payload)

        persisted_count = 0
        if payload.get("persist") is True and self._repository is not None:
            for decision in decisions:
                self._repository.save(decision)
                persisted_count += 1

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        primary_decision = decisions[0] if decisions else None

        logger.info(json.dumps({
            "action": "cloud_rules_evaluated",
            "building_id": payload.get("building_id"),
            "room_id": payload.get("room_id"),
            "decisions_count": len(decisions),
            "persisted_count": persisted_count,
            "evaluation_ms": elapsed_ms,
        }))

        return {
            "decision": primary_decision,
            "decisions": decisions,
            "persisted": persisted_count,
            "evaluation_ms": elapsed_ms,
        }


# ── Fábrica y controlador AWS Lambda ──────────────────────────────────────────
_cached_service: CloudRulesService | None = None


def _get_service() -> CloudRulesService:
    """Crea y cachea el servicio de reglas conectado opcionalmente a DynamoDB."""
    global _cached_service
    if _cached_service is None:
        table_name = os.environ.get("DYNAMODB_TABLE", "")
        repository: DecisionRepository | None = None
        if table_name:
            region = os.environ.get("AWS_REGION_NAME", "us-east-1")
            table = boto3.resource("dynamodb", region_name=region).Table(table_name)
            repository = DynamoDecisionRepository(table)
        _cached_service = CloudRulesService(CloudRulesEngine(), repository=repository)
    return _cached_service


def reset_service_cache() -> None:
    """Reinicia el caché global del servicio para aislamiento en tests."""
    global _cached_service
    _cached_service = None


def _build_response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
    """Genera una respuesta HTTP v2 uniforme con cabeceras JSON y CORS."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(body),
    }


def lambda_handler(
    event: dict[str, Any],
    context: Any,
    service: CloudRulesService | None = None,
) -> dict[str, Any]:
    """Controlador de entrada para API Gateway HTTP v2 (`POST /v1/decisions`)."""
    active_service = service or _get_service()
    try:
        result = active_service.evaluate_request(event.get("body"))
        return _build_response(200, result)
    except RulesError as exc:
        logger.warning(json.dumps({"action": "rules_error", "error_code": exc.error_code, "message": exc.message}))
        return _build_response(exc.status_code, {"error": exc.error_code, "message": exc.message})
    except Exception as exc:
        logger.exception("Error inesperado en cloud_rules_handler: %s", exc)
        return _build_response(
            500,
            {"error": "INTERNAL_ERROR", "message": "Error interno evaluando reglas en la nube."},
        )
