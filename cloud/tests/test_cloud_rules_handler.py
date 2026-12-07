"""Pruebas unitarias BDD/AAA para `cloud_rules_handler` (POST /v1/decisions) con `moto`."""
from __future__ import annotations

import json
from typing import Any

from botocore.exceptions import ClientError

from cloud.tests.helpers import load_lambda_module

rules_mod = load_lambda_module("cloud_rules_handler")


class TestCloudRulesHandler:
    """Verifica las 4 reglas equivalentes a Fog, histéresis, persistencia y casos borde."""

    def test_should_trigger_ventilation_on_high_co2_and_off_on_low_co2(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica la regla de CO₂ con banda muerta de histéresis (evita oscilaciones).

        Qué comprueba:
        - CO₂ = 1150 ppm (> 1000) → enciende `ventilation` (`action="on"`, `triggered=True`).
        - CO₂ = 900 ppm (entre 800 y 1000) → no emite decisión (`decision=None`, zona de histéresis).
        - CO₂ = 650 ppm (< 800) → apaga `ventilation` (`action="off"`, `triggered=False`).
        """
        # Arrange — tres lecturas de CO2 cubriendo umbral alto, banda muerta y umbral bajo
        high_event = {
            "body": json.dumps({
                "building_id": "A",
                "room_id": "A-101",
                "metric": "co2",
                "value": 1150.0,
            })
        }
        deadband_event = {
            "body": json.dumps({
                "building_id": "A",
                "room_id": "A-101",
                "metric": "co2",
                "value": 900.0,
            })
        }
        low_event = {
            "body": json.dumps({
                "building_id": "A",
                "room_id": "A-101",
                "metric": "co2",
                "value": 650.0,
            })
        }

        # Act
        high_body = json.loads(rules_mod.lambda_handler(high_event, None)["body"])
        dead_body = json.loads(rules_mod.lambda_handler(deadband_event, None)["body"])
        low_body = json.loads(rules_mod.lambda_handler(low_event, None)["body"])

        # Assert
        assert high_body["decision"]["actuator"] == "ventilation"
        assert high_body["decision"]["action"] == "on"
        assert high_body["decision"]["triggered"] is True
        assert dead_body["decision"] is None
        assert low_body["decision"]["actuator"] == "ventilation"
        assert low_body["decision"]["action"] == "off"
        assert low_body["decision"]["triggered"] is False

    def test_should_trigger_ac_on_high_temperature(self, aws_mock_env: dict[str, Any]) -> None:
        """Verifica la regla térmica: temperatura > 28 °C activa el aire acondicionado.

        Qué comprueba:
        - Envía 29.4 °C en `B-201` y confirma HTTP 200 con comando `actuator="ac"`, `action="on"`.
        """
        # Arrange — lectura de temperatura por encima del umbral de 28 °C
        event = {
            "body": json.dumps({
                "building_id": "B",
                "room_id": "B-201",
                "metric": "temperature",
                "value": 29.4,
            })
        }

        # Act
        response = rules_mod.lambda_handler(event, None)
        body = json.loads(response["body"])

        # Assert
        assert response["statusCode"] == 200
        assert body["decision"]["actuator"] == "ac"
        assert body["decision"]["action"] == "on"
        assert body["decision"]["triggered"] is True

    def test_should_turn_off_lighting_for_empty_room_with_high_energy_and_alert_on_timeout(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica las reglas de desperdicio energético, timeout de sensor y persistencia en DynamoDB.

        Qué comprueba:
        - Aula vacía (`occupancy=0`) con `energy=185.5 W` (> 100 W) dispara `empty_room_energy_waste` (apagar luz).
        - `seconds_since_last_reading=12.0` (>= 10 s) dispara `sensor_timeout_alert`.
        - Con `persist=True`, ambas decisiones quedan guardadas en DynamoDB (`persisted == 2`).
        """
        # Arrange — estado combinado de aula vacía gastando energía + sensor sin responder hace 12 s
        event = {
            "body": json.dumps({
                "building_id": "C",
                "room_id": "C-301",
                "occupancy": 0,
                "energy": 185.5,
                "seconds_since_last_reading": 12.0,
                "persist": True,
            })
        }

        # Act
        response = rules_mod.lambda_handler(event, None)
        body = json.loads(response["body"])
        stored_items = aws_mock_env["table"].scan().get("Items", [])

        # Assert
        assert response["statusCode"] == 200
        assert len(body["decisions"]) == 2
        rule_names = {d["rule_name"] for d in body["decisions"]}
        assert rule_names == {"empty_room_energy_waste", "sensor_timeout_alert"}
        assert body["persisted"] == 2
        assert len(stored_items) == 2

    def test_should_return_400_on_invalid_payload_or_missing_room(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica rechazo con HTTP 400 ante datos incompletos o tipos inválidos.

        Qué comprueba:
        - Falta de `room_id`, JSON mal formado y valor booleano en métrica numérica devuelven 400.
        """
        # Arrange — tres payloads inválidos
        missing_room = {"body": json.dumps({"building_id": "A", "metric": "co2", "value": 1200})}
        invalid_json = {"body": "not-json"}
        bool_metric = {
            "body": json.dumps({"building_id": "A", "room_id": "A-101", "metric": "co2", "value": True})
        }

        # Act & Assert
        assert rules_mod.lambda_handler(missing_room, None)["statusCode"] == 400
        assert rules_mod.lambda_handler(invalid_json, None)["statusCode"] == 400
        assert rules_mod.lambda_handler(bool_metric, None)["statusCode"] == 400

    def test_should_return_502_when_decision_persistence_fails(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica manejo controlado de errores (HTTP 502) si falla la escritura en DynamoDB.

        Qué comprueba:
        - Inyecta una tabla que lanza `ClientError` al guardar con `persist=True` y verifica `statusCode == 502`.
        """
        # Arrange — repositorio simulado que falla al guardar la decisión
        class FailingTable:
            def put_item(self, **kwargs: Any) -> None:
                raise ClientError({"Error": {"Code": "InternalServerError", "Message": "DDB error"}}, "PutItem")

        service = rules_mod.CloudRulesService(
            rules_mod.CloudRulesEngine(),
            repository=rules_mod.DynamoDecisionRepository(FailingTable()),
        )
        event = {
            "body": json.dumps({
                "building_id": "A",
                "room_id": "A-101",
                "metric": "temperature",
                "value": 31.0,
                "persist": True,
            })
        }

        # Act
        response = rules_mod.lambda_handler(event, None, service=service)

        # Assert
        assert response["statusCode"] == 502
