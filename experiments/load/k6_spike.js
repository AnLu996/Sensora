/**
 * Experimento E7 — Prueba de pico súbito (k6 spike: 0 -> 1000 sensores en 10 segundos).
 *
 * Mide la elasticidad de autoescalado de AWS Lambda (0 -> 1000 concurrencia),
 * estabilidad de API Gateway HTTP v2 y absorción de ráfagas por Amazon SQS.
 *
 * Uso:
 *   k6 run -e API_GATEWAY_URL=https://01sbh03cg5.execute-api.us-east-1.amazonaws.com experiments/load/k6_spike.js
 */
import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = (__ENV.API_GATEWAY_URL || "https://01sbh03cg5.execute-api.us-east-1.amazonaws.com").replace(/\/$/, "");

export const options = {
  stages: [
    { duration: "10s", target: 1000 }, // Pico brusco 0 -> 1000 VUs en 10 s
    { duration: "30s", target: 1000 }, // Sostener ráfaga máxima
    { duration: "10s", target: 0 },    // Retorno abrupto a 0
  ],
  thresholds: {
    http_req_failed: ["rate<0.05"],
    http_req_duration: ["p(99)<4000"],
  },
};

export default function () {
  const building = ["A", "B", "C"][__VU % 3];
  const payload = JSON.stringify({
    event_id: `k6-spike-${__VU}-${__ITER}-${Date.now()}`,
    event_type: "sensor_reading",
    building_id: building,
    room_id: `${building}-101`,
    sensor_id: `${building}-101-co2`,
    metric: "co2",
    value: Number((500 + Math.random() * 900).toFixed(2)),
    unit: "ppm",
    fog_id: `fog-${building.toLowerCase()}`,
    mode: "cloud-only",
  });

  const res = http.post(`${BASE_URL}/v1/events`, payload, {
    headers: { "Content-Type": "application/json" },
  });

  check(res, { "spike status 202": (r) => r.status === 202 });
  sleep(0.5);
}
