"""
predict_handler — POST /v1/predictions
Loads Ridge regression coefficients from JSON and runs inference.
Full implementation: cloud task (Task #6) + ml task (Task #8).
"""
import json
import os

# Coefficients are bundled at deploy time from ml/artifacts/model.json
_MODEL_PATH = os.path.join(os.path.dirname(__file__), "model.json")
_model: dict | None = None


def _load_model() -> dict:
    global _model
    if _model is None:
        if os.path.exists(_MODEL_PATH):
            with open(_MODEL_PATH) as f:
                _model = json.load(f)
        else:
            # Fallback: naive model (returns 0)
            _model = {"coefficients": {}, "intercept": 0.0, "version": "0.0-placeholder"}
    return _model


def lambda_handler(event, context):
    try:
        body = json.loads(event.get("body", "{}"))
    except json.JSONDecodeError:
        return {"statusCode": 400, "body": json.dumps({"error": "invalid JSON"})}

    model = _load_model()
    features = body.get("features", {})
    coefficients = model.get("coefficients", {})
    intercept = model.get("intercept", 0.0)

    prediction = intercept + sum(
        coefficients.get(k, 0.0) * float(v) for k, v in features.items()
    )

    return {
        "statusCode": 200,
        "body": json.dumps({
            "building_id": body.get("building_id"),
            "predicted_energy_w": round(prediction, 2),
            "model_version": model.get("version", "unknown"),
            "features_used": list(features.keys()),
        }),
    }
