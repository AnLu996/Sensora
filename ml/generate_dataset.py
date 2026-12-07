"""Genera el dataset sintético de potencia por edificio.

Reutiliza la física del simulador Edge y las reglas del Fog, en tiempo simulado.
Cada fila es el estado de un edificio y su potencia 5 minutos después.

La ocupación sigue un horario de clases SUPUESTO (ver attendance), para que la
hora y el día tengan efecto. El simulador en vivo no sigue ese horario.
"""
from __future__ import annotations

import argparse
import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from edge.models.building import Building  # noqa: E402
from fog.rules_engine import RulesEngine  # noqa: E402
from shared.schemas.events import ActuatorCommand, SensorReading  # noqa: E402
from shared.time_features import time_features  # noqa: E402

DATASET_PATH = ROOT / "ml" / "artifacts" / "dataset.csv"

FEATURES = [
    "hour_sin", "hour_cos", "is_weekend",
    "occupancy", "temperature", "energy_w",
    "ac_active_ratio", "ventilation_active_ratio", "lighting_active_ratio",
]
TARGET = "energy_w_in_5min"

TICK_SECONDS = 2
SAMPLE_SECONDS = 30
HORIZON_SECONDS = 300
# Bloques de 2 horas desde las 07:00; cada aula cambia con hasta 5 min de desfase.
FIRST_BLOCK_HOUR = 7
BLOCK_HOURS = 2
CHANGE_JITTER_SECONDS = 300


def attendance(weekday: int, hour: int) -> float:
    """Probabilidad de que un aula tenga clase en el bloque que empieza a `hour`."""
    if weekday == 6 or not FIRST_BLOCK_HOUR <= hour < 21:
        return 0.0
    if weekday == 5:
        return 0.35 if hour < 13 else 0.0
    if hour < 12:
        return 0.8
    if hour < 14:
        return 0.5
    return 0.75 if hour < 18 else 0.55


def block_start_hour(second_of_day: float) -> int:
    hours = second_of_day / 3600 - FIRST_BLOCK_HOUR
    return FIRST_BLOCK_HOUR + int(hours // BLOCK_HOURS) * BLOCK_HOURS


def building_state(building: Building) -> dict[str, float]:
    rooms = building.classrooms
    return {
        "occupancy": sum(r.occupancy for r in rooms),
        "temperature": round(sum(r.temperature for r in rooms) / len(rooms), 2),
        "energy_w": round(sum(r.energy for r in rooms), 2),
        **{
            f"{kind}_active_ratio": sum(r.actuators[kind].state for r in rooms) / len(rooms)
            for kind in ("ac", "ventilation", "lighting")
        },
    }


def simulate_episode(day: int, start_second: int, duration_seconds: int) -> list[dict[str, float]]:
    """Simula un edificio de 4 aulas y devuelve una muestra cada SAMPLE_SECONDS."""
    building = Building("A", 4)
    rooms = {r.room_id: r for r in building.classrooms}
    rules = RulesEngine(fog_id="fog-a")
    jitter = {room_id: random.randint(-CHANGE_JITTER_SECONDS, CHANGE_JITTER_SECONDS) for room_id in rooms}
    blocks: dict[str, int] = {}
    class_sizes: dict[str, int] = {}
    samples = []

    for elapsed in range(TICK_SECONDS, duration_seconds + 1, TICK_SECONDS):
        second = start_second + elapsed
        weekday = (day + second // 86400) % 7
        for room_id, room in rooms.items():
            block = block_start_hour(second % 86400 - jitter[room_id])
            if blocks.get(room_id) != block:
                blocks[room_id] = block
                has_class = random.random() < attendance(weekday, block)
                class_sizes[room_id] = random.randint(12, room.capacity) if has_class else 0
                room.occupancy = class_sizes[room_id]
            elif class_sizes[room_id] == 0:
                room.occupancy = 0
        building.update(TICK_SECONDS)

        for payload in building.collect_events():
            reading = SensorReading.model_validate(payload)
            for event in rules.evaluate(reading, now=elapsed):
                if isinstance(event, ActuatorCommand):
                    rooms[event.room_id].execute_command(event.actuator_type, event.action)

        if elapsed % SAMPLE_SECONDS == 0:
            samples.append({
                **time_features(weekday, (second % 86400) / 3600),
                **building_state(building),
            })

    return samples


def generate(days: int, windows_per_day: int, duration_seconds: int, seed: int) -> list[dict[str, float]]:
    """Ventanas simuladas en orden cronológico, repartidas a lo largo de cada día."""
    random.seed(seed)
    steps = HORIZON_SECONDS // SAMPLE_SECONDS
    spacing = 86400 // windows_per_day
    rows = []
    for episode in range(days * windows_per_day):
        day, window = divmod(episode, windows_per_day)
        start = window * spacing + random.randrange(max(spacing - duration_seconds, 1))
        samples = simulate_episode(day, start, duration_seconds)
        for now, future in zip(samples, samples[steps:]):
            rows.append({"episode": episode, **now, TARGET: future["energy_w"]})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=56)
    parser.add_argument("--windows-per-day", type=int, default=12)
    parser.add_argument("--duration", type=int, default=3600, help="segundos simulados por episodio")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=DATASET_PATH)
    args = parser.parse_args()

    rows = generate(args.days, args.windows_per_day, args.duration, args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["episode", *FEATURES, TARGET])
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} filas -> {args.output}")


if __name__ == "__main__":
    main()
