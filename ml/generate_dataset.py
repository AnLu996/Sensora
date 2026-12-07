"""Generador de dataset sintético de consumo energético para CampusPulse.

Simula series temporales cada 5 minutos para los edificios del campus (A, B, C)
siguiendo las reglas físicas de `edge/models/classroom.py`, y produce el target
`target_energy_w` correspondiente al consumo energético 5 minutos en el futuro.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

DEFAULT_SEED = 42
DEFAULT_DAYS = 14
STEP_MINUTES = 5
BUILDINGS = ("A", "B", "C")
ROOMS_PER_BUILDING = 4
ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
DEFAULT_DATASET_PATH = ARTIFACTS_DIR / "campus_energy_dataset.csv"


@dataclass(frozen=True)
class DatasetConfig:
    """Parámetros reproducibles para la generación del dataset sintético."""

    seed: int = DEFAULT_SEED
    days: int = DEFAULT_DAYS
    step_minutes: int = STEP_MINUTES
    buildings: tuple[str, ...] = BUILDINGS
    rooms_per_building: int = ROOMS_PER_BUILDING


def _compute_scheduled_occupancy(
    hour_float: float,
    is_weekend: bool,
    building_factor: float,
    rng: np.random.Generator,
) -> float:
    """Calcula la ocupación total esperada de un edificio según horario universitario.

    Simula picos de clases en mañana (8-12 h) y tarde (14-18 h), baja ocupación
    en horario nocturno y actividad reducida durante fines de semana.
    """
    if is_weekend:
        base_ratio = 0.08 + 0.10 * math.exp(-((hour_float - 11.5) ** 2) / 10.0)
    else:
        morning_peak = 0.78 * math.exp(-((hour_float - 10.0) ** 2) / 6.5)
        afternoon_peak = 0.65 * math.exp(-((hour_float - 16.0) ** 2) / 7.5)
        evening_peak = 0.30 * math.exp(-((hour_float - 19.5) ** 2) / 3.0)
        base_ratio = 0.03 + morning_peak + afternoon_peak + evening_peak

    max_capacity = ROOMS_PER_BUILDING * 40
    noise = float(rng.normal(0.0, 4.0))
    occupancy = max_capacity * min(base_ratio * building_factor, 0.98) + noise
    return float(np.clip(occupancy, 0.0, max_capacity))


def _simulate_building_series(
    building_id: str,
    building_factor: float,
    start_time: datetime,
    num_steps: int,
    step_minutes: int,
    rng: np.random.Generator,
) -> list[dict]:
    """Simula paso a paso sensores, actuadores y consumo energético de un edificio.

    Aplica la misma dinámica de temperatura, CO2 y potencia eléctrica (W) que los
    modelos virtuales del simulador Edge, y luego construye lags y el target a +5 min.
    """
    rows: list[dict] = []
    temperature = float(rng.uniform(21.5, 24.0))
    co2 = float(rng.uniform(430.0, 550.0))
    occupancy = 0.0
    prev_energy_1 = 140.0
    prev_energy_2 = 140.0

    for step in range(num_steps):
        ts = start_time + timedelta(minutes=step * step_minutes)
        hour_float = ts.hour + ts.minute / 60.0
        is_weekend = ts.weekday() >= 5

        # Evolución suave de ocupación (inercia entre intervalos de 5 minutos)
        target_occ = _compute_scheduled_occupancy(
            hour_float=hour_float,
            is_weekend=is_weekend,
            building_factor=building_factor,
            rng=rng,
        )
        occupancy = float(np.clip(0.65 * occupancy + 0.35 * target_occ, 0.0, ROOMS_PER_BUILDING * 40))
        occ_per_room = occupancy / ROOMS_PER_BUILDING

        # Temperatura exterior diurna (pico alrededor de las 14:30)
        ambient_temp = 20.5 + 4.5 * math.sin(2 * math.pi * (hour_float - 8.5) / 24.0)

        # Activación progresiva de actuadores en las 4 aulas según reglas Fog
        lighting_ratio = float(np.clip(0.10 + 0.90 * min(occupancy / 24.0, 1.0) + rng.normal(0, 0.03), 0.0, 1.0))
        ac_ratio = float(np.clip((temperature - 24.5) / 4.5, 0.0, 1.0))
        vent_ratio = float(np.clip((co2 - 750.0) / 450.0, 0.0, 1.0))

        # Dinámica térmica y de CO2 promedio del edificio
        target_temp = ambient_temp + occ_per_room * 0.18 - ac_ratio * 4.0 - vent_ratio * 0.8
        temperature = 0.60 * temperature + 0.40 * target_temp + float(rng.normal(0.0, 0.18))

        co2_rate = 8.0 * vent_ratio + 30.0 * (1.0 - vent_ratio)
        target_co2 = 420.0 + occ_per_room * co2_rate
        co2 = max(400.0, 0.55 * co2 + 0.45 * target_co2 + float(rng.normal(0.0, 12.0)))

        # Potencia total del edificio (basado en edge/models/classroom.py multiplicado por aulas)
        base_power = ROOMS_PER_BUILDING * 35.0
        occupancy_power = occupancy * 3.0
        lighting_power = ROOMS_PER_BUILDING * 180.0 * lighting_ratio
        ac_power = ROOMS_PER_BUILDING * 650.0 * ac_ratio
        vent_power = ROOMS_PER_BUILDING * 80.0 * vent_ratio
        energy_w = max(
            100.0,
            base_power + occupancy_power + lighting_power + ac_power + vent_power + float(rng.normal(0.0, 18.0)),
        )

        angle = 2.0 * math.pi * hour_float / 24.0
        rows.append({
            "timestamp": ts.isoformat(),
            "building_id": building_id,
            "temperature": round(temperature, 3),
            "co2": round(co2, 2),
            "occupancy": round(occupancy, 2),
            "energy_w": round(energy_w, 2),
            "energy_lag_1": round(prev_energy_1, 2),
            "energy_lag_2": round(prev_energy_2, 2),
            "hour_sin": round(math.sin(angle), 6),
            "hour_cos": round(math.cos(angle), 6),
            "is_weekend": int(is_weekend),
            "ac_active_ratio": round(ac_ratio, 4),
            "ventilation_active_ratio": round(vent_ratio, 4),
            "lighting_active_ratio": round(lighting_ratio, 4),
        })

        prev_energy_2 = prev_energy_1
        prev_energy_1 = energy_w

    # Asignar target_energy_w = consumo en t + 5 minutos (siguiente paso) y descartar la última fila sin target
    for idx in range(len(rows) - 1):
        rows[idx]["target_energy_w"] = rows[idx + 1]["energy_w"]

    return rows[:-1]


def generate_dataset(config: DatasetConfig | None = None) -> pd.DataFrame:
    """Genera el DataFrame completo ordenado cronológicamente para todos los edificios.

    Garantiza reproducibilidad exacta mediante `config.seed` (por defecto 42).
    """
    cfg = config or DatasetConfig()
    rng = np.random.default_rng(cfg.seed)
    num_steps = int((cfg.days * 24 * 60) // cfg.step_minutes)
    start_time = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)

    building_factors = {"A": 1.0, "B": 0.85, "C": 1.12}
    all_rows: list[dict] = []

    for building_id in cfg.buildings:
        factor = building_factors.get(building_id, 1.0)
        building_rows = _simulate_building_series(
            building_id=building_id,
            building_factor=factor,
            start_time=start_time,
            num_steps=num_steps,
            step_minutes=cfg.step_minutes,
            rng=rng,
        )
        all_rows.extend(building_rows)

    df = pd.DataFrame(all_rows)
    df = df.sort_values(["timestamp", "building_id"]).reset_index(drop=True)
    return df


def save_dataset(output_path: Path = DEFAULT_DATASET_PATH, config: DatasetConfig | None = None) -> Path:
    """Genera y persiste el dataset sintético en formato CSV dentro de `ml/artifacts/`."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df = generate_dataset(config)
    df.to_csv(output_path, index=False)
    return output_path


def main() -> None:
    """Punto de entrada CLI para generar el dataset sintético reproducible."""
    path = save_dataset()
    df = pd.read_csv(path)
    print(f"[ml.generate_dataset] Dataset generado: {path} ({len(df)} filas, {len(df.columns)} columnas)")


if __name__ == "__main__":
    main()
