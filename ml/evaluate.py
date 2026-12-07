"""Evaluación del modelo Ridge exportado frente al baseline de persistencia.

Calcula MAE, RMSE y R² sobre el 20% final (split temporal) utilizando exactamente
la misma ecuación lineal de `model.json` que ejecuta AWS Lambda `predict_handler`,
y guarda el reporte en `ml/artifacts/evaluation_report.json`.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

try:
    from ml.train import TARGET_COLUMN, TRAIN_RATIO, temporal_train_test_split
except ImportError:  # Ejecución directa: `python ml/evaluate.py`
    from train import TARGET_COLUMN, TRAIN_RATIO, temporal_train_test_split

ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
DEFAULT_DATASET_PATH = ARTIFACTS_DIR / "campus_energy_dataset.csv"
DEFAULT_MODEL_PATH = ARTIFACTS_DIR / "model.json"
DEFAULT_REPORT_PATH = ARTIFACTS_DIR / "evaluation_report.json"


def predict_from_artifact(df: pd.DataFrame, artifact: dict) -> np.ndarray:
    """Ejecuta inferencia lineal pura usando los coeficientes de `model.json`.

    Reproduce exactamente el cálculo de `cloud/functions/predict_handler/handler.py`
    para validar que el artefacto exportado mantiene la precisión esperada.
    """
    coefficients: dict[str, float] = artifact["coefficients"]
    intercept = float(artifact["intercept"])
    preds = np.full(len(df), intercept, dtype=float)

    for feature_name, weight in coefficients.items():
        preds += df[feature_name].to_numpy(dtype=float) * float(weight)

    return np.maximum(0.0, preds)


def compute_regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    """Calcula las métricas estándar de regresión: MAE, RMSE y R²."""
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(math.sqrt(mean_squared_error(y_true, y_pred)))
    r2 = float(r2_score(y_true, y_pred))
    return {
        "mae": round(mae, 4),
        "rmse": round(rmse, 4),
        "r2": round(r2, 6),
    }


def evaluate_model(
    df: pd.DataFrame,
    artifact: dict,
    train_ratio: float = TRAIN_RATIO,
) -> dict:
    """Compara el modelo Ridge contra el baseline de persistencia (`y_hat(t+5m) = energy_w(t)`)."""
    _, test_df = temporal_train_test_split(df, train_ratio=train_ratio)
    y_true = test_df[TARGET_COLUMN].to_numpy(dtype=float)

    # Predicción del modelo Ridge desde model.json
    y_pred_ridge = predict_from_artifact(test_df, artifact)
    ridge_metrics = compute_regression_metrics(y_true, y_pred_ridge)

    # Baseline de persistencia: asume que el consumo en +5 min será igual al actual
    y_pred_baseline = test_df["energy_w"].to_numpy(dtype=float)
    baseline_metrics = compute_regression_metrics(y_true, y_pred_baseline)

    mae_improvement_pct = (
        ((baseline_metrics["mae"] - ridge_metrics["mae"]) / baseline_metrics["mae"]) * 100.0
        if baseline_metrics["mae"] > 0
        else 0.0
    )
    rmse_improvement_pct = (
        ((baseline_metrics["rmse"] - ridge_metrics["rmse"]) / baseline_metrics["rmse"]) * 100.0
        if baseline_metrics["rmse"] > 0
        else 0.0
    )

    return {
        "model_version": artifact.get("version", "unknown"),
        "test_rows": int(len(test_df)),
        "ridge": ridge_metrics,
        "persistence_baseline": baseline_metrics,
        "improvement_vs_baseline_pct": {
            "mae": round(mae_improvement_pct, 2),
            "rmse": round(rmse_improvement_pct, 2),
        },
    }


def save_evaluation_report(report: dict, output_path: Path = DEFAULT_REPORT_PATH) -> Path:
    """Guarda el reporte de evaluación en formato JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    return output_path


def main() -> None:
    """Punto de entrada CLI: evalúa el modelo entrenado e imprime tabla comparativa."""
    if not DEFAULT_DATASET_PATH.exists():
        raise FileNotFoundError(f"Falta el dataset: {DEFAULT_DATASET_PATH}")
    if not DEFAULT_MODEL_PATH.exists():
        raise FileNotFoundError(f"Falta el modelo: {DEFAULT_MODEL_PATH}")

    df = pd.read_csv(DEFAULT_DATASET_PATH)
    with DEFAULT_MODEL_PATH.open("r", encoding="utf-8") as fh:
        artifact = json.load(fh)

    report = evaluate_model(df, artifact)
    report_path = save_evaluation_report(report)

    print("=== Evaluación ML CampusPulse (Test Temporal 20%) ===")
    print(f"Filas evaluadas: {report['test_rows']}")
    print(
        f"Ridge v{report['model_version']}: "
        f"MAE={report['ridge']['mae']} W | "
        f"RMSE={report['ridge']['rmse']} W | "
        f"R²={report['ridge']['r2']}"
    )
    print(
        f"Baseline persistencia: "
        f"MAE={report['persistence_baseline']['mae']} W | "
        f"RMSE={report['persistence_baseline']['rmse']} W | "
        f"R²={report['persistence_baseline']['r2']}"
    )
    print(
        f"Mejora vs baseline: "
        f"MAE {report['improvement_vs_baseline_pct']['mae']:+.2f}% | "
        f"RMSE {report['improvement_vs_baseline_pct']['rmse']:+.2f}%"
    )
    print(f"Reporte guardado en: {report_path}")


if __name__ == "__main__":
    main()
