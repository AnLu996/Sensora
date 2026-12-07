"""Pruebas unitarias BDD/AAA para `process_handler` (SQS -> DynamoDB) usando `moto`."""
from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from botocore.exceptions import ClientError

from cloud.tests.helpers import load_lambda_module

process_mod = load_lambda_module("process_handler")


def _sqs_record(message_id: str, body: dict[str, Any] | str) -> dict[str, str]:
    """Construye un registro de evento SQS tal como lo entrega AWS Lambda."""
    return {
        "messageId": message_id,
        "body": body if isinstance(body, str) else json.dumps(body),
    }


class TestProcessHandler:
    """Verifica persistencia en DynamoDB, conversión Decimal, idempotencia y fallos parciales."""

    def test_should_persist_valid_batch_with_decimal_conversion_and_ttl(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica que un lote válido de SQS se guarda en DynamoDB convirtiendo floats a Decimal.

        Qué comprueba:
        - Procesa 2 mensajes (incluyendo floats anidados en `aggregates`) y devuelve `batchItemFailures=[]`.
        - Confirma que DynamoDB guarda `value` y `aggregates.co2.avg` como `Decimal` y agrega `ttl` (7 días).
        """
        # Arrange — lote SQS con un sensor_reading y un sensor_aggregate con floats anidados
        event = {
            "Records": [
                _sqs_record("msg-1", {
                    "event_id": "evt-100",
                    "event_type": "sensor_reading",
                    "building_id": "A",
                    "room_id": "A-101",
                    "metric": "temperature",
                    "value": 27.85,
                    "timestamp": "2026-12-06T08:00:00+00:00",
                }),
                _sqs_record("msg-2", {
                    "event_id": "evt-101",
                    "event_type": "sensor_aggregate",
                    "building_id": "B",
                    "aggregates": {"co2": {"avg": 812.5, "max": 950.25}},
                    "timestamp": "2026-12-06T08:00:30+00:00",
                }),
            ]
        }

        # Act
        result = process_mod.lambda_handler(event, None)
        item_1 = aws_mock_env["table"].get_item(Key={"event_id": "evt-100"}).get("Item")
        item_2 = aws_mock_env["table"].get_item(Key={"event_id": "evt-101"}).get("Item")

        # Assert
        assert result == {"batchItemFailures": []}
        assert item_1 is not None
        assert item_1["value"] == Decimal("27.85")
        assert isinstance(item_1["ttl"], Decimal)
        assert item_2 is not None
        assert item_2["aggregates"]["co2"]["avg"] == Decimal("812.5")

    def test_should_skip_duplicate_event_id_idempotently(self, aws_mock_env: dict[str, Any]) -> None:
        """Verifica la idempotencia: un `event_id` repetido NO sobrescribe datos ni genera error.

        Qué comprueba:
        - Envía dos veces el mismo `event_id` (el segundo con otro valor `99.9`).
        - Confirma que la segunda ejecución responde `batchItemFailures=[]` (no manda a DLQ)
          y mantiene intacto el valor original (`22.0`) gracias a `attribute_not_exists(event_id)`.
        """
        # Arrange — mismo event_id enviado en dos invocaciones sucesivas
        payload = {
            "event_id": "evt-dup-1",
            "event_type": "sensor_reading",
            "building_id": "A",
            "value": 22.0,
        }
        first_event = {"Records": [_sqs_record("msg-first", payload)]}
        duplicate_event = {"Records": [_sqs_record("msg-dup", {**payload, "value": 99.9})]}

        # Act
        first_result = process_mod.lambda_handler(first_event, None)
        second_result = process_mod.lambda_handler(duplicate_event, None)
        stored = aws_mock_env["table"].get_item(Key={"event_id": "evt-dup-1"})["Item"]

        # Assert — no reporta fallo y conserva el valor original sin sobrescribir
        assert first_result == {"batchItemFailures": []}
        assert second_result == {"batchItemFailures": []}
        assert stored["value"] == Decimal("22.0")

    def test_should_report_only_malformed_records_in_batch_item_failures(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica `ReportBatchItemFailures` (fallo parcial de lote) para proteger mensajes buenos.

        Qué comprueba:
        - En un lote con 1 mensaje válido y 2 corruptos (JSON inválido y sin `event_id`),
          persiste el mensaje válido en DynamoDB y reporta SOLO los 2 `messageId` fallidos
          para que SQS reintente únicamente esos (y los envíe a la DLQ tras 3 intentos).
        """
        # Arrange — lote mixto: 1 válido + 2 inválidos
        event = {
            "Records": [
                _sqs_record("msg-ok", {
                    "event_id": "evt-ok-1",
                    "event_type": "fog_heartbeat",
                    "building_id": "C",
                    "epoch": 1,
                }),
                _sqs_record("msg-bad-json", "{invalid"),
                _sqs_record("msg-no-id", {"event_type": "sensor_reading", "value": 10.0}),
            ]
        }

        # Act
        result = process_mod.lambda_handler(event, None)
        stored_ok = aws_mock_env["table"].get_item(Key={"event_id": "evt-ok-1"}).get("Item")

        # Assert
        assert stored_ok is not None
        assert result == {
            "batchItemFailures": [
                {"itemIdentifier": "msg-bad-json"},
                {"itemIdentifier": "msg-no-id"},
            ]
        }

    def test_should_assign_fallback_building_id_for_campus_and_failover_events(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica que eventos sin `building_id` igual puedan indexarse en el GSI de edificios.

        Qué comprueba:
        - Un `failover_event` usa su `affected_building_id` (`"B"`) como `building_id`.
        - Un `trace_span` global asigna `"campus"` como `building_id` por defecto.
        """
        # Arrange — eventos que en su esquema original no traen clave building_id
        event = {
            "Records": [
                _sqs_record("msg-fo", {
                    "event_id": "evt-fo-1",
                    "event_type": "failover_event",
                    "affected_building_id": "B",
                    "epoch": 3,
                }),
                _sqs_record("msg-span", {
                    "event_id": "evt-span-1",
                    "event_type": "trace_span",
                    "span_name": "ingest",
                    "duration_ms": 12.4,
                }),
            ]
        }

        # Act
        result = process_mod.lambda_handler(event, None)
        fo_item = aws_mock_env["table"].get_item(Key={"event_id": "evt-fo-1"})["Item"]
        span_item = aws_mock_env["table"].get_item(Key={"event_id": "evt-span-1"})["Item"]

        # Assert
        assert result == {"batchItemFailures": []}
        assert fo_item["building_id"] == "B"
        assert span_item["building_id"] == "campus"

    def test_should_handle_empty_records_and_forced_dynamodb_failure(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica casos borde: lote vacío y error forzado de throttling en DynamoDB.

        Qué comprueba:
        - Un evento con `Records=[]` responde `batchItemFailures=[]` sin error.
        - Si DynamoDB lanza `ProvisionedThroughputExceededException`, el `messageId` se marca
          en `batchItemFailures` para reintento automático de SQS.
        """
        # Arrange — mock de tabla que simula throttling de DynamoDB
        class FailingTable:
            def put_item(self, **kwargs: Any) -> None:
                raise ClientError(
                    {"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "Throttled"}},
                    "PutItem",
                )

        failing_service = process_mod.ProcessBatchService(
            process_mod.DynamoEventRepository(FailingTable())
        )
        event = {"Records": [_sqs_record("msg-throttled", {"event_id": "e-t", "event_type": "sensor_reading"})]}

        # Act
        empty_res = process_mod.lambda_handler({"Records": []}, None)
        fail_res = process_mod.lambda_handler(event, None, service=failing_service)

        # Assert
        assert empty_res == {"batchItemFailures": []}
        assert fail_res == {"batchItemFailures": [{"itemIdentifier": "msg-throttled"}]}
