"""Experimentos E1–E5, E7 y E8 del plan. Cada resultado se mide sobre el stack real.

Uso (Docker encendido, sin demo corriendo):
    API_GATEWAY_URL=https://... python -m experiments.run [e1 e2 e3 e4 e5 e7]
Los resultados se guardan en experiments/results/.
"""
from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import paho.mqtt.client as mqtt

from shared.api_auth import api_key_headers
from shared.schemas.events import SensorReading
from shared.schemas.mqtt_topics import MqttTopics

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "experiments" / "results"
API = os.environ["API_GATEWAY_URL"].rstrip("/")
FOGS = {"fog-a": 8001, "fog-b": 8002, "fog-c": 8003}
MQTT_PORT = 18830


def compose(*args: str, api: str = API) -> None:
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True, capture_output=True,
                   env={**os.environ, "API_GATEWAY_URL": api})


def metrics(port: int) -> dict:
    return httpx.get(f"http://localhost:{port}/metrics", timeout=3).json()


def total(key: str) -> int:
    return sum(metrics(port)[key] for port in FOGS.values())


def wait_ready() -> None:
    for _ in range(100):
        try:
            if all(metrics(port)["mqtt_connected"] for port in FOGS.values()):
                time.sleep(1)
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError("El stack no arrancó")


def fresh_stack(api: str = API) -> None:
    compose("down", "-v", api=api)
    compose("up", "-d", api=api)
    wait_ready()


def mqtt_client() -> mqtt.Client:
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.connect("localhost", MQTT_PORT)
    client.loop_start()
    return client


def reading(building: str, room: str, metric: str, value: float, mode: str, trace: str | None = None) -> str:
    return SensorReading(
        trace_id=trace or str(uuid4()), building_id=building, room_id=room,
        sensor_id=f"{room}-{metric}", metric=metric, value=value, unit="u",
        fog_id=f"fog-{building.lower()}", mode=mode,
    ).to_json()


def percentiles(values: list[float]) -> dict:
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "mean_ms": round(statistics.mean(ordered), 1),
        "median_ms": round(statistics.median(ordered), 1),
        "p95_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], 1),
        "max_ms": round(ordered[-1], 1),
    }


def probe_latency(mode: str, trials: int) -> dict:
    """Tiempo desde publicar una lectura de 30 °C hasta recibir la orden de encender el AC."""
    client = mqtt_client()
    received: dict[str, float] = {}
    arrived = threading.Event()

    def on_message(_c, _u, msg):
        data = json.loads(msg.payload)
        if data.get("action") == "on":
            received[data["trace_id"]] = time.perf_counter()
            arrived.set()

    client.on_message = on_message
    client.subscribe("campus/building/A/room/A199/actuator/ac", qos=1)
    time.sleep(0.5)
    topic = MqttTopics.sensor_reading("A", "A199", "temperature")
    samples, lost = [], 0
    for trial in range(trials + 2):  # las dos primeras calientan las Lambdas
        client.publish(topic, reading("A", "A199", "temperature", 20, mode), qos=1)
        time.sleep(2.5)
        trace = str(uuid4())
        arrived.clear()
        start = time.perf_counter()
        client.publish(topic, reading("A", "A199", "temperature", 30, mode, trace), qos=1)
        arrived.wait(8)
        time.sleep(0.05)
        if trial < 2:
            continue
        if trace in received:
            samples.append((received[trace] - start) * 1000)
        else:
            lost += 1
    client.loop_stop()
    client.disconnect()
    return {**(percentiles(samples) if samples else {"n": 0}), "without_response": lost}


def e1() -> dict:
    fresh_stack()
    return {mode: probe_latency(mode, 30) for mode in ("fog-cloud", "cloud-only")}


