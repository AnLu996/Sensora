"""Pruebas unitarias BDD/AAA para `query_handler` (GET /v1/events/{id} y /v1/history) con `moto`."""
from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from botocore.exceptions import ClientError

from cloud.tests.helpers import load_lambda_module

query_mod = load_lambda_module("query_handler")


def _seed_events(table: Any) -> None:
    """Inserta eventos de prueba en la tabla DynamoDB simulada."""
    items = [
        {
            "event_id": "evt-a-1",
            "event_type": "sensor_reading",
            "building_id": "A",
            "timestamp": "2026-12-06T08:00:00+00:00",
            "trace_id": "trace-1",
            "value": Decimal("24.5"),
        },
        {
            "event_id": "evt-a-2",
            "event_type": "anomaly_detected",
            "building_id": "A",
            "timestamp": "2026-12-06T08:05:00+00:00",
            "trace_id": "trace-2",
            "value": Decimal("30.2"),
        },
        {
            "event_id": "evt-b-1",
            "event_type": "anomaly_detected",
            "building_id": "B",
            "timestamp": "2026-12-06T08:10:00+00:00",
            "trace_id": "trace-2",
            "value": Decimal("1250"),
        },
    ]
    for item in items:
        table.put_item(Item=item)


class TestQueryHandler:
    """Verifica consultas por clave primaria, índices GSI, filtros temporales y validaciones."""

    def test_should_return_event_by_id_with_native_json_numbers(self, aws_mock_env: dict[str, Any]) -> None:
        """Verifica `GET /v1/events/{id}` por clave primaria O(1) y conversión limpia de Decimal.

        Qué comprueba:
        - Recupera `evt-a-1` con HTTP 200.
        - El campo `value` llega como número JSON real (`float: 24.5`), no como string ni Decimal.
        """
        # Arrange — siembra 3 eventos en DynamoDB simulada y solicita evt-a-1
        _seed_events(aws_mock_env["table"])
        event = {"rawPath": "/v1/events/evt-a-1", "pathParameters": {"id": "evt-a-1"}}

        # Act
        response = query_mod.lambda_handler(event, None)
        body = json.loads(response["body"])

        # Assert
        assert response["statusCode"] == 200
        assert body["event_id"] == "evt-a-1"
        assert body["value"] == 24.5
        assert isinstance(body["value"], float)

    def test_should_return_404_when_event_id_does_not_exist(self, aws_mock_env: dict[str, Any]) -> None:
        """Verifica que buscar un `event_id` inexistente retorna HTTP 404 Not Found.

        Qué comprueba:
        - Consulta `GET /v1/events/non-existent` sobre tabla vacía y confirma `statusCode == 404`.
        """
        # Arrange — petición de un ID que no existe en la tabla
        event = {"rawPath": "/v1/events/non-existent", "pathParameters": {"id": "non-existent"}}

        # Act
        response = query_mod.lambda_handler(event, None)

        # Assert
        assert response["statusCode"] == 404

    def test_should_query_history_by_building_id_sorted_descending(self, aws_mock_env: dict[str, Any]) -> None:
        """Verifica consulta usando el GSI `building_id-timestamp-index` ordenada del más reciente al más antiguo.

        Qué comprueba:
        - Filtra solo eventos del edificio `"A"` (`count == 2`).
        - Devuelve primero `evt-a-2` (08:05) y luego `evt-a-1` (08:00) gracias a `ScanIndexForward=False`.
        """
        # Arrange — siembra eventos de edificios A y B y consulta solo edificio A
        _seed_events(aws_mock_env["table"])
        event = {"rawPath": "/v1/history", "queryStringParameters": {"building_id": "A"}}

        # Act
        response = query_mod.lambda_handler(event, None)
        body = json.loads(response["body"])

        # Assert
        assert response["statusCode"] == 200
        assert body["count"] == 2
        assert [it["event_id"] for it in body["items"]] == ["evt-a-2", "evt-a-1"]

    def test_should_query_history_by_event_type_and_time_range(self, aws_mock_env: dict[str, Any]) -> None:
        """Verifica consulta por el segundo GSI `event_type-timestamp-index` con ventana temporal.

        Qué comprueba:
        - Filtra `event_type=anomaly_detected` entre `08:06` y `08:15`.
        - Excluye la anomalía de las `08:05` y devuelve únicamente `evt-b-1` (`08:10`, valor entero `1250`).
        """
        # Arrange — consulta anomalías acotadas por start_time y end_time
        _seed_events(aws_mock_env["table"])
        event = {
            "rawPath": "/v1/history",
            "queryStringParameters": {
                "event_type": "anomaly_detected",
                "start_time": "2026-12-06T08:06:00+00:00",
                "end_time": "2026-12-06T08:15:00+00:00",
            },
        }

        # Act
        response = query_mod.lambda_handler(event, None)
        body = json.loads(response["body"])

        # Assert
        assert response["statusCode"] == 200
        assert body["count"] == 1
        assert body["items"][0]["event_id"] == "evt-b-1"
        assert body["items"][0]["value"] == 1250

    def test_should_filter_history_by_trace_id_using_scan_fallback(self, aws_mock_env: dict[str, Any]) -> None:
        """Verifica la búsqueda distribuida por `trace_id` cuando no se indica edificio ni tipo.

        Qué comprueba:
        - Usa el respaldo de `scan` con `FilterExpression` sobre `trace_id="trace-2"`.
        - Recupera exactamente los 2 eventos que comparten esa traza (`evt-a-2` y `evt-b-1`).
        """
        # Arrange — consulta sin claves GSI, filtrando únicamente por trace_id
        _seed_events(aws_mock_env["table"])
        event = {"rawPath": "/v1/history", "queryStringParameters": {"trace_id": "trace-2"}}

        # Act
        response = query_mod.lambda_handler(event, None)
        body = json.loads(response["body"])

        # Assert
        assert response["statusCode"] == 200
        assert body["count"] == 2
        assert all(it["trace_id"] == "trace-2" for it in body["items"])

    def test_should_return_400_for_invalid_limit_or_inverted_time_range(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica validaciones de parámetros de query string en `GET /v1/history`.

        Qué comprueba:
        - Rechaza con 400 límites fuera de rango (`0`, `999`), límite no numérico (`"abc"`)
          y rangos temporales invertidos (`start_time > end_time`).
        """
        # Arrange — cuatro combinaciones de query params inválidos
        bad_limit_zero = {"rawPath": "/v1/history", "queryStringParameters": {"limit": "0"}}
        bad_limit_high = {"rawPath": "/v1/history", "queryStringParameters": {"limit": "999"}}
        bad_limit_text = {"rawPath": "/v1/history", "queryStringParameters": {"limit": "abc"}}
        inverted_dates = {
            "rawPath": "/v1/history",
            "queryStringParameters": {
                "start_time": "2026-12-06T10:00:00+00:00",
                "end_time": "2026-12-06T08:00:00+00:00",
            },
        }

        # Act & Assert
        assert query_mod.lambda_handler(bad_limit_zero, None)["statusCode"] == 400
        assert query_mod.lambda_handler(bad_limit_high, None)["statusCode"] == 400
        assert query_mod.lambda_handler(bad_limit_text, None)["statusCode"] == 400
        assert query_mod.lambda_handler(inverted_dates, None)["statusCode"] == 400

    def test_should_return_404_for_unknown_route_and_502_on_database_error(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica manejo de rutas inexistentes (404) y caídas de DynamoDB (502).

        Qué comprueba:
        - Una ruta no definida (`/v1/unknown`) responde 404.
        - Un `ClientError` inyectado en DynamoDB responde 502 (`DATABASE_ERROR`).
        """
        # Arrange — tabla simulada que falla en get_item
        class FailingTable:
            def get_item(self, **kwargs: Any) -> dict[str, Any]:
                raise ClientError({"Error": {"Code": "InternalServerError", "Message": "DDB down"}}, "GetItem")

        failing_service = query_mod.QueryService(query_mod.DynamoEventReadRepository(FailingTable()))

        # Act
        unknown_resp = query_mod.lambda_handler({"rawPath": "/v1/unknown"}, None)
        ddb_err_resp = query_mod.lambda_handler(
            {"rawPath": "/v1/events/evt-1", "pathParameters": {"id": "evt-1"}},
            None,
            service=failing_service,
        )

        # Assert
        assert unknown_resp["statusCode"] == 404
        assert ddb_err_resp["statusCode"] == 502
