"""Lambda `predict_handler` — POST /v1/predictions.

Carga los coeficientes lineales del modelo Ridge exportado en `model.json`
(generado por `ml/train.py` y empaquetado dentro de este directorio por Terraform),
valida las variables de entrada (`features`) y calcula la predicción de consumo
energético del edificio a +5 minutos (`predicted_energy_w`) en Python puro sin
dependencias pesadas como scikit-learn o numpy.

Si la petición incluye `"persist": true`, persiste el evento `Prediction` en
DynamoDB (`DYNAMODB_TABLE`) para su visualización en el dashboard y evaluación E6.
"""
from __future__ import annotations

import json
import logging
import math
import os
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

import boto3
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

DEFAULT_MODEL_PATH = Path(__file__).resolve().parent / "model.json"
TTL_DAYS = 7


# ── Excepciones de dominio ────────────────────────────────────────────────────
class PredictError(Exception):
    """Excepción base para errores controlados de `predict_handler`."""

    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ValidationError(PredictError):
    """El payload no tiene `building_id` válido o `features` numéricas válidas."""

    status_code = 400
    error_code = "VALIDATION_ERROR"


class ModelLoadError(PredictError):
    """No se pudo leer o parsear el artefacto `model.json`."""

    status_code = 500
    error_code = "MODEL_LOAD_ERROR"


class PersistenceError(PredictError):
    """Error al persistir la predicción en DynamoDB."""

    status_code = 502
    error_code = "PERSISTENCE_ERROR"


# ── Utilidades ────────────────────────────────────────────────────────────────
def _to_decimal(obj: Any) -> Any:
    """Convierte valores `float` a `Decimal` para almacenamiento seguro en DynamoDB."""
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _to_decimal(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_to_decimal(v) for v in obj]
    return obj


# ── Capa de carga de artefacto ML ─────────────────────────────────────────────
class RidgeModelLoader:
    """Carga y cachea en memoria el artefacto `model.json` del modelo Ridge."""

    def __init__(self, model_path: Path = DEFAULT_MODEL_PATH) -> None:
        self._model_path = model_path
        self._cached_model: dict[str, Any] | None = None

    def load(self) -> dict[str, Any]:
        """Lee `model.json` una sola vez por contenedor Lambda y valida su estructura."""
        if self._cached_model is not None:
            return self._cached_model

        if not self._model_path.exists():
            raise ModelLoadError(f"Artefacto de modelo no encontrado en: {self._model_path}")

        try:
            with self._model_path.open("r", encoding="utf-8") as fh:
                model = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            raise ModelLoadError(f"Error leyendo model.json: {exc}") from exc

        if "coefficients" not in model or "intercept" not in model:
            raise ModelLoadError("El archivo model.json no contiene 'coefficients' e 'intercept'.")

        self._cached_model = model
        return model


# ── Capa de persistencia opcional (DIP) ───────────────────────────────────────
class PredictionRepository(Protocol):
    """Interfaz para almacenar eventos `Prediction`."""

    def save(self, prediction_event: dict[str, Any]) -> None:
        """Guarda un evento `Prediction`."""


class DynamoPredictionRepository:
    """Implementación concreta que escribe predicciones en `campuspulse-events`."""

    def __init__(self, table: Any) -> None:
        self._table = table

    def save(self, prediction_event: dict[str, Any]) -> None:
        """Persiste el evento `Prediction` en DynamoDB con TTL de 7 días."""
        item = dict(prediction_event)
        item["ttl"] = int(time.time()) + TTL_DAYS * 86400
        try:
            self._table.put_item(Item=_to_decimal(item))
        except (ClientError, BotoCoreError) as exc:
            raise PersistenceError(f"No se pudo persistir la predicción en DynamoDB: {exc}") from exc


