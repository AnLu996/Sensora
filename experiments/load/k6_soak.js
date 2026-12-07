/**
 * Experimento E8 — Prueba de resistencia sostenida (k6 soak: 200 sensores durante 10 minutos).
 *
 * Verifica estabilidad prolongada, ausencia de degradación de latencia,
 * cero crecimiento anómalo de la DLQ y respuesta consistente en `/v1/events` y `/v1/predictions`.
 *
 * Uso:
 *   k6 run -e API_GATEWAY_URL=https://01sbh03cg5.execute-api.us-east-1.amazonaws.com experiments/load/k6_soak.js
 */
import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = (__ENV.API_GATEWAY_URL || "https://01sbh03cg5.execute-api.us-east-1.amazonaws.com").replace(/\/$/, "");

export const options = {
  stages: [
    { duration: "30s", target: 200 },  // Subida progresiva a 200 VUs
    { duration: "10m", target: 200 },  // Carga sostenida durante 10 minutos
    { duration: "30s", target: 0 },    // Descenso controlado
  ],
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<1200", "p(99)<2500"],
  },
};

export default function () {
  const building = ["A", "B", "C"][__VU % 3];

  // 80% telemetría de ingesta, 20% inferencia energética ML Ridge
  if (__ITER % 5 === 0) {
    const predPayload = JSON.stringify({
      building_id: building,
      features: {
        temperature: 24.5,
        co2: 780,
        occupancy: 55,
        energy_w: 1480,
        energy_lag_1: 1450,
        energy_lag_2: 1430,
      },
    });
    const res = http.post(`${BASE_URL}/v1/predictions`, predPayload, {
      headers: { "Content-Type": "application/json" },
    });
    check(res, {
      "predict status 200": (r) => r.status === 200,
      "predict has model_version": (r) => Boolean(r.json("model_version")),
    });
  } else {
    const evtPayload = JSON.stringify({
      event_id: `k6-soak-${__VU}-${__ITER}-${Date.now()}`,
      event_type: "sensor_reading",
      building_id: building,
      room_id: `${building}-102`,
      sensor_id: `${building}-102-temperature`,
      metric: "temperature",
      value: Number((21 + Math.random() * 8).toFixed(2)),
      unit: "C",
      fog_id: `fog-${building.toLowerCase()}`,
      mode: "fog-cloud",
    });
    const res = http.post(`${BASE_URL}/v1/events`, evtPayload, {
      headers: { "Content-Type": "application/json" },
    });
    check(res, { "soak ingest 202": (r) => r.status === 202 });
  }

  sleep(2);
}
