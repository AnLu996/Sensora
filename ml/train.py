"""Entrenamiento del modelo de regresión Ridge para predicción energética a +5 min.

Aplica un split temporal estricto 80/20 (sin fuga de datos futuros), selecciona el
hiperparámetro `alpha` mediante validación cruzada sobre el conjunto de entrenamiento,
integra la normalización (`StandardScaler`) en coeficientes lineales puros y exporta
`ml/artifacts/model.json` junto con una copia lista para AWS Lambda en
`cloud/functions/predict_handler/model.json`.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import RidgeCV
from sklearn.preprocessing import StandardScaler

ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
DEFAULT_DATASET_PATH = ARTIFACTS_DIR / "campus_energy_dataset.csv"
DEFAULT_MODEL_PATH = ARTIFACTS_DIR / "model.json"
LAMBDA_MODEL_PATH = (
    Path(__file__).resolve().parent.parent
    / "cloud"
    / "functions"
    / "predict_handler"
    / "model.json"
)

FEATURE_COLUMNS: list[str] = [
    "temperature",
    "co2",
    "occupancy",
    "energy_w",
    "energy_lag_1",
    "energy_lag_2",
    "hour_sin",
    "hour_cos",
    "is_weekend",
    "ac_active_ratio",
    "ventilation_active_ratio",
    "lighting_active_ratio",
]
TARGET_COLUMN = "target_energy_w"
MODEL_VERSION = "1.0.0"
TRAIN_RATIO = 0.80
ALPHA_GRID = (0.01, 0.1, 1.0, 10.0, 50.0, 100.0)


def temporal_train_test_split(
    df: pd.DataFrame,
    train_ratio: float = TRAIN_RATIO,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Divide el dataset cronológicamente en 80% entrenamiento y 20% prueba.

    Usa los timestamps ordenados para asegurar que ningún registro futuro se filtre
    al conjunto de entrenamiento (prevención de data leakage).
    """
    if df.empty:
        raise ValueError("El dataset está vacío; no se puede realizar el split temporal.")

    ordered = df.sort_values(["timestamp", "building_id"]).reset_index(drop=True)
    unique_timestamps = ordered["timestamp"].unique()
    cutoff_idx = int(len(unique_timestamps) * train_ratio)
    if cutoff_idx <= 0 or cutoff_idx >= len(unique_timestamps):
        raise ValueError("train_ratio produce un split vacío de entrenamiento o prueba.")

    cutoff_ts = unique_timestamps[cutoff_idx]
    train_df = ordered[ordered["timestamp"] < cutoff_ts].reset_index(drop=True)
    test_df = ordered[ordered["timestamp"] >= cutoff_ts].reset_index(drop=True)
    return train_df, test_df


def _collapse_scaler_into_linear_params(
    scaler: StandardScaler,
    scaled_coefs: np.ndarray,
    scaled_intercept: float,
) -> tuple[np.ndarray, float]:
    """Absorbe la media y desviación del StandardScaler en los pesos del modelo Ridge.

    Permite que `predict_handler` en AWS Lambda haga inferencia exacta en Python puro
    (`intercept + sum(coef[k] * x[k])`) sin necesidad de empaquetar scikit-learn.
    """
    raw_coefs = scaled_coefs / scaler.scale_
    raw_intercept = float(scaled_intercept - np.sum(scaled_coefs * scaler.mean_ / scaler.scale_))
    return raw_coefs, raw_intercept


def train_ridge_model(
    df: pd.DataFrame,
    feature_columns: list[str] | None = None,
    train_ratio: float = TRAIN_RATIO,
) -> dict:
    """Entrena RidgeCV sobre features escaladas y retorna el artefacto JSON serializable."""
    features = feature_columns or FEATURE_COLUMNS
    train_df, test_df = temporal_train_test_split(df, train_ratio=train_ratio)

    x_train = train_df[features].to_numpy(dtype=float)
    y_train = train_df[TARGET_COLUMN].to_numpy(dtype=float)

    scaler = StandardScaler()
    x_train_scaled = scaler.fit_transform(x_train)

    model = RidgeCV(alphas=ALPHA_GRID)
    model.fit(x_train_scaled, y_train)

    raw_coefs, raw_intercept = _collapse_scaler_into_linear_params(
        scaler=scaler,
        scaled_coefs=model.coef_,
        scaled_intercept=float(model.intercept_),
    )

    coefficients = {
        name: round(float(weight), 8)
        for name, weight in zip(features, raw_coefs)
    }
    feature_defaults = {
        name: round(float(mean_val), 6)
        for name, mean_val in zip(features, scaler.mean_)
    }

    return {
        "version": MODEL_VERSION,
        "algorithm": "Ridge",
        "alpha": float(model.alpha_),
        "horizon_minutes": 5,
        "target": TARGET_COLUMN,
        "feature_names": list(features),
        "coefficients": coefficients,
        "intercept": round(raw_intercept, 8),
        "feature_defaults": feature_defaults,
        "training_metadata": {
            "seed": 42,
            "train_ratio": train_ratio,
            "train_rows": int(len(train_df)),
            "test_rows": int(len(test_df)),
            "trained_at": datetime.now(timezone.utc).isoformat(),
        },
    }


def save_model_artifact(
    artifact: dict,
    model_path: Path = DEFAULT_MODEL_PATH,
    bundle_to_lambda: bool = True,
    lambda_model_path: Path = LAMBDA_MODEL_PATH,
) -> Path:
    """Guarda `model.json` en `ml/artifacts/` y opcionalmente lo empaqueta en `predict_handler`."""
    model_path.parent.mkdir(parents=True, exist_ok=True)
    with model_path.open("w", encoding="utf-8") as fh:
        json.dump(artifact, fh, indent=2)

    if bundle_to_lambda:
        lambda_model_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(model_path, lambda_model_path)

    return model_path


def main() -> None:
    """Punto de entrada CLI: entrena el modelo y empaqueta `model.json` para Lambda."""
    if not DEFAULT_DATASET_PATH.exists():
        raise FileNotFoundError(
            f"No existe el dataset {DEFAULT_DATASET_PATH}. Ejecuta primero `python ml/generate_dataset.py`."
        )

    df = pd.read_csv(DEFAULT_DATASET_PATH)
    artifact = train_ridge_model(df)
    saved = save_model_artifact(artifact)
    print(
        f"[ml.train] Modelo Ridge v{artifact['version']} (alpha={artifact['alpha']}) "
        f"guardado en {saved} y copiado a {LAMBDA_MODEL_PATH}"
    )


if __name__ == "__main__":
    main()
