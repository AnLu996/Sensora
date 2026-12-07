"""CA06 (actualización de la interfaz < 2 s) y trazabilidad de un evento de punta a punta.

Uso, con la demo corriendo:
    API_GATEWAY_URL=https://... python -m experiments.trace
Mide desde que se publica una lectura en MQTT hasta que llega por el WebSocket que usa el
dashboard (no incluye el dibujado del navegador) y sigue un trace_id hasta DynamoDB.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import websockets

from experiments.run import mqtt_client, percentiles, reading
from shared.api_auth import api_key_headers
from shared.schemas.mqtt_topics import MqttTopics

RESULT = Path(__file__).resolve().parent / "results" / "trace.json"
API = os.environ["API_GATEWAY_URL"].rstrip("/")


async def wait_events(socket, trace: str, wanted: set[str], limit: float = 10.0) -> dict[str, float]:
    seen: dict[str, float] = {}
    deadline = time.perf_counter() + limit
    while wanted - seen.keys() and time.perf_counter() < deadline:
        try:
            raw = await asyncio.wait_for(socket.recv(), deadline - time.perf_counter())
        except asyncio.TimeoutError:
            break
        data = json.loads(raw)
        event = data.get("event") or data.get("data") or data
        if isinstance(event, dict) and event.get("trace_id") == trace:
            seen.setdefault(event["event_type"], time.perf_counter())
    return seen


async def main() -> None:
    client = mqtt_client()
    topic = MqttTopics.sensor_reading("A", "A199", "temperature")
    samples: list[float] = []
    async with websockets.connect("ws://localhost:8000/ws/events", max_size=None) as socket:
        for _ in range(30):
            trace = str(uuid4())
            start = time.perf_counter()
            client.publish(topic, reading("A", "A199", "temperature", 21, "fog-cloud", trace), qos=1)
            seen = await wait_events(socket, trace, {"sensor_reading"})
            if seen:
                samples.append((seen["sensor_reading"] - start) * 1000)
            await asyncio.sleep(0.2)

        trace = str(uuid4())
        client.publish(topic, reading("A", "A199", "temperature", 31, "fog-cloud", trace), qos=1)
        live = await wait_events(socket, trace, {"sensor_reading", "anomaly_detected", "actuator_command"})
    client.loop_stop()

    await asyncio.sleep(20)
    items = httpx.get(f"{API}/v1/history", params={"building_id": "A", "trace_id": trace, "limit": 500},
                      headers=api_key_headers(), timeout=20).json()["items"]
    result = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "mqtt_to_websocket": percentiles(samples),
        "trace_id": trace,
        "seen_in_dashboard": sorted(live),
        "stored_in_dynamodb": sorted(i["event_type"] for i in items),
    }
    RESULT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
