"""Lambda `query_handler` — GET /v1/events/{id} y GET /v1/history.

Expone consultas de lectura sobre la tabla `campuspulse-events` en DynamoDB para el
Control Plane y el Frontend:
- `GET /v1/events/{id}`: obtiene un evento puntual por clave primaria `event_id`.
- `GET /v1/history`: consulta historial filtrando por `building_id` (GSI
  `building_id-timestamp-index`), `event_type` (GSI `event_type-timestamp-index`),
  rango temporal (`start_time`, `end_time`), `trace_id` y `limit` (1..500).
"""
from __future__ import annotations

import json
import logging
import os
from decimal import Decimal
from typing import Any, Protocol

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

BUILDING_INDEX = "building_id-timestamp-index"
EVENT_TYPE_INDEX = "event_type-timestamp-index"
DEFAULT_LIMIT = 100
MAX_LIMIT = 500


# ── Excepciones de dominio ────────────────────────────────────────────────────
class QueryError(Exception):
    """Excepción base para errores controlados de `query_handler`."""

    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ValidationError(QueryError):
    """Parámetros de consulta inválidos (ej. `limit` fuera de rango)."""

    status_code = 400
    error_code = "VALIDATION_ERROR"


class NotFoundError(QueryError):
    """Recurso o ruta no encontrada."""

    status_code = 404
    error_code = "NOT_FOUND"


class DatabaseQueryError(QueryError):
    """Error al ejecutar la consulta contra DynamoDB."""

    status_code = 502
    error_code = "DATABASE_ERROR"


# ── Serialización JSON segura para Decimal ────────────────────────────────────
def _decimal_serializer(obj: Any) -> Any:
    """Convierte `Decimal` de DynamoDB en `int` o `float` nativo de JSON."""
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    raise TypeError(f"Tipo no serializable a JSON: {type(obj).__name__}")


def _parse_limit(raw_limit: Any) -> int:
    """Valida y acota el parámetro `limit` entre 1 y `MAX_LIMIT` (500)."""
    if raw_limit is None or raw_limit == "":
        return DEFAULT_LIMIT
    try:
        parsed = int(raw_limit)
    except (ValueError, TypeError) as exc:
        raise ValidationError("El parámetro 'limit' debe ser un número entero.") from exc

    if parsed < 1 or parsed > MAX_LIMIT:
        raise ValidationError(f"El parámetro 'limit' debe estar entre 1 y {MAX_LIMIT}.")
    return parsed


