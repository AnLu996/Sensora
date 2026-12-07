"""Pruebas unitarias del pipeline ML Ridge (dataset, split temporal, entrenamiento y paridad)."""
from __future__ import annotations

import json
from pathlib import Path

from ml.evaluate import evaluate_model, predict_from_artifact
from ml.generate_dataset import DatasetConfig, generate_dataset
from ml.train import FEATURE_COLUMNS, LAMBDA_MODEL_PATH, temporal_train_test_split, train_ridge_model


class TestMlPipeline:
    """Verifica determinismo, ausencia de fuga temporal y calidad del modelo Ridge."""

    def test_should_generate_deterministic_dataset_with_seed_42(self) -> None:
        """Verifica que el generador de dataset es 100% reproducible con `seed=42`.

        Qué comprueba:
        - Dos ejecuciones independientes con la misma semilla producen DataFrames idénticos (`df1.equals(df2)`).
        - Contiene las 12 columnas de features más `target_energy_w`, `timestamp` y `building_id`.
        """
        # Arrange — configuración de 2 días con seed fija 42
        cfg = DatasetConfig(seed=42, days=2)

        # Act
        df1 = generate_dataset(cfg)
        df2 = generate_dataset(cfg)

        # Assert
        assert not df1.empty
        assert df1.equals(df2)
        for col in FEATURE_COLUMNS + ["target_energy_w", "timestamp", "building_id"]:
            assert col in df1.columns

    def test_should_split_temporally_without_data_leakage(self) -> None:
        """Verifica que el split 80/20 respeta el orden cronológico sin mezclar futuro con pasado.

        Qué comprueba:
        - Ambos conjuntos tienen datos y el último `timestamp` de entrenamiento es estrictamente menor
          que el primer `timestamp` de prueba (cero data leakage).
        """
        # Arrange — genera serie temporal de 3 días
        df = generate_dataset(DatasetConfig(seed=42, days=3))

        # Act
        train_df, test_df = temporal_train_test_split(df, train_ratio=0.80)

        # Assert
        assert len(train_df) > 0
        assert len(test_df) > 0
        assert train_df["timestamp"].max() < test_df["timestamp"].min()

    def test_should_beat_persistence_baseline_and_match_bundled_lambda_model(self) -> None:
        """Verifica calidad predictiva del modelo Ridge y que el artefacto esté empaquetado para Lambda.

        Qué comprueba:
        - El modelo entrenado obtiene `R² > 0.90` y supera al baseline de persistencia en MAE y RMSE.
        - Todas las predicciones en Python puro son no negativas (`>= 0.0`).
        - Existe `cloud/functions/predict_handler/model.json` con la misma versión que el modelo entrenado.
        """
        # Arrange — genera dataset de 5 días para entrenamiento y evaluación rápida
        df = generate_dataset(DatasetConfig(seed=42, days=5))

        # Act
        artifact = train_ridge_model(df)
        report = evaluate_model(df, artifact)
        preds = predict_from_artifact(df.head(10), artifact)

        # Assert
        assert artifact["algorithm"] == "Ridge"
        assert set(artifact["coefficients"].keys()) == set(FEATURE_COLUMNS)
        assert report["ridge"]["r2"] > 0.90
        assert report["ridge"]["mae"] < report["persistence_baseline"]["mae"]
        assert report["ridge"]["rmse"] < report["persistence_baseline"]["rmse"]
        assert all(p >= 0.0 for p in preds)
        assert Path(LAMBDA_MODEL_PATH).exists()
        bundled = json.loads(Path(LAMBDA_MODEL_PATH).read_text(encoding="utf-8"))
        assert bundled["version"] == artifact["version"]
