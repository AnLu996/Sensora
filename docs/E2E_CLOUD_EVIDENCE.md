# Evidencia E2E — Circuito Definitivo Edge → Fog → AWS Cloud → Control Plane → Frontend

> Fecha de verificación: `2026-12-07`  
> Cuenta AWS Academy desplegada: `266903886771` (`us-east-1`)  
> Rama integrada: `feature/aldochanges`  
> Fuente de datos crudos: `experiments/results/e2e_benchmark_latest.json`

---

## 1. Infraestructura AWS definitiva desplegada con Terraform

A diferencia de la prueba preliminar contra una instancia EC2 temporal (`docs/FOG_CLOUD_TEST.md`), esta validación cubre el **circuito productivo completo** desplegado mediante `infrastructure/terraform/` (**76 recursos activos**: 69 base + 7 alarmas CloudWatch):

| Recurso AWS | Identificador / Endpoint | Estado |
|---|---|---|
| **API Gateway HTTP v2** | `https://01sbh03cg5.execute-api.us-east-1.amazonaws.com/` | Activo |
| **VPC Multi-AZ** | `vpc-08e6fadbe139d934a` (`10.0.0.0/16`, 2 AZs) | Activo |
| **VPC Endpoints (5)** | DynamoDB (Gateway), SQS, ECR API, ECR DKR, CloudWatch Logs (Interface) | Activos |
| **Security Group Lambda** | `sg-0f559759487449075` (egress mínimo privilegio: `10.0.0.0/16` + prefix list DynamoDB `pl-02cd2c6b`) | Verificado |
| **Amazon SQS + DLQ** | `campuspulse-events` + `campuspulse-events-dlq` (redrive 3 intentos) | Activas |
| **Amazon DynamoDB** | `campuspulse-events` (PAY_PER_REQUEST, 2 GSIs, TTL 7 días) | Activa |
| **5 Funciones AWS Lambda** | `ingest`, `process`, `query`, `cloud-rules`, `predict` (Python 3.12 en VPC privada) | Verificadas E2E |
| **Amazon ECR (2 repos)** | `campuspulse/fog` y `campuspulse/control-plane` | Activos |
| **Amazon EKS (K8s 1.31)** | `campuspulse-academy` (2 nodos `t3.medium` multi-AZ en `Ready`) | Activo |
| **CloudWatch Alarms (7)** | `dlq-depth`, `ingest-p99-latency`, `lambda-errors-{ingest,process,query,cloud_rules,predict}` | Activas |

---

## 2. Verificación del circuito E2E en vivo

1. **Edge → MQTT → Fog (`fog-a`, `fog-b`, `fog-c`):** 48 sensores virtuales (3 edificios × 4 aulas × 4 métricas) publicando QoS 1.
2. **Fog → API Gateway → `ingest_handler` → SQS:** `POST /v1/events` responde `HTTP 202 Accepted` con `trace_id` propagado y atributos SQS.
3. **SQS → `process_handler` → DynamoDB:** consume lotes de hasta 10 mensajes, convierte `float` a `Decimal`, agrega `ttl` (7 días) y escribe idempotentemente con `ConditionExpression: attribute_not_exists(event_id)`.
4. **Control Plane → `query_handler` (`GET /v1/events/{id}` y `GET /v1/history`):** responde `"source": "cloud"` con eventos reales persistidos en DynamoDB.
5. **Control Plane → `predict_handler` (`POST /v1/predictions`):** responde `"source": "cloud"`, `"model_version": "1.0.0"` usando el modelo Ridge empaquetado (`cloud/functions/predict_handler/model.json`).
6. **Frontend Vue 3:** recibe WebSocket en vivo, muestra telemetría del gemelo digital, historial Cloud y verificación automática `cloud_verified` vía `/api/health`.

---

## 3. Resultados medidos de experimentos (`experiments/run_e2e_benchmarks.py`)

### E1 — Latencia: Fog local vs Cloud-only AWS (`20 muestras`)

| Modo de decisión | Promedio | p50 | p95 |
|---|---:|---:|---:|
| **Fog local** (`RulesEngine`) | **0.017 ms** | **0.018 ms** | **0.025 ms** |
| **Cloud-only AWS** (`POST /v1/decisions`) | **486.98 ms** | **418.06 ms** | **604.49 ms** |

**Hallazgo:** las reglas locales en Fog responden en menos de 1 ms frente a ~487 ms promedio (604 ms p95) en modo síncrono hacia AWS.

### E2 — Reducción de tráfico hacia AWS (agregación Fog 30 s)

| Nodo Fog | Lecturas procesadas (Edge) | Agregados emitidos | Anomalías emitidas | Outbox pendiente |
|---|---:|---:|---:|---:|
| `fog-a` | 29,280 | 118 | 91 | 2 |
| `fog-b` | 29,184 | 118 | 92 | 2 |
| `fog-c` | 29,616 | 117 | 92 | 0 |
| **Total** | **88,080** | **353** | **275** | **4** |

- **Eventos enviados a AWS:** `628` sobre `88,080` lecturas crudas.
- **Reducción real de tráfico a Cloud:** **`99.29%`** (superando el objetivo de 93%).

### E4 — Failover real de un nodo Fog (SLA < 15 s)

- **Acción:** `docker stop campuspulse-fog-a` seguido de monitoreo cada 0.5 s en `/api/architecture` y restauración con `docker start campuspulse-fog-a`.
- **Tiempo medido de detección y reasignación:** **`6.98 s`** (meta: `< 15 s` → ✅ cumplido).
- **Nodo de respaldo asignado:** **`fog-b`** asumió el Edificio A (`epoch: 395 → 398`).
- **Recuperación del primario:** `fog-a` volvió automáticamente a estado **`online`** tras reiniciar el contenedor.

### E6 — Modelo ML Ridge (evaluación temporal 80/20 + inferencia live en AWS)

| Métrica (2,421 muestras test temporal) | Ridge v1.0.0 | Baseline persistencia | Mejora |
|---|---:|---:|---:|
| **MAE** | **66.86 W** | 74.05 W | **+9.71%** |
| **RMSE** | **90.70 W** | 102.92 W | **+11.88%** |
| **R²** | **0.9863** | 0.9824 | — |

Inferencia live verificada contra `POST /api/predictions` (`source: "cloud"`, `model_version: "1.0.0"`):
- Edificio A: `952.26 W`
- Edificio B: `1488.60 W`
- Edificio C: `1204.65 W`

---

## 4. Calidad, pruebas automatizadas y CI/CD

- **Pruebas Python aisladas:** `63/63 passed` (`edge`: 11, `fog`: 13, `cloud` con `moto`: 27, `control-plane`: 9, `ml`: 3).
- **Pruebas Frontend:** `mobileEdgeSim.test.ts` ejecutado con `bun test` + `vue-tsc` + `vite build`.
- **CI/CD GitHub Actions:** workflow [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) ejecutado en verde (4/4 jobs: `Python Tests`, `Terraform Validate`, `Frontend Build & Type Check`, `Docker Build Check`) y workflow de despliegue [`.github/workflows/deploy.yml`](../.github/workflows/deploy.yml).
- **Scripts de carga `k6` listos:** `experiments/load/k6_load.js` (E5), `k6_spike.js` (E7) y `k6_soak.js` (E8).
