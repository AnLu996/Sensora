"""Suite reproducible de experimentos E1, E2, E4 y verificación ML en vivo para CampusPulse.

Mide contra el stack real (Edge + Fog Docker + Control Plane + AWS API Gateway):
- E1: Latencia de decisión local en Fog vs Cloud-only (`POST /v1/decisions` en AWS).
- E2: Reducción de tráfico hacia AWS comparando lecturas procesadas en Fog vs eventos enviados a Cloud.
- E4 (opcional con `--run-failover`): Failover real deteniendo `campuspulse-fog-a`, midiendo
  el tiempo de detección y reasignación de edificio (< 15 s), y restaurando el contenedor.
- E6 (live): Verificación de inferencia ML Ridge v1.0.0 desde AWS vía Control Plane.

Uso:
    python experiments/run_e2e_benchmarks.py --run-failover
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fog.rules_engine import RulesEngine
from shared.schemas.events import SensorReading

DEFAULT_API_URL = os.environ.get(
    "API_GATEWAY_URL",
    "https://01sbh03cg5.execute-api.us-east-1.amazonaws.com",
).rstrip("/")
DEFAULT_CP_URL = "http://localhost:8000"
FOG_URLS = {
    "fog-a": "http://localhost:8001/metrics",
    "fog-b": "http://localhost:8002/metrics",
    "fog-c": "http://localhost:8003/metrics",
}
OUTPUT_PATH = PROJECT_ROOT / "experiments" / "results" / "e2e_benchmark_latest.json"


def _http_json(method: str, url: str, payload: dict[str, Any] | None = None, timeout: float = 15.0) -> tuple[int, dict[str, Any], float]:
    """Ejecuta una petición HTTP JSON y retorna `(status_code, body_dict, latency_ms)`."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    started = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return resp.status, json.loads(raw), elapsed_ms


