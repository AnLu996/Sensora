"""Pruebas unitarias BDD/AAA para `ingest_handler` (POST /v1/events) usando `moto`."""
from __future__ import annotations

import json
from typing import Any

from botocore.exceptions import ClientError

from cloud.tests.helpers import load_lambda_module

ingest_mod = load_lambda_module("ingest_handler")


def _sample_sensor_reading(**overrides: Any) -> dict[str, Any]:
    """Construye un payload válido de `sensor_reading` para los tests."""
    payload: dict[str, Any] = {
        "event_id": "evt-001",
        "event_type": "sensor_reading",
        "building_id": "A",
        "room_id": "A-101",
        "sensor_id": "A-101-temperature",
        "metric": "temperature",
        "value": 24.5,
        "unit": "C",
        "fog_id": "fog-a",
        "mode": "fog-cloud",
    }
    payload.update(overrides)
    return payload


class TestIngestHandler:
    """Verifica validación de contrato, publicación en SQS y manejo de errores."""

    def test_should_enqueue_valid_sensor_reading_and_return_202(self, aws_mock_env: dict[str, Any]) -> None:
        """Verifica el camino feliz: recibe una lectura válida y la publica en SQS.

        Qué comprueba:
        - La Lambda responde 202 Accepted y devuelve `accepted=True`, `event_id` y `trace_id`.
        - Propaga la cabecera HTTP `X-Trace-Id` tanto en la respuesta como en el mensaje encolado.
        - El mensaje llega realmente a la cola SQS simulada con `MessageAttributes` (`event_type`, `building_id`).
        """
        # Arrange — prepara un evento válido de temperatura con cabecera de trazabilidad
        payload = _sample_sensor_reading()
        event = {"body": json.dumps(payload), "headers": {"X-Trace-Id": "trace-abc-123"}}

        # Act
        response = ingest_mod.lambda_handler(event, None)
        body = json.loads(response["body"])
        messages = aws_mock_env["sqs"].receive_message(
            QueueUrl=aws_mock_env["queue_url"],
            MessageAttributeNames=["All"],
        ).get("Messages", [])

        # Assert
        assert response["statusCode"] == 202
        assert response["headers"]["X-Trace-Id"] == "trace-abc-123"
        assert body["accepted"] is True
        assert body["event_id"] == "evt-001"
        assert body["trace_id"] == "trace-abc-123"
        assert len(messages) == 1
        enqueued = json.loads(messages[0]["Body"])
        assert enqueued["event_id"] == "evt-001"
        assert enqueued["trace_id"] == "trace-abc-123"
        assert messages[0]["MessageAttributes"]["event_type"]["StringValue"] == "sensor_reading"
        assert messages[0]["MessageAttributes"]["building_id"]["StringValue"] == "A"

    def test_should_accept_sensor_aggregate_and_failover_events(self, aws_mock_env: dict[str, Any]) -> None:
        """Verifica que el validador soporta múltiples tipos de evento del contrato `shared/`.

        Qué comprueba:
        - Acepta con 202 tanto un `sensor_aggregate` (resumen de 30s del Fog)
          como un `failover_event` (reasignación de edificio por el coordinador).
        """
        # Arrange — arma dos tipos de eventos distintos a sensor_reading
        aggregate_event = {
            "body": json.dumps({
                "event_id": "agg-001",
                "event_type": "sensor_aggregate",
                "building_id": "B",
                "fog_id": "fog-b",
                "sensor_count": 16,
                "aggregates": {"temperature": {"avg": 23.1, "max": 25.0, "min": 21.0, "count": 16}},
            })
        }
        failover_event = {
            "body": json.dumps({
                "event_id": "fo-001",
                "event_type": "failover_event",
                "failed_fog_id": "fog-a",
                "backup_fog_id": "fog-b",
                "affected_building_id": "A",
                "epoch": 2,
            })
        }

        # Act
        resp_agg = ingest_mod.lambda_handler(aggregate_event, None)
        resp_fo = ingest_mod.lambda_handler(failover_event, None)

        # Assert
        assert resp_agg["statusCode"] == 202
        assert resp_fo["statusCode"] == 202

    def test_should_return_400_when_body_is_empty_or_invalid_json(self, aws_mock_env: dict[str, Any]) -> None:
        """Verifica rechazo temprano (400) cuando el cuerpo HTTP está vacío o corrupto.

        Qué comprueba:
        - Cuerpo vacío (`""`), JSON mal formado (`"{malformed json"`) y un arreglo JSON (`"[1,2,3]"`)
          son rechazados con código HTTP 400 sin tocar SQS.
        """
        # Arrange — tres entradas malformadas típicas de clientes HTTP
        empty_event = {"body": ""}
        bad_json_event = {"body": "{malformed json"}
        list_event = {"body": "[1, 2, 3]"}

        # Act
        r_empty = ingest_mod.lambda_handler(empty_event, None)
        r_bad = ingest_mod.lambda_handler(bad_json_event, None)
        r_list = ingest_mod.lambda_handler(list_event, None)

        # Assert
        assert r_empty["statusCode"] == 400
        assert r_bad["statusCode"] == 400
        assert r_list["statusCode"] == 400

    def test_should_return_400_when_event_type_or_required_fields_are_invalid(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica la validación de esquema y tipos de datos del evento.

        Qué comprueba:
        - Rechaza con 400 un `event_type` desconocido, un `sensor_reading` incompleto,
          un `mode` fuera de (`fog-cloud`, `cloud-only`) y un booleano enviado como valor numérico.
        """
        # Arrange — payloads con distintos errores de contrato de negocio
        unknown_type = {"body": json.dumps({"event_id": "e1", "event_type": "unknown_type"})}
        missing_fields = {"body": json.dumps({"event_id": "e2", "event_type": "sensor_reading"})}
        invalid_mode = {"body": json.dumps(_sample_sensor_reading(mode="hybrid-invalid"))}
        bool_value = {"body": json.dumps(_sample_sensor_reading(value=True))}

        # Act & Assert
        assert ingest_mod.lambda_handler(unknown_type, None)["statusCode"] == 400
        assert ingest_mod.lambda_handler(missing_fields, None)["statusCode"] == 400
        assert ingest_mod.lambda_handler(invalid_mode, None)["statusCode"] == 400
        assert ingest_mod.lambda_handler(bool_value, None)["statusCode"] == 400

    def test_should_return_502_when_sqs_publish_fails(self, aws_mock_env: dict[str, Any]) -> None:
        """Verifica resiliencia y manejo de errores cuando AWS SQS no está disponible.

        Qué comprueba:
        - Inyecta un cliente SQS falso que lanza `ClientError (ServiceUnavailable)`.
        - Confirma que la Lambda encapsula el error y responde 502 con `error='QUEUE_PUBLISH_ERROR'`.
        """
        # Arrange — inyecta un publicador que simula error de AWS SQS
        class FailingSqsClient:
            def send_message(self, **kwargs: Any) -> dict[str, Any]:
                raise ClientError(
                    {"Error": {"Code": "ServiceUnavailable", "Message": "SQS down"}},
                    "SendMessage",
                )

        service = ingest_mod.IngestService(
            ingest_mod.SqsEventPublisher(FailingSqsClient(), "https://sqs.us-east-1.amazonaws.com/000/q")
        )
        event = {"body": json.dumps(_sample_sensor_reading())}

        # Act
        response = ingest_mod.lambda_handler(event, None, service=service)
        body = json.loads(response["body"])

        # Assert
        assert response["statusCode"] == 502
        assert body["error"] == "QUEUE_PUBLISH_ERROR"
