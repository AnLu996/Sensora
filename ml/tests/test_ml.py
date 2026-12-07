import json
from datetime import datetime, timezone

from ml.evaluate import load_handler
from ml.generate_dataset import FEATURES, TARGET, generate
from ml.train import LAMBDA_MODEL_PATH, MODEL_PATH, train
from shared.time_features import current_time_features, time_features

SAMPLE = {**time_features(0, 10.0), "occupancy": 60, "temperature": 24.0, "energy_w": 950.0,
          "ac_active_ratio": 0, "ventilation_active_ratio": 0, "lighting_active_ratio": 1}


def call(features):
    response = load_handler().lambda_handler({"body": json.dumps({"features": features})}, None)
    return response["statusCode"], json.loads(response["body"])


def test_dataset_is_reproducible():
    rows = generate(days=1, windows_per_day=2, duration_seconds=600, seed=7)
    assert rows == generate(days=1, windows_per_day=2, duration_seconds=600, seed=7)
    assert set(rows[0]) == {"episode", TARGET, *FEATURES}


def test_time_features_use_campus_local_time():
    # Sábado 03:00 UTC todavía es viernes 22:00 en el campus.
    night = datetime(2026, 12, 5, 3, 0, tzinfo=timezone.utc)
    assert current_time_features(night) == time_features(4, 22.0)


def test_exported_coefficients_use_raw_features():
    model = train(generate(days=1, windows_per_day=4, duration_seconds=900, seed=7))
    assert list(model["coefficients"]) == FEATURES


def test_lambda_ships_the_trained_model():
    assert LAMBDA_MODEL_PATH.read_text() == MODEL_PATH.read_text()


def test_model_beats_persistence_baseline():
    model = json.loads(MODEL_PATH.read_text())
    assert model["metrics"]["mae"] < model["baseline_metrics"]["mae"]


def test_handler_predicts_plausible_power():
    status, body = call(SAMPLE)
    assert status == 200
    assert 100 < body["predicted_energy_w"] < 4000


def test_handler_rejects_missing_or_invalid_features():
    assert call({"occupancy": 10})[0] == 400
    assert call({**SAMPLE, "temperature": "hot"})[0] == 400