# ── Capa de lógica de negocio (inferencia) ────────────────────────────────────
class PredictionService:
    """Valida features, ejecuta inferencia lineal Ridge y arma el evento `Prediction`."""

    def __init__(
        self,
        model_loader: RidgeModelLoader,
        repository: PredictionRepository | None = None,
    ) -> None:
        self._model_loader = model_loader
        self._repository = repository

    @staticmethod
    def _parse_body(raw_body: Any) -> dict[str, Any]:
        """Deserializa el JSON de entrada recibido desde API Gateway."""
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

    @staticmethod
    def _validate_features(
        raw_features: Any,
        coefficients: dict[str, float],
        defaults: dict[str, float],
    ) -> tuple[dict[str, float], list[str], list[str]]:
        """Valida que `features` sea un diccionario numérico finito y completa faltantes con la media.

        Retorna: `(features_efectivas, features_provistas, features_imputadas)`.
        """
        if not isinstance(raw_features, dict) or not raw_features:
            raise ValidationError("El campo 'features' es obligatorio y debe ser un objeto no vacío.")

        known_keys = set(coefficients.keys())
        validated: dict[str, float] = {}
        provided_known: list[str] = []

        for key, raw_val in raw_features.items():
            if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)) or not math.isfinite(raw_val):
                raise ValidationError(f"La feature '{key}' debe ser un número finito.")
            if key in known_keys:
                validated[key] = float(raw_val)
                provided_known.append(key)

        if not provided_known:
            raise ValidationError(
                f"Ninguna feature coincide con las esperadas por el modelo: {sorted(known_keys)}"
            )

        imputed: list[str] = []
        for feature_name in coefficients:
            if feature_name not in validated:
                validated[feature_name] = float(defaults.get(feature_name, 0.0))
                imputed.append(feature_name)

        return validated, sorted(provided_known), sorted(imputed)

    def predict(self, raw_body: Any) -> dict[str, Any]:
        """Ejecuta la predicción Ridge a +5 minutos y retorna un evento `Prediction`."""
        payload = self._parse_body(raw_body)
        building_id = str(payload.get("building_id") or "").strip()
        if not building_id:
            raise ValidationError("El campo 'building_id' es obligatorio.")

        model = self._model_loader.load()
        coefficients: dict[str, float] = model["coefficients"]
        intercept = float(model["intercept"])
        defaults: dict[str, float] = model.get("feature_defaults", {})

        effective_features, provided_keys, imputed_keys = self._validate_features(
            payload.get("features"),
            coefficients=coefficients,
            defaults=defaults,
        )

        # Inferencia lineal exacta equivalente a StandardScaler + Ridge de scikit-learn
        raw_prediction = intercept + sum(
            float(coefficients[name]) * effective_features[name]
            for name in coefficients
        )
        predicted_energy_w = round(max(0.0, raw_prediction), 2)

        horizon_minutes = int(payload.get("horizon_minutes", model.get("horizon_minutes", 5)))
        actual_energy = payload.get("actual_energy_w")
        if actual_energy is not None:
            if isinstance(actual_energy, bool) or not isinstance(actual_energy, (int, float)) or not math.isfinite(actual_energy):
                raise ValidationError("El campo 'actual_energy_w' debe ser un número finito.")
            actual_energy = round(float(actual_energy), 2)

        prediction_event: dict[str, Any] = {
            "schema_version": "1.0",
            "event_id": str(uuid4()),
            "trace_id": str(payload.get("trace_id") or uuid4()),
            "event_type": "prediction",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": str(payload.get("mode", "fog-cloud")),
            "building_id": building_id,
            "horizon_minutes": horizon_minutes,
            "predicted_energy_w": predicted_energy_w,
            "actual_energy_w": actual_energy,
            "model_version": str(model.get("version", "unknown")),
            "features": effective_features,
            "features_used": provided_keys,
            "features_imputed": imputed_keys,
        }

        persisted = False
        if payload.get("persist") is True and self._repository is not None:
            self._repository.save(prediction_event)
            persisted = True

        prediction_event["persisted"] = persisted

        logger.info(json.dumps({
            "action": "energy_predicted",
            "building_id": building_id,
            "predicted_energy_w": predicted_energy_w,
            "model_version": prediction_event["model_version"],
            "persisted": persisted,
        }))
        return prediction_event


# ── Fábrica y controlador AWS Lambda ──────────────────────────────────────────
_cached_service: PredictionService | None = None


def _get_service() -> PredictionService:
    """Inicializa y cachea el servicio de predicción con `model.json` y DynamoDB opcional."""
    global _cached_service
    if _cached_service is None:
        model_path_env = os.environ.get("MODEL_PATH")
        model_path = Path(model_path_env) if model_path_env else DEFAULT_MODEL_PATH
        loader = RidgeModelLoader(model_path=model_path)

        repository: PredictionRepository | None = None
        table_name = os.environ.get("DYNAMODB_TABLE", "")
        if table_name:
            region = os.environ.get("AWS_REGION_NAME", "us-east-1")
            table = boto3.resource("dynamodb", region_name=region).Table(table_name)
            repository = DynamoPredictionRepository(table)

        _cached_service = PredictionService(model_loader=loader, repository=repository)
    return _cached_service


def reset_service_cache() -> None:
    """Reinicia el caché global del servicio para aislamiento en pruebas unitarias."""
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
    service: PredictionService | None = None,
) -> dict[str, Any]:
    """Controlador de entrada para API Gateway HTTP v2 (`POST /v1/predictions`)."""
    active_service = service or _get_service()
    try:
        result = active_service.predict(event.get("body"))
        return _build_response(200, result)
    except PredictError as exc:
        logger.warning(json.dumps({
            "action": "predict_error",
            "error_code": exc.error_code,
            "message": exc.message,
        }))
        return _build_response(exc.status_code, {"error": exc.error_code, "message": exc.message})
    except Exception as exc:
        logger.exception("Error inesperado en predict_handler: %s", exc)
        return _build_response(
            500,
            {"error": "INTERNAL_ERROR", "message": "Error interno calculando la predicción energética."},
        )