def _percentile(values: list[float], p: float) -> float:
    """Calcula el percentil `p` (0..100) sobre una lista ordenada de muestras."""
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((p / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 3)


def run_e1_latency(api_url: str, samples: int = 20) -> dict[str, Any]:
    """E1: Compara latencia de evaluación local en Fog vs llamada síncrona Cloud-only en AWS."""
    engine = RulesEngine("fog-a")
    fog_latencies_ms: list[float] = []
    for i in range(samples):
        reading = SensorReading(
            building_id="A",
            room_id="A101",
            sensor_id="A101-temperature",
            metric="temperature",
            value=29.5 if i % 2 == 0 else 23.0,
            unit="C",
            fog_id="fog-a",
        )
        t0 = time.perf_counter()
        engine.evaluate(reading, now=float(i * 2))
        fog_latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    cloud_latencies_ms: list[float] = []
    # 1 petición de calentamiento para medir estado warm de Lambda
    _http_json(
        "POST",
        f"{api_url}/v1/decisions",
        {"building_id": "A", "room_id": "A101", "metric": "co2", "value": 1200.0},
    )
    for i in range(samples):
        status, body, elapsed_ms = _http_json(
            "POST",
            f"{api_url}/v1/decisions",
            {
                "building_id": "A",
                "room_id": "A101",
                "metric": "temperature",
                "value": 29.5 if i % 2 == 0 else 23.0,
            },
        )
        assert status == 200 and "evaluation_ms" in body
        cloud_latencies_ms.append(elapsed_ms)

    fog_avg = round(statistics.mean(fog_latencies_ms), 4)
    cloud_avg = round(statistics.mean(cloud_latencies_ms), 2)
    return {
        "samples": samples,
        "fog_local_ms": {
            "avg": fog_avg,
            "p50": _percentile(fog_latencies_ms, 50),
            "p95": _percentile(fog_latencies_ms, 95),
        },
        "cloud_only_aws_ms": {
            "avg": cloud_avg,
            "p50": _percentile(cloud_latencies_ms, 50),
            "p95": _percentile(cloud_latencies_ms, 95),
        },
        "speedup_factor": round(cloud_avg / max(fog_avg, 0.001), 1),
    }


def run_e2_traffic_reduction() -> dict[str, Any]:
    """E2: Consulta `/metrics` de los 3 nodos Fog y calcula la reducción real de tráfico hacia AWS."""
    per_node: dict[str, Any] = {}
    total_readings = 0
    total_cloud_events = 0

    for fog_id, url in FOG_URLS.items():
        try:
            _, data, _ = _http_json("GET", url, timeout=5.0)
            readings = int(data.get("readings_processed", 0))
            aggregates = int(data.get("aggregates_emitted", 0))
            anomalies = int(data.get("anomalies_emitted", 0))
            cloud_sent = aggregates + anomalies
            total_readings += readings
            total_cloud_events += cloud_sent
            per_node[fog_id] = {
                "readings_processed": readings,
                "aggregates_emitted": aggregates,
                "anomalies_emitted": anomalies,
                "outbox_pending": int(data.get("outbox_pending", 0)),
                "buildings": data.get("buildings", []),
            }
        except Exception as exc:
            per_node[fog_id] = {"error": str(exc)}

    reduction_pct = (
        round((1.0 - (total_cloud_events / total_readings)) * 100.0, 2)
        if total_readings > 0
        else 0.0
    )
    return {
        "total_edge_readings": total_readings,
        "total_events_sent_to_cloud": total_cloud_events,
        "traffic_reduction_pct": reduction_pct,
        "nodes": per_node,
    }


def run_e4_failover(cp_url: str, target_container: str = "campuspulse-fog-a") -> dict[str, Any]:
    """E4: Detiene `fog-a`, cronometra la detección/reasignación (< 15 s) y restaura `fog-a`."""
    _, before, _ = _http_json("GET", f"{cp_url}/api/architecture")
    epoch_before = int(before.get("epoch", 0))

    stop_started = time.perf_counter()
    subprocess.run(["docker", "stop", target_container], check=True, capture_output=True, text=True)

    detected_at: float | None = None
    reassigned_to: str | None = None
    epoch_after = epoch_before

    try:
        deadline = time.perf_counter() + 25.0
        while time.perf_counter() < deadline:
            time.sleep(0.5)
            _, arch, _ = _http_json("GET", f"{cp_url}/api/architecture")
            nodes = {n["fog_id"]: n for n in arch.get("nodes", [])}
            fog_a = nodes.get("fog-a", {})
            if fog_a.get("status") == "failed":
                detected_at = round(time.perf_counter() - stop_started, 2)
                epoch_after = int(arch.get("epoch", epoch_before))
                for candidate in ("fog-b", "fog-c"):
                    if "A" in nodes.get(candidate, {}).get("buildings", []):
                        reassigned_to = candidate
                        break
                break
    finally:
        # Restaurar siempre `campuspulse-fog-a` al finalizar la medición
        subprocess.run(["docker", "start", target_container], check=True, capture_output=True, text=True)

    # Esperar hasta 10 s para confirmar que `fog-a` vuelve a `online`
    recovered = False
    for _ in range(20):
        time.sleep(0.5)
        _, arch, _ = _http_json("GET", f"{cp_url}/api/architecture")
        nodes = {n["fog_id"]: n for n in arch.get("nodes", [])}
        if nodes.get("fog-a", {}).get("status") == "online":
            recovered = True
            break

    return {
        "target_container": target_container,
        "epoch_before": epoch_before,
        "epoch_after": epoch_after,
        "failover_detection_and_reassignment_seconds": detected_at,
        "reassigned_building_A_to": reassigned_to,
        "meets_sla_under_15s": detected_at is not None and detected_at < 15.0,
        "fog_a_recovered_online": recovered,
    }


def run_ml_live_check(cp_url: str) -> dict[str, Any]:
    """Verifica inferencia ML Ridge v1.0.0 en vivo desde AWS para los edificios A, B y C."""
    predictions: dict[str, Any] = {}
    for b in ("A", "B", "C"):
        status, body, latency_ms = _http_json("POST", f"{cp_url}/api/predictions", {"building_id": b})
        predictions[b] = {
            "status": status,
            "source": body.get("source"),
            "model_version": body.get("model_version"),
            "predicted_energy_w": body.get("predicted_energy_w"),
            "latency_ms": round(latency_ms, 2),
        }
    return predictions


def main() -> None:
    """Punto de entrada CLI: ejecuta los experimentos y guarda el JSON con resultados."""
    parser = argparse.ArgumentParser(description="Benchmarks E2E de CampusPulse (E1, E2, E4, ML)")
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    parser.add_argument("--cp-url", default=DEFAULT_CP_URL)
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--run-failover", action="store_true")
    args = parser.parse_args()

    results: dict[str, Any] = {
        "measured_at_utc": datetime.now(timezone.utc).isoformat(),
        "api_gateway_url": args.api_url,
        "E1_latency": run_e1_latency(args.api_url, samples=args.samples),
        "E2_traffic_reduction": run_e2_traffic_reduction(),
        "ML_live_predictions": run_ml_live_check(args.cp_url),
    }

    if args.run_failover:
        results["E4_fog_failover"] = run_e4_failover(args.cp_url)

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
    print(f"\nResultados guardados en: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
