"""Evalúa el modelo exportado usando el mismo código que corre en la Lambda."""
from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ml.generate_dataset import FEATURES, TARGET  # noqa: E402
from ml.train import load_split, metrics  # noqa: E402

HANDLER_PATH = ROOT / "cloud" / "functions" / "predict_handler" / "handler.py"
REPORT_PATH = ROOT / "ml" / "artifacts" / "evaluation.json"


def load_handler():
    spec = importlib.util.spec_from_file_location("predict_handler", HANDLER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    handler = load_handler()
    _, test_rows = load_split()

    predicted, latencies = [], []
    for row in test_rows:
        event = {"body": json.dumps({"features": {k: row[k] for k in FEATURES}})}
        start = time.perf_counter()
        response = handler.lambda_handler(event, None)
        latencies.append((time.perf_counter() - start) * 1000)
        predicted.append(json.loads(response["body"])["predicted_energy_w"])

    actual = [row[TARGET] for row in test_rows]
    report = {
        "test_rows": len(test_rows),
        "model": metrics(actual, predicted),
        "persistence_baseline": metrics(actual, [row["energy_w"] for row in test_rows]),
        "local_inference_ms_p95": round(sorted(latencies)[int(len(latencies) * 0.95)], 4),
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
