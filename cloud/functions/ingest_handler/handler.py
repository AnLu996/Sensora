"""Lambda `ingest_handler` — POST /v1/events.

Recibe eventos JSON enviados desde los nodos Fog (o directamente desde Edge en modo
cloud-only) a través de API Gateway HTTP v2, valida el contrato de los 9 tipos de
evento definidos en `shared/schemas/events.py`, propaga `trace_id` y encola el
mensaje en Amazon SQS para su procesamiento asíncrono por `process_handler`.

Arquitectura interna (SoC + SOLID):
- Excepciones personalizadas (`ValidationError`, `QueuePublishError`)
- Capa de validación (`EventValidator`)
- Capa de acceso a mensajería (`EventQueuePublisher` / `SqsEventPublisher`)
- Capa de lógica de negocio (`IngestService`)
- Capa de ruteo/controlador HTTP (`lambda_handler`)
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timezone
from typing import Any, Protocol
from uuid import uuid4

import boto3
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

# ── Constantes de contrato (alineadas con shared/schemas/events.py) ───────────
VALID_EVENT_TYPES: frozenset[str] = frozenset({
    "sensor_reading",
    "sensor_aggregate",
    "anomaly_detected",
    "actuator_command",
    "actuator_ack",
    "fog_heartbeat",
    "failover_event",
    "prediction",
    "trace_span",
    "room_control_command",
    "room_control_ack",
    "system_control_command",
    "system_control_ack",
})

REQUIRED_FIELDS_BY_TYPE: dict[str, tuple[str, ...]] = {
    "sensor_reading": ("building_id", "room_id", "sensor_id", "metric", "value", "unit", "fog_id"),
    "sensor_aggregate": ("building_id", "fog_id", "sensor_count", "aggregates"),
    "anomaly_detected": ("building_id", "room_id", "sensor_id", "metric", "value", "threshold", "fog_id", "rule_name"),
    "actuator_command": ("building_id", "room_id", "actuator_id", "actuator_type", "action", "fog_id"),
    "actuator_ack": ("building_id", "room_id", "actuator_id", "action", "success", "fog_id"),
    "fog_heartbeat": ("fog_id", "building_id", "active_sensors", "epoch"),
    "failover_event": ("failed_fog_id", "backup_fog_id", "affected_building_id", "epoch"),
    "prediction": ("building_id", "predicted_energy_w", "model_version"),
    "trace_span": ("span_name", "duration_ms", "source"),
    "room_control_command": ("building_id", "room_id", "control"),
    "room_control_ack": ("command_id", "building_id", "room_id", "control", "success"),
    "system_control_command": ("paused",),
    "system_control_ack": ("command_id", "paused", "success"),
}

VALID_MODES: frozenset[str] = frozenset({"fog-cloud", "cloud-only"})


# ── Excepciones de dominio ────────────────────────────────────────────────────
class IngestError(Exception):
    """Excepción base para errores controlados dentro de `ingest_handler`."""

    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ValidationError(IngestError):
    """Se lanza cuando el JSON recibido no cumple el esquema de evento."""

    status_code = 400
    error_code = "VALIDATION_ERROR"


class QueuePublishError(IngestError):
    """Se lanza cuando falla la publicación del evento en Amazon SQS."""

    status_code = 502
    error_code = "QUEUE_PUBLISH_ERROR"


# ── Capa de validación ────────────────────────────────────────────────────────
class EventValidator:
    """Valida y normaliza payloads de entrada antes de pasarlos al servicio."""

    @staticmethod
    def parse_body(raw_body: Any) -> dict[str, Any]:
        """Parsea el cuerpo HTTP de API Gateway (string JSON o dict) y verifica que sea objeto."""
        if raw_body is None or raw_body == "":
            raise ValidationError("El cuerpo de la petición no puede estar vacío.")

        if isinstance(raw_body, dict):
            return dict(raw_body)

        if not isinstance(raw_body, str):
            raise ValidationError("El cuerpo de la petición debe ser una cadena JSON válida.")

        try:
            parsed = json.loads(raw_body)
        except json.JSONDecodeError as exc:
            raise ValidationError(f"JSON inválido: {exc.msg}") from exc

        if not isinstance(parsed, dict):
            raise ValidationError("El payload JSON debe ser un objeto (dict).")
        return parsed

    @staticmethod
    def validate_and_enrich(payload: dict[str, Any], header_trace_id: str | None = None) -> dict[str, Any]:
        """Valida campos base y específicos por `event_type`, y completa metadatos de trazabilidad."""
        event_id = payload.get("event_id")
        if not isinstance(event_id, str) or not event_id.strip():
            raise ValidationError("El campo 'event_id' es obligatorio y debe ser un texto no vacío.")

        event_type = payload.get("event_type")
        if not isinstance(event_type, str) or event_type not in VALID_EVENT_TYPES:
            raise ValidationError(
                f"El campo 'event_type' es inválido. Valores permitidos: {sorted(VALID_EVENT_TYPES)}"
            )

        required_fields = REQUIRED_FIELDS_BY_TYPE.get(event_type, ())
        missing = [field for field in required_fields if payload.get(field) is None]
        if missing:
            raise ValidationError(
                f"Faltan campos obligatorios para '{event_type}': {', '.join(missing)}"
            )

        mode = payload.get("mode", "fog-cloud")
        if mode not in VALID_MODES:
            raise ValidationError(f"El campo 'mode' debe ser uno de: {sorted(VALID_MODES)}")

        # Validación numérica finita para evitar NaN/Infinity en eventos de sensores o predicciones
        for numeric_field in ("value", "threshold", "predicted_energy_w", "duration_ms"):
            if numeric_field in payload and payload[numeric_field] is not None:
                val = payload[numeric_field]
                if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
                    raise ValidationError(f"El campo '{numeric_field}' debe ser un número finito.")

        enriched = dict(payload)
        enriched["event_id"] = event_id.strip()
        enriched["mode"] = mode
        enriched.setdefault("schema_version", "1.0")
        enriched.setdefault("timestamp", datetime.now(timezone.utc).isoformat())

        trace_id = enriched.get("trace_id") or header_trace_id or str(uuid4())
        enriched["trace_id"] = str(trace_id).strip()
        enriched["ingested_at"] = datetime.now(timezone.utc).isoformat()
        return enriched


# ── Capa de acceso a mensajería (DIP) ─────────────────────────────────────────
class EventQueuePublisher(Protocol):
    """Interfaz abstracta para publicar eventos en una cola de mensajería."""

    def publish(self, event_payload: dict[str, Any]) -> str:
        """Publica el evento y devuelve el identificador del mensaje en la cola."""


class SqsEventPublisher:
    """Implementación concreta de publicación en Amazon SQS usando boto3."""

    def __init__(self, sqs_client: Any, queue_url: str) -> None:
        self._sqs = sqs_client
        self._queue_url = queue_url

    def publish(self, event_payload: dict[str, Any]) -> str:
        """Envía el evento serializado a SQS con atributos de trazabilidad.

        Soporta tanto colas estándar (por defecto en Terraform) como colas FIFO
        sin pasar parámetros inválidos `None`.
        """
        if not self._queue_url:
            raise QueuePublishError("SQS_QUEUE_URL no está configurado en las variables de entorno.")

        message_attributes: dict[str, dict[str, str]] = {
            "event_type": {"DataType": "String", "StringValue": str(event_payload["event_type"])},
            "trace_id": {"DataType": "String", "StringValue": str(event_payload["trace_id"])},
        }
        building_id = event_payload.get("building_id") or event_payload.get("affected_building_id")
        if building_id:
            message_attributes["building_id"] = {"DataType": "String", "StringValue": str(building_id)}

        params: dict[str, Any] = {
            "QueueUrl": self._queue_url,
            "MessageBody": json.dumps(event_payload, separators=(",", ":")),
            "MessageAttributes": message_attributes,
        }
        # Solo colas FIFO aceptan MessageGroupId y MessageDeduplicationId
        if self._queue_url.endswith(".fifo"):
            params["MessageGroupId"] = str(building_id or "campus")
            params["MessageDeduplicationId"] = str(event_payload["event_id"])

        try:
            response = self._sqs.send_message(**params)
            return str(response["MessageId"])
        except (ClientError, BotoCoreError) as exc:
            raise QueuePublishError(f"Error al publicar mensaje en SQS: {exc}") from exc


# ── Capa de lógica de negocio ─────────────────────────────────────────────────
class IngestService:
    """Coordina la validación del evento y su encolado seguro en SQS."""

    def __init__(self, publisher: EventQueuePublisher) -> None:
        self._publisher = publisher

    def ingest_event(self, raw_body: Any, header_trace_id: str | None = None) -> dict[str, Any]:
        """Valida el evento recibido, lo envía a SQS y devuelve el acuse de recibo."""
        payload = EventValidator.parse_body(raw_body)
        enriched = EventValidator.validate_and_enrich(payload, header_trace_id=header_trace_id)
        message_id = self._publisher.publish(enriched)

        logger.info(json.dumps({
            "action": "event_ingested",
            "event_id": enriched["event_id"],
            "event_type": enriched["event_type"],
            "trace_id": enriched["trace_id"],
            "message_id": message_id,
        }))

        return {
            "accepted": True,
            "event_id": enriched["event_id"],
            "event_type": enriched["event_type"],
            "trace_id": enriched["trace_id"],
            "message_id": message_id,
        }


# ── Fábrica y controlador AWS Lambda ──────────────────────────────────────────
_cached_service: IngestService | None = None


def _get_service() -> IngestService:
    """Crea (y cachea entre invocaciones calientes) el servicio de ingesta."""
    global _cached_service
    if _cached_service is None:
        region = os.environ.get("AWS_REGION_NAME", "us-east-1")
        queue_url = os.environ.get("SQS_QUEUE_URL", "")
        sqs_client = boto3.client("sqs", region_name=region)
        _cached_service = IngestService(SqsEventPublisher(sqs_client, queue_url))
    return _cached_service


def reset_service_cache() -> None:
    """Reinicia el caché global del servicio (útil para aislamiento en pruebas unitarias)."""
    global _cached_service
    _cached_service = None


def _build_response(status_code: int, body: dict[str, Any], trace_id: str | None = None) -> dict[str, Any]:
    """Construye una respuesta HTTP v2 uniforme con cabeceras JSON y CORS."""
    headers = {
        "Content-Type": "application/json",
        "Access-Control-Allow-Origin": "*",
    }
    if trace_id:
        headers["X-Trace-Id"] = trace_id
    return {
        "statusCode": status_code,
        "headers": headers,
        "body": json.dumps(body),
    }


def _extract_trace_header(event: dict[str, Any]) -> str | None:
    """Extrae la cabecera `x-trace-id` de forma insensible a mayúsculas."""
    headers = event.get("headers") or {}
    for key, value in headers.items():
        if key.lower() == "x-trace-id" and value:
            return str(value)
    return None


def lambda_handler(
    event: dict[str, Any],
    context: Any,
    service: IngestService | None = None,
) -> dict[str, Any]:
    """Controlador de entrada para API Gateway HTTP v2 (`POST /v1/events`).

    Delega validación y publicación a `IngestService` y traduce cualquier excepción
    de dominio en una respuesta HTTP estructurada (202, 400, 502 o 500).
    """
    active_service = service or _get_service()
    header_trace_id = _extract_trace_header(event)

    try:
        result = active_service.ingest_event(event.get("body"), header_trace_id=header_trace_id)
        return _build_response(202, result, trace_id=result["trace_id"])
    except IngestError as exc:
        logger.warning(json.dumps({
            "action": "ingest_rejected",
            "error_code": exc.error_code,
            "message": exc.message,
            "trace_id": header_trace_id,
        }))
        return _build_response(
            exc.status_code,
            {"error": exc.error_code, "message": exc.message},
            trace_id=header_trace_id,
        )
    except Exception as exc:
        logger.exception("Error inesperado en ingest_handler: %s", exc)
        return _build_response(
            500,
            {"error": "INTERNAL_ERROR", "message": "Error interno procesando la ingesta del evento."},
            trace_id=header_trace_id,
        )
