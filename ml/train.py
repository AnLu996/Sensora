"""Entrena la regresión Ridge y exporta sus coeficientes a JSON.

La Lambda predict solo necesita el JSON: no carga scikit-learn.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ml.generate_dataset import DATASET_PATH, FEATURES, HORIZON_SECONDS, TARGET  # noqa: E402

MODEL_PATH = ROOT / "ml" / "artifacts" / "model.json"
LAMBDA_MODEL_PATH = ROOT / "cloud" / "functions" / "predict_handler" / "model.json"
TRAIN_FRACTION = 0.8


def load_split(path: Path = DATASET_PATH):
    """División cronológica por episodios: los últimos quedan para evaluar."""
    with path.open(newline="") as f:
        rows = [{k: float(v) for k, v in row.items()} for row in csv.DictReader(f)]
    episodes = sorted({row["episode"] for row in rows})
    cut = episodes[int(len(episodes) * TRAIN_FRACTION)]
    return [r for r in rows if r["episode"] < cut], [r for r in rows if r["episode"] >= cut]


def metrics(actual, predicted) -> dict[str, float]:
    actual, predicted = np.asarray(actual), np.asarray(predicted)
    error = actual - predicted
    return {
        "mae": round(float(np.mean(np.abs(error))), 2),
        "rmse": round(float(np.sqrt(np.mean(error**2))), 2),
        "r2": round(float(1 - np.sum(error**2) / np.sum((actual - actual.mean()) ** 2)), 4),
    }


def train(rows: list[dict[str, float]], alpha: float = 1.0) -> dict:
    x = np.array([[r[name] for name in FEATURES] for r in rows])
    y = np.array([r[TARGET] for r in rows])
    scaler = StandardScaler().fit(x)
    ridge = Ridge(alpha=alpha).fit(scaler.transform(x), y)

    # Deshace el escalado para que la inferencia sea intercept + sum(coef * valor).
    coefficients = ridge.coef_ / scaler.scale_
    intercept = ridge.intercept_ - float(np.sum(coefficients * scaler.mean_))
    return {
        "version": "ridge-1.1",
        "horizon_minutes": HORIZON_SECONDS // 60,
        "intercept": float(intercept),
        "coefficients": dict(zip(FEATURES, map(float, coefficients))),
    }


def main() -> None:
    train_rows, test_rows = load_split()
    model = train(train_rows)

    predicted = [
        model["intercept"] + sum(c * row[k] for k, c in model["coefficients"].items())
        for row in test_rows
    ]
    actual = [row[TARGET] for row in test_rows]
    model["metrics"] = metrics(actual, predicted)
    # Baseline de persistencia: "en 5 minutos se consumirá lo mismo que ahora".
    model["baseline_metrics"] = metrics(actual, [row["energy_w"] for row in test_rows])
    model["train_rows"], model["test_rows"] = len(train_rows), len(test_rows)

    payload = json.dumps(model, indent=2) + "\n"
    for path in (MODEL_PATH, LAMBDA_MODEL_PATH):
        path.write_text(payload)
    print(payload)


if __name__ == "__main__":
    main()