def run_simulator(mode: str, seconds: int) -> None:
    process = subprocess.Popen(
        [sys.executable, "-m", "edge.simulator", "--mode", mode, "--seed", "42"],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(seconds)
    finally:
        process.terminate()
        process.wait(timeout=10)


def e2() -> dict:
    """Mismo escenario (semilla 42, 120 s) en los dos modos."""
    out = {}
    for mode in ("fog-cloud", "cloud-only"):
        fresh_stack()
        client, edge = mqtt_client(), {"messages": 0, "bytes": 0}

        def on_message(_c, _u, msg, edge=edge):
            edge["messages"] += 1
            edge["bytes"] += len(msg.payload)

        client.on_message = on_message
        client.subscribe("campus/building/+/room/+/sensor/+", qos=1)
        run_simulator(mode, 120)
        time.sleep(35)  # última ventana de agregación y vaciado
        client.loop_stop()
        out[mode] = {
            "edge_messages": edge["messages"], "edge_bytes": edge["bytes"],
            "cloud_requests": total("cloud_requests"), "cloud_bytes": total("cloud_bytes"),
        }
    a, b = out["fog-cloud"], out["cloud-only"]
    out["reduction_requests_pct"] = round(100 * (1 - a["cloud_requests"] / b["cloud_requests"]), 1)
    out["reduction_bytes_pct"] = round(100 * (1 - a["cloud_bytes"] / b["cloud_bytes"]), 1)
    return out


def e3() -> dict:
    """60 s sin enlace con AWS y luego reconexión."""
    unreachable = "http://10.255.255.1"
    fresh_stack(api=unreachable)
    simulator = threading.Thread(target=run_simulator, args=("fog-cloud", 60))
    simulator.start()
    time.sleep(10)
    latency = probe_latency("fog-cloud", 10)
    simulator.join()
    time.sleep(32)
    buffered = total("outbox_pending")
    commands = total("commands_emitted")

    start = time.monotonic()
    compose("up", "-d")  # recrea los Fog con la URL real; el volumen conserva el outbox
    wait_ready()
    pending = total("outbox_pending")
    while pending and time.monotonic() - start < 300:
        time.sleep(2)
        pending = total("outbox_pending")
    return {
        "local_latency_while_disconnected": latency,
        "commands_while_disconnected": commands,
        "events_buffered": buffered,
        "events_still_pending": pending,
        "drain_seconds_after_reconnect": round(time.monotonic() - start, 1),
    }


def e4() -> dict:
    """Mata fog-a cinco veces y mide la reasignación y el retorno."""
    fresh_stack(api="")
    simulator = threading.Thread(target=run_simulator, args=("fog-cloud", 170))
    simulator.start()
    time.sleep(10)
    takeover, recovery = [], []

    def wait_for(check, limit=40.0) -> float:
        start = time.monotonic()
        while time.monotonic() - start < limit:
            try:
                if check():
                    return round(time.monotonic() - start, 2)
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        raise RuntimeError("Tiempo agotado en failover")

    def owners() -> dict:
        nodes = httpx.get("http://localhost:8000/api/architecture", timeout=3).json()["nodes"]
        return {n["fog_id"]: n["buildings"] for n in nodes}

    for _ in range(5):
        subprocess.run(["docker", "kill", "campuspulse-fog-a"], check=True, capture_output=True)
        takeover.append(wait_for(
            lambda: any("A" in metrics(FOGS[f])["buildings"] for f in ("fog-b", "fog-c"))))
        time.sleep(4)
        subprocess.run(["docker", "start", "campuspulse-fog-a"], check=True, capture_output=True)
        recovery.append(wait_for(
            lambda: owners()["fog-a"] == ["A"]
            and not any("A" in metrics(FOGS[f])["buildings"] for f in ("fog-b", "fog-c"))))
        time.sleep(6)
    simulator.join()
    return {"takeover_seconds": takeover, "recovery_seconds": recovery,
            "takeover_mean_s": round(statistics.mean(takeover), 2),
            "takeover_max_s": max(takeover)}


def e5() -> dict:
    """Carga local (sin nube) con 48, 100, 500 y 1000 sensores cada 2 s durante 30 s."""
    normal = {"temperature": 22, "co2": 600, "occupancy": 10, "energy": 250}
    out = {}
    for sensors in (48, 100, 500, 1000):
        fresh_stack(api="")
        client = mqtt_client()
        targets = []
        for i in range(sensors):
            building = "ABC"[(i // 4) % 3]
            targets.append((building, f"{building}{200 + i // 12}", list(normal)[i % 4]))
        sent, stop = [0], threading.Event()

        def load():
            gap = 2.0 / sensors
            next_at, i, end = time.monotonic(), 0, time.monotonic() + 30
            while time.monotonic() < end:
                building, room, metric = targets[i % sensors]
                client.publish(MqttTopics.sensor_reading(building, room, metric),
                               reading(building, room, metric, normal[metric], "fog-cloud"), qos=1)
                sent[0] += 1
                i += 1
                next_at += gap
                time.sleep(max(0.0, next_at - time.monotonic()))

        thread = threading.Thread(target=load)
        thread.start()
        time.sleep(5)
        latency = probe_latency("fog-cloud", 10)
        thread.join()
        time.sleep(5)
        processed = total("readings_processed")
        client.loop_stop()
        probes = 24  # lecturas que añade la sonda de latencia
        out[str(sensors)] = {
            "sent": sent[0], "processed": processed - probes,
            "throughput_per_s": round((processed - probes) / 30, 1),
            "latency_under_load": latency,
        }
    return out


def e7() -> dict:
    """Idempotencia (mismo event_id dos veces) y rechazo de mensaje inválido en la nube."""
    event = json.loads(reading("A", "A101", "temperature", 22, "fog-cloud"))
    event["event_id"] = f"idem-{uuid4()}"
    codes = [httpx.post(f"{API}/v1/events", json=event, headers=api_key_headers(), timeout=15).status_code for _ in range(2)]
    time.sleep(20)
    items = httpx.get(f"{API}/v1/history", params={"building_id": "A", "trace_id": event["trace_id"],
                                                    "limit": 500}, headers=api_key_headers(), timeout=20).json()["items"]
    invalid = httpx.post(f"{API}/v1/events", json={"event_id": "x"}, headers=api_key_headers(), timeout=15)
    return {"responses_for_duplicate": codes,
            "records_stored": sum(i["event_id"] == event["event_id"] for i in items),
            "invalid_message_status": invalid.status_code}


if __name__ == "__main__":
    RESULTS.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[1:] or ["e1", "e2", "e3", "e4", "e5", "e7"]:
        print(f"== {name}", flush=True)
        try:
            result = {"run_at": datetime.now(timezone.utc).isoformat(), **globals()[name]()}
        except Exception as exc:  # un experimento fallido no detiene los demás
            print(f"FALLÓ {name}: {exc!r}", flush=True)
            continue
        (RESULTS / f"{name}.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result), flush=True)
    compose("down")
