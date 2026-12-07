"""Lambda `process_handler` — Consumidor de lotes SQS hacia DynamoDB.

Procesa hasta 10 mensajes por invocación provenientes de la cola `campuspulse-events`,
convierte números flotantes a `Decimal` (requisito estricto de DynamoDB), asigna
atributos de índices GSI y TTL de 7 días, y persiste cada evento de manera idempotente
usando `ConditionExpression: attribute_not_exists(event_id)`.

Devuelve `batchItemFailures` (`ReportBatchItemFailures`) para reintentar únicamente
los mensajes fallidos y derivarlos a la DLQ tras 3 intentos fallidos.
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

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

TTL_DAYS = int(os.environ.get("DYNAMODB_TTL_DAYS", "7"))
SECONDS_PER_DAY = 86400
ALERT_COOLDOWN_SECONDS = int(os.environ.get("ALERT_COOLDOWN_SECONDS", "600"))
# Avisos y archivo son secundarios: tiempos cortos para no agotar los 15 s de la Lambda.
_SINK_CONFIG = Config(connect_timeout=2, read_timeout=3, retries={"max_attempts": 1})


# ── Excepciones de dominio ────────────────────────────────────────────────────
class RecordProcessingError(Exception):
    """Error base para el procesamiento individual de un registro SQS."""


class MalformedRecordError(RecordProcessingError):
    """El cuerpo del registro SQS no es JSON válido o carece de claves requeridas."""


class DuplicateEventError(RecordProcessingError):
    """El evento ya existe en DynamoDB (conflicto esperado por idempotencia)."""


class PersistenceError(RecordProcessingError):
    """Error transitorio o de permisos al escribir en DynamoDB."""


# ── Utilidades de normalización para DynamoDB ─────────────────────────────────
def convert_floats_to_decimal(obj: Any) -> Any:
    """Convierte recursivamente `float` en `Decimal` compatible con Amazon DynamoDB.

    Rechaza explícitamente valores `NaN` o `Infinity` para evitar escrituras corruptas.
    """
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise MalformedRecordError("Los valores numéricos no pueden ser NaN ni Infinity.")
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: convert_floats_to_decimal(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [convert_floats_to_decimal(item) for item in obj]
    return obj


def normalize_event_item(raw_body: str, ttl_days: int = TTL_DAYS, now_epoch: int | None = None) -> dict[str, Any]:
    """Parsea el mensaje SQS y lo transforma en un ítem listo para DynamoDB y sus GSIs.

    Asegura que existan `event_id` (PK), `timestamp` (SK de GSIs), `event_type` (PK de GSI),
    `building_id` (PK de GSI) y `ttl` (expiración automática).
    """
    try:
        parsed = json.loads(raw_body)
    except (json.JSONDecodeError, TypeError) as exc:
        raise MalformedRecordError(f"Cuerpo SQS no es JSON válido: {exc}") from exc

    if not isinstance(parsed, dict):
        raise MalformedRecordError("El registro SQS debe deserializar en un objeto JSON.")

    event_id = parsed.get("event_id")
    event_type = parsed.get("event_type")
    if not isinstance(event_id, str) or not event_id.strip():
        raise MalformedRecordError("Falta 'event_id' válido en el mensaje SQS.")
    if not isinstance(event_type, str) or not event_type.strip():
        raise MalformedRecordError("Falta 'event_type' válido en el mensaje SQS.")

    current_ts = now_epoch if now_epoch is not None else int(time.time())
    item = dict(parsed)
    item["event_id"] = event_id.strip()
    item["event_type"] = event_type.strip()
    item.setdefault("timestamp", datetime.now(timezone.utc).isoformat())
    # Garantiza la clave de partición del GSI `building_id-timestamp-index`
    if not item.get("building_id"):
        item["building_id"] = str(item.get("affected_building_id") or "campus")
    item["ttl"] = current_ts + (ttl_days * SECONDS_PER_DAY)
    item["processed_at"] = datetime.now(timezone.utc).isoformat()

    return convert_floats_to_decimal(item)


# ── Capa de acceso a datos (DIP) ──────────────────────────────────────────────
class EventRepository(Protocol):
    """Interfaz abstracta para persistir eventos con semántica idempotente."""

    def save_idempotent(self, item: dict[str, Any]) -> None:
        """Inserta el ítem solo si `event_id` no existe; lanza `DuplicateEventError` si ya existe."""


class DynamoEventRepository:
    """Repositorio concreto sobre una tabla DynamoDB con `ConditionExpression`."""

    def __init__(self, table: Any) -> None:
        self._table = table

    def save_idempotent(self, item: dict[str, Any]) -> None:
        """Ejecuta `put_item` condicional para garantizar escritura idempotente."""
        try:
            self._table.put_item(
                Item=item,
                ConditionExpression=Attr("event_id").not_exists(),
            )
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            if error_code == "ConditionalCheckFailedException":
                raise DuplicateEventError(f"Evento duplicado ignorado: {item['event_id']}") from exc
            raise PersistenceError(f"Error de DynamoDB ({error_code}): {exc}") from exc
        except BotoCoreError as exc:
            raise PersistenceError(f"Error de conexión con DynamoDB: {exc}") from exc


# ── Salidas secundarias: avisos (SNS) y archivo histórico (S3) ────────────────
class SnsAlertNotifier:
    """Publica en SNS las anomalías nuevas, sin repetir aula y regla durante el enfriamiento."""

    def __init__(self, client: Any, topic_arn: str, cooldown_seconds: int = ALERT_COOLDOWN_SECONDS) -> None:
        self._client = client
        self._topic_arn = topic_arn
        self._cooldown = cooldown_seconds
        self._last_sent: dict[tuple[str, str, str], float] = {}

    def handle(self, items: list[dict[str, Any]]) -> None:
        for item in items:
            if item.get("event_type") != "anomaly_detected":
                continue
            key = tuple(str(item.get(k, "")) for k in ("building_id", "room_id", "rule_name"))
            now = time.monotonic()
            if key in self._last_sent and now - self._last_sent[key] < self._cooldown:
                continue
            building, room, rule = key
            self._client.publish(
                TopicArn=self._topic_arn,
                Subject=f"CampusPulse: {rule} en {room}"[:100],
                Message=(
                    f"Edificio {building}, aula {room}\n"
                    f"Regla: {rule}\n"
                    f"{item.get('metric')}: {item.get('value')} (umbral {item.get('threshold')})\n"
                    f"Hora (UTC): {item.get('timestamp')}\n"
                    f"event_id: {item.get('event_id')}"
                ),
            )
            self._last_sent[key] = now


class S3EventArchiver:
    """Guarda cada lote nuevo como un objeto JSON Lines particionado por fecha."""

    def __init__(self, client: Any, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    def handle(self, items: list[dict[str, Any]]) -> None:
        if not items:
            return
        day = datetime.now(timezone.utc).strftime("%Y/%m/%d")
        body = "".join(json.dumps(item, default=float) + "\n" for item in items)
        self._client.put_object(
            Bucket=self._bucket,
            Key=f"events/{day}/{items[0]['event_id']}.jsonl",
            Body=body.encode(),
            ContentType="application/x-ndjson",
        )


# ── Capa de lógica de negocio ─────────────────────────────────────────────────
class ProcessBatchService:
    """Procesa un lote de registros SQS aislando fallos individuales."""

    def __init__(self, repository: EventRepository, ttl_days: int = TTL_DAYS, sinks: tuple = ()) -> None:
        self._repository = repository
        self._sinks = sinks
        self._ttl_days = ttl_days

    def process_records(self, records: list[dict[str, Any]]) -> dict[str, list[dict[str, str]]]:
        """Itera los registros del lote y retorna `batchItemFailures` solo para errores reales."""
        failures: list[dict[str, str]] = []
        saved: list[dict[str, Any]] = []
        duplicates = 0

        for record in records:
            message_id = str(record.get("messageId", "unknown"))
            try:
                item = normalize_event_item(record.get("body", ""), ttl_days=self._ttl_days)
                self._repository.save_idempotent(item)
                saved.append(item)
            except DuplicateEventError as exc:
                # Duplicado es un resultado exitoso bajo idempotencia: NO reintentar
                duplicates += 1
                logger.info(json.dumps({"action": "duplicate_skipped", "message_id": message_id, "detail": str(exc)}))
            except RecordProcessingError as exc:
                logger.error(json.dumps({
                    "action": "record_failed",
                    "message_id": message_id,
                    "error_type": type(exc).__name__,
                    "detail": str(exc),
                }))
                failures.append({"itemIdentifier": message_id})
            except Exception as exc:
                logger.exception("Error inesperado procesando mensaje %s: %s", message_id, exc)
                failures.append({"itemIdentifier": message_id})

        # El evento ya está en DynamoDB: un fallo aquí se registra, pero no se reintenta.
        for sink in self._sinks:
            try:
                sink.handle(saved)
            except Exception as exc:
                logger.error(json.dumps({"action": "sink_failed", "sink": type(sink).__name__, "detail": str(exc)}))

        logger.info(json.dumps({
            "action": "batch_processed",
            "total": len(records),
            "persisted": len(saved),
            "duplicates": duplicates,
            "failed": len(failures),
        }))
        return {"batchItemFailures": failures}


# ── Fábrica y controlador AWS Lambda ──────────────────────────────────────────
_cached_service: ProcessBatchService | None = None


def _get_service() -> ProcessBatchService:
    """Inicializa y cachea el servicio de procesamiento conectado a DynamoDB."""
    global _cached_service
    if _cached_service is None:
        region = os.environ.get("AWS_REGION_NAME", "us-east-1")
        table_name = os.environ["DYNAMODB_TABLE"]
        dynamodb = boto3.resource("dynamodb", region_name=region)
        table = dynamodb.Table(table_name)
        sinks: list[Any] = []
        if os.environ.get("SNS_TOPIC_ARN"):
            client = boto3.client("sns", region_name=region, config=_SINK_CONFIG)
            sinks.append(SnsAlertNotifier(client, os.environ["SNS_TOPIC_ARN"]))
        if os.environ.get("ARCHIVE_BUCKET"):
            client = boto3.client("s3", region_name=region, config=_SINK_CONFIG)
            sinks.append(S3EventArchiver(client, os.environ["ARCHIVE_BUCKET"]))
        _cached_service = ProcessBatchService(
            DynamoEventRepository(table), ttl_days=TTL_DAYS, sinks=tuple(sinks)
        )
    return _cached_service


def reset_service_cache() -> None:
    """Reinicia el caché global del servicio para pruebas unitarias aisladas."""
    global _cached_service
    _cached_service = None


def lambda_handler(
    event: dict[str, Any],
    context: Any,
    service: ProcessBatchService | None = None,
) -> dict[str, list[dict[str, str]]]:
    """Controlador AWS Lambda disparado por SQS (`batch_size=10`).

    Delega el procesamiento de `event['Records']` a `ProcessBatchService` y retorna
    la estructura `{"batchItemFailures": [...]}` esperada por AWS Lambda + SQS.
    """
    active_service = service or _get_service()
    records = event.get("Records") or []
    return active_service.process_records(records)
