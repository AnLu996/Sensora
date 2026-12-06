# CampusPulse

> Sistema IoT de monitoreo inteligente de campus universitario — arquitectura Edge → Fog → Cloud sobre AWS.

![AWS](https://img.shields.io/badge/AWS-Academy-orange?logo=amazon-aws)
![Terraform](https://img.shields.io/badge/IaC-Terraform-7B42BC?logo=terraform)
![Kubernetes](https://img.shields.io/badge/K8s-1.31-326CE5?logo=kubernetes)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python)
![Account](https://img.shields.io/badge/Account-058264265206-lightgrey)

---

## Tabla de contenidos

- [Arquitectura](#arquitectura)
- [Stack tecnológico](#stack-tecnológico)
- [Setup para el equipo](#setup-para-el-equipo)
- [Infraestructura desplegada](#infraestructura-desplegada)
- [Autoscaling y Well-Architected](#autoscaling-y-well-architected)
- [Checklist de implementación](#checklist-de-implementación)
- [Reglas Fog y failover](#reglas-fog-y-failover)
- [Experimentos planificados](#experimentos-planificados)
- [Troubleshooting](#troubleshooting)

---

## Arquitectura

> **Modo actual (Fog en local):** la capa **Fog** (`fog-a`, `fog-b`, `fog-c`) y el broker **Mosquitto** corren **en contenedores locales** (`docker-compose.yml`, compatible con Docker Desktop y OrbStack). La integración con **Cloud** (envío real desde Fog hacia AWS API Gateway y/o despliegue opcional de Fog en EKS/ECR) está contemplada en la arquitectura, pero es **opcional y aún no está realizada ni probada**.

```mermaid
flowchart TD
    subgraph EDGE["🏢 Edge — Edificios del campus"]
        S1[Sensor Temperatura]
        S2[Sensor CO₂]
        S3[Sensor Ocupación]
        S4[Sensor Energía]
        ACT[Actuadores\nVentilación · AC · Iluminación]
        SIM[edge/simulator.py]
        S1 & S2 & S3 & S4 --> SIM
        SIM --> ACT
    end

    subgraph MQTT["📡 Broker MQTT\nMosquitto :1883"]
        TOPIC["campus/building/{A,B,C}/\nroom/{id}/sensor/{metric}"]
    end

    subgraph FOG["🌫️ Fog Layer — EKS Cluster (K8s 1.31)"]
        direction TB
        FA[fog-a\nBuilding A]
        FB[fog-b\nBuilding B]
        FC[fog-c\nBuilding C]
        HPA[HPA\nCPU > 70%]
        HB[Heartbeat\ncada 2s]
        RULES[Rules Engine\nhistéresis]
        AGG[Aggregator\nventana 30s]
        OUTBOX[SQLite Outbox\nretry + backoff]
        FA & FB & FC --> RULES
        FA & FB & FC --> AGG
        AGG --> OUTBOX
        HPA -. escala .-> FA & FB & FC
        HB -. monitorea .-> FA & FB & FC
    end

    subgraph AWS["☁️ AWS — us-east-1"]
        subgraph VPC["VPC 10.0.0.0/16"]
            subgraph PUBLIC["Public Subnets\n10.0.1.0/24 · 10.0.2.0/24"]
                ALB[ALB\nIngress]
                NAT[NAT Gateway\n+ EIP]
            end
            subgraph PRIVATE["Private Subnets\n10.0.10.0/24 · 10.0.20.0/24"]
                APIGW[API Gateway\nHTTP v2]
                LI[λ ingest]
                LP[λ process]
                LQ[λ query]
                LR[λ cloud-rules]
                LPR[λ predict]
            end
        end
        SQS[(SQS Queue\n+ DLQ)]
        DDB[(DynamoDB\ncampuspulse-events)]
        CW[CloudWatch\nLogs + Alarms]
        ECR[ECR\nFog image]
    end

    subgraph CP["🎮 Control Plane — FastAPI + WS"]
        COORD[Coordinador\nfailover Fog]
        WS[WebSocket\n/ws/events]
        PROXY[Proxy SigV4\n→ Lambda Query]
    end

    subgraph FE["🖥️ Frontend — Vue 3"]
        UI1[Campus Overview]
        UI2[Architecture Live]
        UI3[Event Explorer]
        UI4[Experiment Lab]
    end

    SIM -- "MQTT QoS 1" --> TOPIC
    TOPIC --> FA & FB & FC
    OUTBOX -- "HTTPS POST\n/v1/events" --> APIGW
    APIGW --> LI
    LI --> SQS
    SQS -- "trigger batch=10" --> LP
    LP -- "idempotente\nConditionExpression" --> DDB
    LQ & LR & LPR --> DDB
    LI & LP & LQ --> CW
    ECR -. pull imagen .-> FA & FB & FC
    ALB --> APIGW
    COORD -- "WebSocket" --> WS
    WS --> UI1 & UI2 & UI3 & UI4
    PROXY --> LQ
```

### Red — VPC y VPC Endpoints

```mermaid
graph TB
    IGW[🌐 Internet Gateway]

    subgraph VPC["VPC — 10.0.0.0/16  (vpc-09ed9c229d1fcf766)"]
        subgraph PUB_A["Public us-east-1a · 10.0.1.0/24"]
            NAT[NAT Gateway + EIP]
            ALB_A[ALB node]
        end
        subgraph PUB_B["Public us-east-1b · 10.0.2.0/24"]
            ALB_B[ALB node]
        end
        subgraph PRIV_A["Private us-east-1a · 10.0.10.0/24"]
            EKS_A[EKS Worker Node\nt3.medium]
            LAM_A[Lambda ENI]
        end
        subgraph PRIV_B["Private us-east-1b · 10.0.20.0/24"]
            EKS_B[EKS Worker Node\nt3.medium]
            LAM_B[Lambda ENI]
        end

        EP_DDB["VPC Endpoint DynamoDB\n(Gateway — gratis)"]
        EP_SQS["VPC Endpoint SQS\n(Interface)"]
        EP_ECR_API["VPC Endpoint ECR API\n(Interface)"]
        EP_ECR_DKR["VPC Endpoint ECR DKR\n(Interface)"]
        EP_LOGS["VPC Endpoint CloudWatch Logs\n(Interface)"]
    end

    Internet([🌍 Internet]) --> IGW
    IGW <--> PUB_A & PUB_B
    NAT --> IGW
    PRIV_A & PRIV_B --> NAT
    LAM_A & LAM_B -->|"443 sin salir a internet"| EP_SQS & EP_DDB & EP_LOGS
    EKS_A & EKS_B -->|"pull imágenes ECR"| EP_ECR_API & EP_ECR_DKR
```

### Flujo de un evento (E2E)

```mermaid
sequenceDiagram
    participant E as Edge Simulator
    participant M as MQTT Broker
    participant F as Fog Node (K8s)
    participant A as API Gateway
    participant LI as λ ingest
    participant SQS as SQS Queue
    participant LP as λ process
    participant DB as DynamoDB
    participant CP as Control Plane
    participant UI as Frontend

    E->>M: PUBLISH campus/building/A/room/01/sensor/temperature {value:24.5}
    M->>F: DELIVER (QoS 1)
    F->>F: Validar + agregar (ventana 30s)
    F->>F: Aplicar reglas (temp > 28°C?)
    F->>A: POST /v1/events {event_id, event_type, value, trace_id}
    A->>LI: invoke(event)
    LI->>SQS: SendMessage(body, dedup=event_id)
    LI-->>A: 202 Accepted {event_id}
    SQS->>LP: TriggerBatch(size=10)
    LP->>DB: PutItem (ConditionExpression: attribute_not_exists)
    LP-->>SQS: ACK / ReportBatchItemFailures
    CP->>DB: Query (trace_id)
    CP->>UI: WebSocket broadcast {event}
```

---

## Stack tecnológico

| Capa | Tecnología | Versión |
|---|---|---|
| Edge | Python + Paho MQTT | 3.11+ / 2.1 |
| Fog | Python + FastAPI + SQLite | 3.11+ |
| Contenedores | Docker + K8s (EKS) | 1.31 |
| Cloud Compute | AWS Lambda | Python 3.12 |
| Cloud Messaging | AWS SQS + DLQ | — |
| Cloud Storage | AWS DynamoDB on-demand | — |
| Cloud API | AWS API Gateway HTTP v2 | — |
| Registry | AWS ECR | — |
| IaC | Terraform | 1.17+ |
| ML | Scikit-learn Ridge | — |
| Frontend | Vue 3 + TypeScript + Vite | — |
| Tests de carga | k6 | — |
| CI/CD | GitHub Actions | — |

---

## Setup para el equipo

### Requisitos previos

| Herramienta | Versión mínima | Instalar |
|---|---|---|
| Python | 3.11+ | [python.org](https://python.org) |
| Git | 2.x | [git-scm.com](https://git-scm.com) |
| Terraform | 1.17+ | `winget install HashiCorp.Terraform` |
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

Para trabajar contra la infraestructura ya desplegada, edita `.env`:

```env
AWS_ENDPOINT_URL=
API_GATEWAY_URL=https://fensy11z89.execute-api.us-east-1.amazonaws.com/
EDGE_MODE=cloud-only
```

### 3. Credenciales AWS Academy

Las credenciales son temporales (~4 horas). Cuando se renueven:

1. Abre el lab en [awsacademy.instructure.com](https://awsacademy.instructure.com)
2. Click en **AWS Details → AWS CLI** → copia el bloque
3. Pégalo en `~/.aws/credentials` (Linux/Mac) o `C:\Users\<usuario>\.aws\credentials` (Windows)

```bash
aws sts get-caller-identity
# Debe mostrar Account: 058264265206
```

### 4. Correr el stack local (Mosquitto + Fog + Edge)

Funciona con **Docker Desktop** o **OrbStack** (en modo local, sin enviar aún a AWS):

```bash
# Levantar Mosquitto + fog-a, fog-b, fog-c en contenedores locales
docker compose up -d --build

# Ver métricas locales de cada nodo Fog
curl http://localhost:8001/metrics   # fog-a (8002=fog-b, 8003=fog-c)

# Correr el simulador Edge (envía lecturas y ejecuta comandos de vuelta de Fog)
python -m edge.simulator --buildings 3 --rooms 4 --verbose

# Solo Mosquitto (si corres fog.main directo con Python)
docker compose -f docker-compose.mqtt.yml up -d
python -m fog.main --fog-id fog-a --building A --no-cloud --verbose

# Sin MQTT (solo stdout)
python -m edge.simulator --buildings 1 --rooms 2 --no-mqtt --verbose
```

### 5. Tests

```bash
python -m pytest edge/tests/ fog/tests/ -v --tb=short
```

---

## Infraestructura desplegada

> **No corras `terraform apply`.** La infraestructura ya existe en la cuenta compartida. Hacerlo crearía recursos duplicados. Solo Rushell gestiona el estado Terraform.

Recursos activos en `us-east-1` (Account `058264265206`):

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
| **SG VPC Endpoints** | `sg-0a09d7e0649c3f596` |
| **ECR** `campuspulse/fog` | `058264265206.dkr.ecr.us-east-1.amazonaws.com/campuspulse/fog` |
| **ECR** `campuspulse/control-plane` | `058264265206.dkr.ecr.us-east-1.amazonaws.com/campuspulse/control-plane` |
| **VPC Endpoint** DynamoDB (Gateway) | `vpce-0ab752f447011c4c0` |
| **VPC Endpoint** SQS (Interface) | `vpce-0f7bd4d473724dd9d` |
| **VPC Endpoint** ECR API (Interface) | `vpce-06ae9139ad8b9fd65` |
| **VPC Endpoint** ECR DKR (Interface) | `vpce-07bd21b33eb2b6a28` |
| **VPC Endpoint** CloudWatch Logs (Interface) | `vpce-0a98104a92cd1f1be` |
| **EKS Cluster** `campuspulse-academy` K8s 1.31 | `arn:aws:eks:us-east-1:058264265206:cluster/campuspulse-academy` |
| EKS API Endpoint | `https://3A1F5459F5ED5C0665A909A168FEBB3C.gr7.us-east-1.eks.amazonaws.com` |
| **EKS Node Group** `campuspulse-academy-fog-nodes` | t3.medium · 1–3 nodos · ACTIVE |
| EKS Add-on vpc-cni | `v1.22.4-eksbuild.14` |
| EKS Add-on kube-proxy | `v1.31.14-eksbuild.76` |
| EKS Add-on coredns | `v1.11.4-eksbuild.104` |
| Lambda ingest | `campuspulse-ingest-academy` |
| Lambda process | `campuspulse-process-academy` |
| Lambda query | `campuspulse-query-academy` |
| Lambda cloud-rules | `campuspulse-cloud-rules-academy` |
| Lambda predict | `campuspulse-predict-academy` |

Para consultar el estado actual:

```bash
cd infrastructure/terraform
terraform init
terraform output
```

---

## Autoscaling y Well-Architected

### Autoscaling

| Componente | Mecanismo | Trigger | Rango |
|---|---|---|---|
| Lambda | Automático | Concurrencia | 0 → 1000 |
| Fog pods (HPA) | Horizontal Pod Autoscaler | CPU > 70% | 1 → 3 réplicas |
| EKS nodes (CA) | Cluster Autoscaler | Pods pendientes | 1 → 3 nodos |
| DynamoDB | On-demand | Automático | — |

### AWS Well-Architected

| Pilar | Implementación |
|---|---|
| Reliability | DLQ 3 intentos, idempotencia `ConditionExpression`, failover Fog < 15s, EKS multi-AZ |
| Security | LabRole, SigV4, SGs least-privilege, VPC privada, 5 VPC Endpoints |
| Performance | SQS batch=10, DynamoDB on-demand, Fog reduce 93% tráfico a Cloud, HPA |
| Cost | Log retention 3d, DynamoDB TTL 7d, NAT GW compartido, Cluster Autoscaler |
| Operations | CloudWatch logs + alarms, tags `Project=CampusPulse`, CI GitHub Actions |
| Sustainability | Agregación Fog reduce invocaciones Lambda ~12×, scale-to-zero Lambda |

---

## Checklist de implementación

### ✅ Infraestructura desplegada

- [x] Shared schemas (9 tipos de evento Pydantic) + config + MQTT topics
- [x] Edge: simulator, publisher MQTT (exponential-backoff + failover), load generator, 6 anomaly scenarios
- [x] Edge: 10 pytest tests
- [x] Terraform: IAM, DynamoDB, SQS, Lambda x5, API Gateway
- [x] Terraform: VPC (subnets multi-AZ, IGW, NAT GW, route tables, tags EKS)
- [x] Terraform: Security Groups (sg-alb, sg-eks-nodes, sg-eks-cluster, sg-lambda, sg-mqtt)
- [x] Terraform: VPC Endpoints (DynamoDB gateway + SQS, ECR API, ECR DKR, CloudWatch Logs interface)
- [x] Terraform: ECR — repos `campuspulse/fog` y `campuspulse/control-plane`
- [x] Terraform: EKS cluster K8s 1.31 + node group t3.medium + add-ons vpc-cni/coredns/kube-proxy
- [x] Lambda en VPC — sg-lambda + private subnets + VPC endpoints

### 🌫️ Fog Layer — local completado (integración Cloud opcional pendiente)

> **Estado:** Fog corre en local mediante `docker-compose.yml` (Docker / OrbStack) guardando eventos en su outbox SQLite. La conexión e integración real hacia Cloud (API Gateway / ECR / EKS) es **opcional y aún no se ha realizado**.

- [x] `fog/mqtt_subscriber.py` — suscripción + validación Pydantic + dedup
- [x] `fog/rules_engine.py` — histéresis (CO₂, Temp, Ocupación, timeout sensor)
- [x] `fog/aggregator.py` — ventana 30s, promedio/max
- [x] `fog/outbox.py` — SQLite outbox con retry y backoff exponencial
- [x] `fog/forwarder.py` — POST a API Gateway con SigV4 (listo en código; sin probar contra AWS real)
- [x] `fog/heartbeat.py` — publica fog_heartbeat cada 2s
- [x] `fog/main.py` — entrypoint FastAPI (`/health`, `/metrics`) + modo `--no-cloud`
- [x] `fog/Dockerfile` — `python:3.11-slim`, non-root (`foguser`)
- [x] `docker-compose.yml` — stack local Mosquitto + `fog-a`, `fog-b`, `fog-c`
- [x] `fog/tests/` — 13 pytest tests + circuito de vuelta Edge (`ActuatorCommand` → `ActuatorAck`)
- [ ] *(Opcional)* Probar envío real de `fog/forwarder.py` hacia AWS API Gateway (integración Cloud no realizada)
- [ ] *(Opcional)* Push imagen a ECR `campuspulse/fog`

### ☸️ Kubernetes — pendiente (opcional si Fog corre en local)

- [ ] `k8s/namespace.yaml`
- [ ] `k8s/deployment-fog-{a,b,c}.yaml` + liveness/readiness probes
- [ ] `k8s/hpa-fog-{a,b,c}.yaml` — CPU 70%, min=1 max=3
- [ ] `k8s/cluster-autoscaler.yaml` + RBAC
- [ ] `k8s/deployment-mqtt.yaml` + NLB service
- [ ] `k8s/deployment-control-plane.yaml` + ALB ingress

### ☁️ Cloud + ML + Tests

- [ ] Lambda handlers completos + `cloud/tests/` con moto
- [ ] CloudWatch Alarms (DLQ depth, Lambda errors, p99 latency)
- [ ] ML Ridge: generate dataset → train → evaluate → `artifacts/model.json`
- [ ] k6 stress tests: load (48→1000), spike (0→1000 en 10s), soak (200s · 10min)
- [ ] Frontend Vue 3 (Campus Overview, Architecture Live, Event Explorer, Experiment Lab)
- [ ] CI/CD — GitHub Actions `ci.yml` + `deploy.yml`

---

## Reglas Fog y failover

| Condición | Acción |
|---|---|
| CO₂ > 1000 ppm sostenido | Activar ventilación |
| Temperatura > 28 °C | Activar climatización |
| Ocupación = 0 y consumo > 100 W sostenido | Apagar iluminación |
| Sin lecturas de sensor por 10 s | Alerta a Cloud |
| Cloud inaccesible | Outbox persistente con retry y backoff |

**Failover:** Heartbeat cada 2s. El coordinador declara fallo tras 6s sin heartbeat y reasigna el edificio a un nodo de respaldo con nuevo epoch. Meta: reasignación < 15s.

---

## Experimentos planificados

| ID | Descripción | Herramienta |
|---|---|---|
| E1 | Latencia Cloud-only vs Fog-Cloud | `measure.py` |
| E2 | Tráfico AWS con y sin Fog | `capture.py` |
| E3 | Desconexión 60s + recovery buffer | `disconnect.py` |
| E4 | Failover Fog: detección + reasignación | `fog_kill.py` |
| E5 | Escalabilidad: 48 / 100 / 500 / 1000 sensores | k6 ramp-up |
| E6 | ML: MAE, RMSE, R² vs baseline persistencia | `evaluate_live.py` |
| E7 | Spike: 0 → 1000 sensores en 10s | k6 spike |
| E8 | Soak: 200 sensores durante 10 min | k6 soak |

---

## Troubleshooting

**Credenciales expiradas**
```
ExpiredTokenException
```
→ Regenera credenciales en el portal Academy (duran ~4h).

**`iam:TagPolicy` denegado**
```
AccessDenied: iam:TagPolicy
```
→ Ya resuelto — las políticas IAM solo se crean en LocalStack, no en Academy.

**Terraform state desincronizado**
```
Error: resource already exists
```
→ Coordina con Rushell para importar el recurso con `terraform import`.
→ **Nunca** corras `terraform destroy` sin coordinarlo con el equipo.

**kubectl no conecta al cluster**
```bash
aws eks update-kubeconfig --region us-east-1 --name campuspulse-academy
kubectl get nodes
```

---

> Última actualización: 2026-12-03 — Rushell Zavalaga
