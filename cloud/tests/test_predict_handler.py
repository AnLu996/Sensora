"""Pruebas unitarias BDD/AAA para `predict_handler` (POST /v1/predictions) con `moto`."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from botocore.exceptions import ClientError

from cloud.tests.helpers import load_lambda_module

predict_mod = load_lambda_module("predict_handler")


def _full_features() -> dict[str, float]:
    """Retorna un conjunto completo y realista de features de edificio."""
    return {
        "temperature": 25.2,
        "co2": 820.0,
        "occupancy": 64.0,
        "energy_w": 1650.0,
        "energy_lag_1": 1620.0,
        "energy_lag_2": 1590.0,
        "hour_sin": 0.5,
        "hour_cos": -0.866,
        "is_weekend": 0,
        "ac_active_ratio": 0.5,
        "ventilation_active_ratio": 0.25,
        "lighting_active_ratio": 1.0,
    }


class TestPredictHandler:
    """Verifica inferencia Ridge con model.json empaquetado, imputación, persistencia y errores."""

    def test_should_predict_energy_using_bundled_ridge_model(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica inferencia real usando el `model.json` empaquetado junto a `predict_handler`.

        Qué comprueba:
        - Envía las 12 features completas de un edificio y recibe HTTP 200 con `event_type="prediction"`.
        - Confirma versión `"1.0.0"`, horizonte de 5 min, potencia predicha en rango realista (500–3500 W)
          y cero features imputadas.
        """
        # Arrange — petición con todas las features del modelo Ridge
        event = {
            "body": json.dumps({
                "building_id": "A",
                "features": _full_features(),
            })
        }

        # Act
        response = predict_mod.lambda_handler(event, None)
        body = json.loads(response["body"])

        # Assert
        assert response["statusCode"] == 200
        assert body["event_type"] == "prediction"
        assert body["building_id"] == "A"
        assert body["model_version"] == "1.0.0"
        assert body["horizon_minutes"] == 5
        assert 500.0 < body["predicted_energy_w"] < 3500.0
        assert body["features_imputed"] == []
        assert body["persisted"] is False

    def test_should_impute_missing_features_and_persist_prediction_in_dynamodb(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica imputación de features faltantes con medias de entrenamiento y persistencia en DynamoDB.

        Qué comprueba:
        - Envía solo 3 de las 12 features y `persist=True`.
        - Confirma que imputa las 9 features restantes (`len(features_imputed) == 9`), calcula la predicción
          y almacena el evento `prediction` en la tabla DynamoDB simulada.
        """
        # Arrange — envía solo 3 features y solicita persistencia
        event = {
            "body": json.dumps({
                "building_id": "B",
                "features": {"temperature": 24.0, "occupancy": 40.0, "energy_w": 1200.0},
                "persist": True,
            })
        }

        # Act
        response = predict_mod.lambda_handler(event, None)
        body = json.loads(response["body"])
        stored = aws_mock_env["table"].get_item(Key={"event_id": body["event_id"]}).get("Item")

        # Assert
        assert response["statusCode"] == 200
        assert body["persisted"] is True
        assert len(body["features_used"]) == 3
        assert len(body["features_imputed"]) == 9
        assert stored is not None
        assert stored["event_type"] == "prediction"
        assert stored["building_id"] == "B"

    def test_should_return_400_when_building_or_features_are_invalid(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica validación de entrada (HTTP 400) antes de ejecutar la ecuación del modelo.

        Qué comprueba:
        - Rechaza con 400: falta de `building_id`, `features={}` vacío, features desconocidas (`{"foo": 1.0}`)
          y valores booleanos en lugar de números.
        """
        # Arrange — cuatro casos de payload inválido
        missing_building = {"body": json.dumps({"features": _full_features()})}
        empty_features = {"body": json.dumps({"building_id": "A", "features": {}})}
        unknown_features = {"body": json.dumps({"building_id": "A", "features": {"foo": 1.0}})}
        bool_feature = {"body": json.dumps({"building_id": "A", "features": {"energy_w": True}})}

        # Act & Assert
        assert predict_mod.lambda_handler(missing_building, None)["statusCode"] == 400
        assert predict_mod.lambda_handler(empty_features, None)["statusCode"] == 400
        assert predict_mod.lambda_handler(unknown_features, None)["statusCode"] == 400
        assert predict_mod.lambda_handler(bool_feature, None)["statusCode"] == 400

    def test_should_return_500_when_model_artifact_is_missing(
        self, aws_mock_env: dict[str, Any], tmp_path: Path
    ) -> None:
        """Verifica el error estructurado cuando no existe el archivo `model.json`.

        Qué comprueba:
        - Apunta `RidgeModelLoader` a una ruta inexistente y confirma HTTP 500 con `error="MODEL_LOAD_ERROR"`.
        """
        # Arrange — loader apuntando a un archivo inexistente en directorio temporal
        missing_loader = predict_mod.RidgeModelLoader(model_path=tmp_path / "missing.json")
        service = predict_mod.PredictionService(model_loader=missing_loader)
        event = {"body": json.dumps({"building_id": "A", "features": _full_features()})}

        # Act
        response = predict_mod.lambda_handler(event, None, service=service)
        body = json.loads(response["body"])

        # Assert
        assert response["statusCode"] == 500
        assert body["error"] == "MODEL_LOAD_ERROR"

    def test_should_return_502_when_prediction_persistence_fails(
        self, aws_mock_env: dict[str, Any]
    ) -> None:
        """Verifica manejo de error (HTTP 502) cuando falla el guardado de la predicción en DynamoDB.

        Qué comprueba:
        - Inyecta una tabla que lanza `ClientError` con `persist=True` y verifica `statusCode == 502`.
        """
        # Arrange — tabla falsa que lanza ClientError al persistir la predicción
        class FailingTable:
            def put_item(self, **kwargs: Any) -> None:
                raise ClientError({"Error": {"Code": "InternalServerError", "Message": "DDB down"}}, "PutItem")

        service = predict_mod.PredictionService(
            model_loader=predict_mod.RidgeModelLoader(),
            repository=predict_mod.DynamoPredictionRepository(FailingTable()),
        )
        event = {"body": json.dumps({"building_id": "A", "features": _full_features(), "persist": True})}

        # Act
        response = predict_mod.lambda_handler(event, None, service=service)

        # Assert
        assert response["statusCode"] == 502