# ── Capa de acceso a datos (DIP) ──────────────────────────────────────────────
class EventReadRepository(Protocol):
    """Interfaz de solo lectura (ISP) para consultar eventos históricos."""

    def get_by_id(self, event_id: str) -> dict[str, Any] | None:
        """Retorna un evento por `event_id` o `None` si no existe."""

    def query_history(
        self,
        building_id: str | None = None,
        event_type: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        trace_id: str | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> list[dict[str, Any]]:
        """Consulta eventos históricos aplicando los índices GSI y filtros opcionales."""


class DynamoEventReadRepository:
    """Implementación concreta de lectura contra DynamoDB y sus dos GSIs."""

    def __init__(self, table: Any) -> None:
        self._table = table

    def get_by_id(self, event_id: str) -> dict[str, Any] | None:
        """Obtiene un ítem directamente mediante `get_item` O(1)."""
        try:
            response = self._table.get_item(Key={"event_id": event_id})
            return response.get("Item")
        except (ClientError, BotoCoreError) as exc:
            raise DatabaseQueryError(f"Error consultando evento '{event_id}': {exc}") from exc

    @staticmethod
    def _build_timestamp_condition(start_time: str | None, end_time: str | None) -> Any | None:
        """Construye la condición sobre la sort key `timestamp` cuando hay rango temporal."""
        if start_time and end_time:
            return Key("timestamp").between(start_time, end_time)
        if start_time:
            return Key("timestamp").gte(start_time)
        if end_time:
            return Key("timestamp").lte(end_time)
        return None

    def query_history(
        self,
        building_id: str | None = None,
        event_type: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        trace_id: str | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> list[dict[str, Any]]:
        """Ejecuta Query por GSI (edificio o tipo de evento) o Scan acotado como respaldo."""
        filter_expr: Any | None = None
        if trace_id:
            filter_expr = Attr("trace_id").eq(trace_id)

        ts_cond = self._build_timestamp_condition(start_time, end_time)

        try:
            if building_id:
                key_cond = Key("building_id").eq(building_id)
                if ts_cond is not None:
                    key_cond = key_cond & ts_cond
                if event_type:
                    extra = Attr("event_type").eq(event_type)
                    filter_expr = extra if filter_expr is None else (filter_expr & extra)

                kwargs: dict[str, Any] = {
                    "IndexName": BUILDING_INDEX,
                    "KeyConditionExpression": key_cond,
                    "Limit": limit,
                    "ScanIndexForward": False,
                }
                if filter_expr is not None:
                    kwargs["FilterExpression"] = filter_expr
                return list(self._table.query(**kwargs).get("Items", []))

            if event_type:
                key_cond = Key("event_type").eq(event_type)
                if ts_cond is not None:
                    key_cond = key_cond & ts_cond

                kwargs = {
                    "IndexName": EVENT_TYPE_INDEX,
                    "KeyConditionExpression": key_cond,
                    "Limit": limit,
                    "ScanIndexForward": False,
                }
                if filter_expr is not None:
                    kwargs["FilterExpression"] = filter_expr
                return list(self._table.query(**kwargs).get("Items", []))

            # Respaldo: scan acotado si el cliente no especificó building_id ni event_type
            scan_kwargs: dict[str, Any] = {"Limit": limit}
            if start_time:
                extra = Attr("timestamp").gte(start_time)
                filter_expr = extra if filter_expr is None else (filter_expr & extra)
            if end_time:
                extra = Attr("timestamp").lte(end_time)
                filter_expr = extra if filter_expr is None else (filter_expr & extra)
            if filter_expr is not None:
                scan_kwargs["FilterExpression"] = filter_expr

            items = list(self._table.scan(**scan_kwargs).get("Items", []))
            items.sort(key=lambda it: str(it.get("timestamp", "")), reverse=True)
            return items[:limit]
        except (ClientError, BotoCoreError) as exc:
            raise DatabaseQueryError(f"Error consultando historial en DynamoDB: {exc}") from exc


# ── Capa de lógica de negocio ─────────────────────────────────────────────────
class QueryService:
    """Gestiona las consultas de lectura y aplica validaciones de entrada."""

    def __init__(self, repository: EventReadRepository) -> None:
        self._repository = repository

    def get_event_by_id(self, event_id: str) -> dict[str, Any]:
        """Valida `event_id` y devuelve el evento o lanza `NotFoundError`."""
        cleaned = (event_id or "").strip()
        if not cleaned:
            raise ValidationError("El parámetro 'id' del evento es obligatorio.")

        item = self._repository.get_by_id(cleaned)
        if item is None:
            raise NotFoundError(f"No se encontró ningún evento con event_id='{cleaned}'.")
        return item

    def get_history(self, params: dict[str, Any]) -> dict[str, Any]:
        """Valida los filtros de historial y devuelve los eventos junto con el conteo."""
        limit = _parse_limit(params.get("limit"))
        building_id = params.get("building_id") or None
        event_type = params.get("event_type") or None
        start_time = params.get("start_time") or None
        end_time = params.get("end_time") or None
        trace_id = params.get("trace_id") or None

        if start_time and end_time and start_time > end_time:
            raise ValidationError("'start_time' no puede ser mayor que 'end_time'.")

        items = self._repository.query_history(
            building_id=building_id,
            event_type=event_type,
            start_time=start_time,
            end_time=end_time,
            trace_id=trace_id,
            limit=limit,
        )
        return {
            "count": len(items),
            "limit": limit,
            "items": items,
        }


# ── Fábrica y controlador AWS Lambda ──────────────────────────────────────────
_cached_service: QueryService | None = None


def _get_service() -> QueryService:
    """Inicializa y cachea el servicio de consultas sobre DynamoDB."""
    global _cached_service
    if _cached_service is None:
        region = os.environ.get("AWS_REGION_NAME", "us-east-1")
        table_name = os.environ["DYNAMODB_TABLE"]
        dynamodb = boto3.resource("dynamodb", region_name=region)
        _cached_service = QueryService(DynamoEventReadRepository(dynamodb.Table(table_name)))
    return _cached_service


def reset_service_cache() -> None:
    """Reinicia el caché global del servicio para aislamiento en tests."""
    global _cached_service
    _cached_service = None


def _build_response(status_code: int, body: Any) -> dict[str, Any]:
    """Construye una respuesta HTTP v2 serializando `Decimal` a números JSON."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(body, default=_decimal_serializer),
    }


def lambda_handler(
    event: dict[str, Any],
    context: Any,
    service: QueryService | None = None,
) -> dict[str, Any]:
    """Controlador de entrada para API Gateway HTTP v2 (`GET /v1/events/{id}` y `GET /v1/history`)."""
    active_service = service or _get_service()
    path = (event.get("rawPath") or "").rstrip("/")
    path_params = event.get("pathParameters") or {}
    query_params = event.get("queryStringParameters") or {}

    try:
        if path.startswith("/v1/events/"):
            event_id = path_params.get("id") or path.split("/v1/events/", 1)[1]
            item = active_service.get_event_by_id(event_id)
            return _build_response(200, item)

        if path == "/v1/history":
            result = active_service.get_history(query_params)
            return _build_response(200, result)

        raise NotFoundError(f"Ruta no soportada: {path or '/'}")
    except QueryError as exc:
        logger.warning(json.dumps({
            "action": "query_error",
            "error_code": exc.error_code,
            "message": exc.message,
            "path": path,
        }))
        return _build_response(exc.status_code, {"error": exc.error_code, "message": exc.message})
    except Exception as exc:
        logger.exception("Error inesperado en query_handler: %s", exc)
        return _build_response(
            500,
            {"error": "INTERNAL_ERROR", "message": "Error interno al consultar eventos."},
        )
