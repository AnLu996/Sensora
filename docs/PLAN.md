# CampusPulse — Plan e implementación

> Documento único del equipo: arquitectura, estado del despliegue, checklist y setup.
> Última actualización: 2026-12-03 — Rushell Zavalaga

---

## Setup para el equipo

### Requisitos previos

| Herramienta | Versión mínima | Instalar |
|---|---|---|
| Python | 3.11+ | [python.org](https://python.org) |
| Git | 2.x | [git-scm.com](https://git-scm.com) |
| Terraform | 1.17+ | `winget install HashiCorp.Terraform` (Windows) |
| AWS CLI | 2.x | `winget install Amazon.AWSCLI` |
| Docker Desktop | 4.x | [docker.com](https://docker.com) |
| kubectl | 1.31 | `winget install Kubernetes.kubectl` |

### 1. Clonar y dependencias

```bash
git clone https://github.com/AnLu996/Sensora.git
cd Sensora
pip install -r requirements.txt
```

### 2. Variables de entorno

```bash
cp .env.example .env
```

Para trabajar contra la infraestructura ya desplegada en AWS Academy, edita `.env`:

```env
AWS_ENDPOINT_URL=
API_GATEWAY_URL=https://fensy11z89.execute-api.us-east-1.amazonaws.com/
EDGE_MODE=cloud-only
```

### 3. Credenciales AWS Academy

Las credenciales son temporales (~4 horas). Cada vez que se renueve el lab:

1. Abre el lab en [awsacademy.instructure.com](https://awsacademy.instructure.com)
2. Click en **AWS Details → AWS CLI** → copia el bloque
3. Pégalo en `~/.aws/credentials` (Linux/Mac) o `C:\Users\<usuario>\.aws\credentials` (Windows)

Verifica:
```bash
aws sts get-caller-identity
# Debe mostrar Account: 058264265206
```

### 4. Infraestructura AWS — ya desplegada

> **NO corras `terraform apply`. La infraestructura ya existe en la cuenta compartida.  
> Hacerlo crearía recursos duplicados (VPCs, colas, tablas, Lambdas).**

Los recursos activos en `us-east-1` (Account `058264265206`):

| Recurso | ID / URL |
|---|---|
| **API Gateway** | `https://fensy11z89.execute-api.us-east-1.amazonaws.com/` |
| **DynamoDB** | `campuspulse-events` |
| **SQS** | `campuspulse-events` |
| **SQS DLQ** | `campuspulse-events-dlq` |
| **VPC** | `vpc-09ed9c229d1fcf766` (10.0.0.0/16) |
| Public Subnet us-east-1a | `subnet-0b3743c2386a70888` |
| Public Subnet us-east-1b | `subnet-058457f84f1a8ebe6` |
| Private Subnet us-east-1a | `subnet-063ef4698785aee9b` |
| Private Subnet us-east-1b | `subnet-00488f0b18f9846bc` |
| NAT Gateway | `nat-0c77ff2303f115b02` |
| **SG ALB** | `sg-0e3aed0992183408d` |
| **SG EKS Nodes** | `sg-0de9334d0743b9a00` |
| **SG Lambda** | `sg-0126488ddaa1145f7` |
| **SG MQTT** | `sg-070bf74915393ba4a` |
| **ECR** `campuspulse/fog` | `058264265206.dkr.ecr.us-east-1.amazonaws.com/campuspulse/fog` |
| **ECR** `campuspulse/control-plane` | `058264265206.dkr.ecr.us-east-1.amazonaws.com/campuspulse/control-plane` |
| **VPC Endpoint** DynamoDB (Gateway) | `vpce-0ab752f447011c4c0` |
| **VPC Endpoint** SQS (Interface) | `vpce-0f7bd4d473724dd9d` |
| **VPC Endpoint** ECR API (Interface) | `vpce-06ae9139ad8b9fd65` |
| **VPC Endpoint** ECR DKR (Interface) | `vpce-07bd21b33eb2b6a28` |
| **VPC Endpoint** CloudWatch Logs (Interface) | `vpce-0a98104a92cd1f1be` |
| **SG VPC Endpoints** | `sg-0a09d7e0649c3f596` |
| **EKS Cluster** `campuspulse-academy` K8s 1.31 | `arn:aws:eks:us-east-1:058264265206:cluster/campuspulse-academy` |
| EKS Endpoint | `https://3A1F5459F5ED5C0665A909A168FEBB3C.gr7.us-east-1.eks.amazonaws.com` |
| **EKS Node Group** `campuspulse-academy-fog-nodes` t3.medium | ACTIVE (1–3 nodos) |
| EKS Add-on vpc-cni | `v1.22.4-eksbuild.14` |
| EKS Add-on kube-proxy | `v1.31.14-eksbuild.76` |
| EKS Add-on coredns | `v1.11.4-eksbuild.104` |
| Lambda ingest | `campuspulse-ingest-academy` |
| Lambda process | `campuspulse-process-academy` |
| Lambda query | `campuspulse-query-academy` |
| Lambda cloud-rules | `campuspulse-cloud-rules-academy` |
| Lambda predict | `campuspulse-predict-academy` |

Para solo consultar el estado:
```bash
cd infrastructure/terraform && terraform init && terraform output
```

Si necesitas añadir un módulo nuevo (Security Groups, EKS, etc.), coordina con Rushell antes de aplicar — el `terraform.tfstate` es local.

### 5. Correr el simulador Edge

```bash
docker compose -f docker-compose.mqtt.yml up -d
python -m edge.simulator --buildings 3 --rooms 4 --verbose

# Sin MQTT (solo stdout)
python -m edge.simulator --buildings 1 --rooms 2 --no-mqtt --verbose
```

### 6. Tests

```bash
pytest edge/tests/ -v --tb=short
```

---

## Arquitectura objetivo

```
EDGE (Python + Paho MQTT)
  └─ MQTT QoS 1 ──► FOG LAYER — EKS Cluster (K8s 1.31)
                      ├─ Deployment fog-a  (Building A)
                      ├─ Deployment fog-b  (Building B)
                      ├─ Deployment fog-c  (Building C)
                      ├─ HPA por CPU > 70%
                      ├─ Cluster Autoscaler (t3.medium, 1–3 nodes)
                      ├─ SQLite Outbox + reglas + heartbeat
                      └─ HTTPS → ALB → API Gateway (private subnet)
                                          └─ Lambda Ingest → SQS
                                                              └─ Lambda Process → DynamoDB
                                                                                  CloudWatch

CONTROL-PLANE (FastAPI + WebSockets) — EKS
  ├─ proxy SigV4 → Lambda Query
  ├─ coordinador failover Fog (epoch-based, < 15 s)
  └─ WS /ws/events ──► FRONTEND (Vue 3)

ML: Ridge local ──► coeficientes JSON ──► Lambda Predict
```

**IaC:** Terraform | **K8s:** 1.31 | **AWS:** us-east-1, LabRole (`058264265206`)

### Red (VPC)

```
VPC 10.0.0.0/16
├── Public  us-east-1a  10.0.1.0/24   → Internet Gateway
├── Public  us-east-1b  10.0.2.0/24   → Internet Gateway
│       └── NAT Gateway (EIP)
├── Private us-east-1a  10.0.10.0/24  → NAT (EKS nodes, Lambda)
└── Private us-east-1b  10.0.20.0/24  → NAT (EKS nodes, Lambda)
```

### Security Groups

| SG | Inbound | Outbound | Uso |
|---|---|---|---|
| `sg-alb` | 443 from 0.0.0.0/0 | 8000 to sg-eks-nodes | ALB |
| `sg-eks-nodes` | from sg-alb + self | todo | Worker nodes EKS |
| `sg-lambda` | (AWS managed) | 443 to VPC endpoints | Lambda |
| `sg-mqtt` | 1883/8883 from Edge | — | Broker MQTT |

### Autoscaling

| Componente | Mecanismo | Trigger | Rango |
|---|---|---|---|
| Lambda | Automático | Concurrencia | 0 → 1000 |
| Fog pods (HPA) | Horizontal Pod Autoscaler | CPU > 70% | 1 → 3 réplicas |
| EKS nodes (CA) | Cluster Autoscaler | Pods pendientes | 1 → 3 nodos |
| DynamoDB | On-demand | Automático | — |

### Principios AWS Well-Architected

| Pilar | Implementación |
|---|---|
| Reliability | DLQ 3 intentos, idempotencia ConditionExpression, failover Fog < 15s, EKS multi-AZ |
| Security | LabRole, SigV4, SGs least-privilege, VPC privada, VPC Endpoints |
| Performance | SQS batch=10, DynamoDB on-demand, Fog reduce 93% tráfico a Cloud, HPA |
| Cost | Log retention 3d, DynamoDB TTL 7d, NAT GW compartido, Cluster Autoscaler |
| Operations | CloudWatch dashboards + alarms, tags `Project=CampusPulse`, CI GitHub Actions |
| Sustainability | Agregación Fog reduce invocaciones Lambda ~12×, scale-to-zero Lambda |

---

## Checklist de implementación

### ✅ Completado

- [x] Shared schemas (9 tipos de evento Pydantic) + config + MQTT topics
- [x] Edge: simulator, publisher MQTT (exponential-backoff + failover), load generator, 6 anomaly scenarios
- [x] Edge: 10 pytest tests
- [x] Terraform módulos: IAM, DynamoDB, SQS, Lambda, API Gateway
- [x] Terraform módulo: **VPC** (subnets multi-AZ, IGW, NAT GW, route tables, tags EKS)
- [x] Cloud Lambda handlers (5 funciones — skeletons funcionales)
- [x] **Despliegue en AWS Academy** — VPC + subnets + NAT + DynamoDB + SQS + Lambda x5 + API Gateway
- [x] Fix: `enable_sqs_trigger` booleano para evitar count dinámico en Terraform
- [x] Fix: IAM policies solo en LocalStack (LabRole no tiene `iam:TagPolicy`)

### 🔧 Infraestructura — Terraform

- [x] `modules/security_groups/` — sg-alb, sg-eks-nodes, sg-eks-cluster, sg-lambda, sg-mqtt  ✅ **desplegado**
- [x] `modules/vpc_endpoints/` — DynamoDB (gateway), SQS, ECR API, ECR DKR, CloudWatch Logs (interface)  ✅ **desplegado**
- [x] `modules/ecr/` — repos `campuspulse/fog` y `campuspulse/control-plane`, lifecycle 5 imágenes  ✅ **desplegado**
- [x] `modules/eks/` — cluster K8s 1.31, node group t3.medium (private subnets x2 AZ), access API mode  ✅ **desplegado**
- [x] Lambda en VPC — `dynamic "vpc_config"` con sg-lambda + private subnets (todos los handlers)  ✅ **desplegado**

### 🌫️ Fog Layer — Python

- [ ] `fog/main.py` — entry point (FOG_ID, BUILDING_ID por env vars)
- [ ] `fog/mqtt_subscriber.py` — suscripción + validación Pydantic + dedup event_id
- [ ] `fog/rules_engine.py` — histéresis (CO₂>1000, Temp>28, vacía+100W, sin lecturas 10s)
- [ ] `fog/aggregator.py` — ventana 30s, promedio/max, emite sensor_aggregate
- [ ] `fog/outbox.py` — SQLite outbox con retry y backoff exponencial
- [ ] `fog/forwarder.py` — POST a API Gateway con SigV4 + ACK
- [ ] `fog/heartbeat.py` — publica fog_heartbeat cada 2s con epoch
- [ ] `fog/Dockerfile` — python:3.11-slim, non-root user
- [ ] `fog/tests/`

### ☸️ Kubernetes — manifests

- [ ] `k8s/namespace.yaml`
- [ ] `k8s/configmap-fog.yaml`
- [ ] `k8s/deployment-fog-{a,b,c}.yaml` — liveness/readiness probes
- [ ] `k8s/hpa-fog-{a,b,c}.yaml` — minReplicas=1, maxReplicas=3, CPU 70%
- [ ] `k8s/cluster-autoscaler.yaml` + RBAC
- [ ] `k8s/deployment-mqtt.yaml` + `service-mqtt-lb.yaml` (NLB :1883)
- [ ] `k8s/deployment-control-plane.yaml` + `ingress-control-plane.yaml` (ALB)
- [ ] `k8s/aws-load-balancer-controller.yaml`

### ☁️ Cloud Layer

- [ ] Lambda handlers completos (ingest, process, query, cloud-rules, predict)
- [ ] Lambda en VPC (sg + subnets)
- [ ] CloudWatch Alarms (DLQ depth, Lambda errors, p99 latency)
- [ ] `cloud/tests/` con moto

### 🎮 Control Plane

- [ ] `control-plane/main.py` — FastAPI
- [ ] Rutas: /api/campus, /api/architecture, /api/metrics, /api/health
- [ ] WebSocket /ws/events — broadcast
- [ ] Coordinador failover + proxy SigV4
- [ ] Dockerfile

### 🤖 ML

- [ ] `ml/generate_dataset.py` — datos sintéticos seed=42
- [ ] `ml/train.py` — Ridge 80/20 split temporal
- [ ] `ml/evaluate.py` — MAE, RMSE, R², baseline persistencia
- [ ] `ml/artifacts/model.json`

### 🧪 Tests y Experimentos

- [ ] `experiments/load/k6_load.js` — ramp-up 48→1000 sensores
- [ ] `experiments/load/k6_spike.js` — 0→1000 en 10s
- [ ] `experiments/load/k6_soak.js` — 200 sensores 10min
- [ ] Experimentos E1–E6 (latencia, tráfico, resiliencia, failover, escalabilidad, ML)

### 🖥️ Frontend + DevOps

- [ ] Frontend Vue 3 (Campus Overview, Architecture Live, Event Explorer, Experiment Lab)
- [ ] `docker-compose.yml` stack completo local
- [ ] `.github/workflows/ci.yml` + `deploy.yml`
- [ ] `README.md`

---

## Orden de implementación

```
1. Security Groups + VPC Endpoints   ← red completa
2. ECR + Fog Dockerfile              ← imagen antes del cluster
3. EKS cluster + node group          ← plataforma K8s
4. Fog Layer Python + K8s manifests  ← fog-a/b/c con HPA
5. Lambda en VPC                     ← conectar con VPC endpoints
6. Cloud functions completas         ← handlers + tests
7. Control Plane                     ← coordinador + WS
8. ML Pipeline                       ← dataset → train → evaluate
9. Stress tests (k6)                 ← E1–E8
10. Frontend                         ← dashboard
11. CI/CD                            ← GitHub Actions
```

---

## Reglas Fog (con histéresis)

| Condición | Acción |
|---|---|
| CO₂ > 1000 ppm sostenido | Activar ventilación |
| Temperatura > 28 °C | Activar climatización |
| Ocupación = 0 y consumo > 100 W sostenido | Apagar iluminación |
| Sin lecturas de sensor por 10 s | Alerta a Cloud |
| Cloud inaccesible | Outbox persistente; retry con backoff |

## Failover Fog

- Heartbeat cada 2s; coordinador declara fallo tras 6s sin heartbeat
- Reasignación de edificio al nodo de respaldo con nuevo epoch
- Meta: reasignación < 15s

## Experimentos planificados

| ID | Descripción | Herramienta |
|---|---|---|
| E1 | Latencia Cloud-only vs Fog-Cloud | measure.py |
| E2 | Tráfico AWS con y sin Fog | capture.py |
| E3 | Desconexión 60s + recovery buffer | disconnect.py |
| E4 | Failover Fog: detección + reasignación | fog_kill.py |
| E5 | Escalabilidad: 48/100/500/1000 sensores | k6 ramp-up |
| E6 | ML: MAE, RMSE, R² vs baseline | evaluate_live.py |
| E7 | Spike: 0→1000 sensores en 10s | k6 spike |
| E8 | Soak: 200 sensores 10min continuo | k6 soak |

---

## Troubleshooting

**Credenciales expiradas**
```
ExpiredTokenException
```
→ Regenera credenciales en el portal Academy (duran ~4h).

**iam:TagPolicy denegado**
```
AccessDenied: iam:TagPolicy
```
→ Ya resuelto — las políticas IAM solo se crean en LocalStack, no en Academy.

**Terraform state desincronizado**
```
Error: resource already exists
```
→ Alguien aplicó cambios sin sincronizar el state. Contacta a Rushell para importar el recurso existente con `terraform import`.  
→ **Nunca** corras `terraform destroy` sin coordinarlo con el equipo.
