/**
 * Experimento E5 — Prueba de carga escalonada (k6 ramp-up: 48 -> 100 -> 500 -> 1000 sensores).
 *
 * Evalúa escalabilidad de API Gateway + Lambda ingest + SQS + Lambda decisions/predictions
 * bajo incrementos progresivos de concurrencia.
 *
 * Uso:
 *   k6 run -e API_GATEWAY_URL=https://01sbh03cg5.execute-api.us-east-1.amazonaws.com experiments/load/k6_load.js
 */
import http from "k6/http";
import { check, sleep } from "k6";
import { Rate, Trend } from "k6/metrics";

const BASE_URL = (__ENV.API_GATEWAY_URL || "https://01sbh03cg5.execute-api.us-east-1.amazonaws.com").replace(/\/$/, "");
const ingestErrors = new Rate("ingest_errors");
const ingestLatency = new Trend("ingest_latency_ms");

export const options = {
  stages: [
    { duration: "30s", target: 48 },   // Línea base: 3 edificios x 4 aulas x 4 sensores
    { duration: "30s", target: 100 },  // Escala media
    { duration: "30s", target: 500 },  // Carga alta
    { duration: "30s", target: 1000 }, // Carga máxima objetivo
    { duration: "20s", target: 0 },    // Ramp-down ordenado
  ],
  thresholds: {
    http_req_failed: ["rate<0.02"],
    http_req_duration: ["p(95)<1500", "p(99)<3000"],
    ingest_errors: ["rate<0.02"],
  },
};

const BUILDINGS = ["A", "B", "C"];
const METRICS = [
  { name: "temperature", unit: "C", min: 20, max: 31 },
  { name: "co2", unit: "ppm", min: 450, max: 1300 },
  { name: "occupancy", unit: "people", min: 0, max: 40 },
  { name: "energy", unit: "W", min: 100, max: 950 },
];

export default function () {
  const building = BUILDINGS[__VU % BUILDINGS.length];
  const roomNum = ((__VU % 4) + 1).toString().padStart(2, "0");
  const roomId = `${building}-1${roomNum}`;
  const m = METRICS[__ITER % METRICS.length];
  const value = Number((m.min + Math.random() * (m.max - m.min)).toFixed(2));
  const eventId = `k6-load-${__VU}-${__ITER}-${Date.now()}`;

  const payload = JSON.stringify({
    event_id: eventId,
    trace_id: `trace-k6-${__VU}-${__ITER}`,
    event_type: "sensor_reading",
    building_id: building,
    room_id: roomId,
    sensor_id: `${roomId}-${m.name}`,
    metric: m.name,
    value,
    unit: m.unit,
    fog_id: `fog-${building.toLowerCase()}`,
    mode: "fog-cloud",
  });

  const res = http.post(`${BASE_URL}/v1/events`, payload, {
    headers: { "Content-Type": "application/json", "X-Trace-Id": `trace-k6-${__VU}-${__ITER}` },
  });

  const ok = check(res, {
    "status is 202": (r) => r.status === 202,
    "accepted is true": (r) => r.json("accepted") === true,
  });

  ingestErrors.add(!ok);
  ingestLatency.add(res.timings.duration);
  sleep(1);
}
