"""
Load generator for CampusPulse edge layer.

Spawns N virtual sensors across dynamically created buildings/rooms
and publishes events via MQTT for scalability experiments (E5).

Usage:
    python -m edge.load_generator --sensors 100 --duration 60
    python -m edge.load_generator --sensors 500 --duration 60 --interval 2
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import random
import threading
import time

import paho.mqtt.client as mqtt

from shared.schemas.mqtt_topics import MqttTopics

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

METRICS = [
    ("temperature", "°C"),
    ("co2", "ppm"),
    ("occupancy", "people"),
    ("energy", "W"),
]


def _make_reading(building_id: str, room_id: str, sensor_id: str, metric: str, unit: str, mode: str) -> dict:
    from datetime import datetime, timezone
    from uuid import uuid4

    value_ranges = {
        "temperature": (18.0, 32.0),
        "co2": (400.0, 1500.0),
        "occupancy": (0, 30),
        "energy": (0.0, 500.0),
    }
    lo, hi = value_ranges[metric]
    value = round(random.uniform(lo, hi), 2)

    return {
        "schema_version": "1.0",
        "event_id": str(uuid4()),
        "trace_id": str(uuid4()),
        "event_type": "sensor_reading",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "building_id": building_id,
        "room_id": room_id,
        "sensor_id": sensor_id,
        "metric": metric,
        "value": value,
        "unit": unit,
        "fog_id": f"fog-{building_id.lower()}",
        "mode": mode,
    }


class SensorThread(threading.Thread):
    def __init__(
        self,
        client: mqtt.Client,
        building_id: str,
        room_id: str,
        metric: str,
        unit: str,
        interval: float,
        mode: str,
        stop_event: threading.Event,
        counter: list[int],
        lock: threading.Lock,
    ) -> None:
        super().__init__(daemon=True)
        self.client = client
        self.building_id = building_id
        self.room_id = room_id
        self.sensor_id = f"{room_id}-{metric}"
        self.metric = metric
        self.unit = unit
        self.interval = interval
        self.mode = mode
        self.stop_event = stop_event
        self.counter = counter
        self.lock = lock

    def run(self) -> None:
        topic = MqttTopics.sensor_reading(self.building_id, self.room_id, self.metric)
        while not self.stop_event.is_set():
            payload = _make_reading(
                self.building_id, self.room_id, self.sensor_id, self.metric, self.unit, self.mode
            )
            self.client.publish(topic, json.dumps(payload), qos=1)
            with self.lock:
                self.counter[0] += 1
            self.stop_event.wait(self.interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="CampusPulse Load Generator")
    parser.add_argument("--sensors", type=int, default=100)
    parser.add_argument("--duration", type=int, default=60, help="seconds")
    parser.add_argument("--interval", type=float, default=2.0, help="seconds between readings")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=18830)
    parser.add_argument("--mode", choices=["fog-cloud", "cloud-only"], default="fog-cloud")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    random.seed(args.seed)

    # Distribute sensors: 4 metrics per room → rooms = ceil(sensors/4)
    rooms_needed = math.ceil(args.sensors / len(METRICS))
    rooms_per_building = 10
    buildings_needed = math.ceil(rooms_needed / rooms_per_building)

    logger.info(
        "Load test: %d sensors | %d buildings | %d rooms | %ds | interval=%.1fs",
        args.sensors, buildings_needed, rooms_needed, args.duration, args.interval,
    )

    client = mqtt.Client(
        client_id="campuspulse-loadgen",
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    )
    client.connect(args.host, args.port, keepalive=60)
    client.loop_start()
    time.sleep(0.5)  # wait for connection

    stop_event = threading.Event()
    counter = [0]
    lock = threading.Lock()
    threads: list[SensorThread] = []

    sensor_count = 0
    for b in range(buildings_needed):
        building_id = chr(ord("A") + b % 26) + (str(b // 26) if b >= 26 else "")
        for r in range(rooms_per_building):
            room_id = f"{building_id}{101 + r}"
            for metric, unit in METRICS:
                if sensor_count >= args.sensors:
                    break
                t = SensorThread(
                    client, building_id, room_id, metric, unit,
                    args.interval, args.mode, stop_event, counter, lock,
                )
                threads.append(t)
                t.start()
                sensor_count += 1

    start = time.monotonic()
    try:
        while time.monotonic() - start < args.duration:
            elapsed = time.monotonic() - start
            with lock:
                total = counter[0]
            rate = total / elapsed if elapsed > 0 else 0
            logger.info(
                "[%.0fs] events=%d  rate=%.1f/s  threads=%d",
                elapsed, total, rate, len(threads),
            )
            time.sleep(5)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        for t in threads:
            t.join(timeout=2)
        client.loop_stop()
        client.disconnect()

    with lock:
        total = counter[0]
    logger.info(
        "Done. sensors=%d  total_events=%d  duration=%ds  avg_rate=%.1f/s",
        args.sensors, total, args.duration, total / args.duration,
    )


if __name__ == "__main__":
    main()
