# CampusPulse — Arquitectura del sistema

> Última actualización: 2026-12-03

---

## Diagrama general (flujo de datos)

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

---

## Diagrama de red — VPC

```mermaid
graph TB
    IGW[🌐 Internet Gateway]

    subgraph VPC["VPC — 10.0.0.0/16"]
        subgraph PUB_A["Public Subnet us-east-1a\n10.0.1.0/24"]
            NAT[NAT Gateway + EIP]
            ALB_A[ALB node]
        end
        subgraph PUB_B["Public Subnet us-east-1b\n10.0.2.0/24"]
            ALB_B[ALB node]
        end
        subgraph PRIV_A["Private Subnet us-east-1a\n10.0.10.0/24"]
            EKS_A[EKS Worker Node\nt3.medium]
            LAM_A[Lambda ENI]
        end
        subgraph PRIV_B["Private Subnet us-east-1b\n10.0.20.0/24"]
            EKS_B[EKS Worker Node\nt3.medium]
            LAM_B[Lambda ENI]
        end

        RT_PUB[Route Table Pública\n0.0.0.0/0 → IGW]
        RT_PRIV[Route Table Privada\n0.0.0.0/0 → NAT GW]

        EP_DDB["VPC Endpoint\nDynamoDB\n(Gateway — gratis)"]
        EP_SQS["VPC Endpoint\nSQS Interface"]
        EP_ECR_API["VPC Endpoint\nECR API Interface"]
        EP_ECR_DKR["VPC Endpoint\nECR DKR Interface"]
        EP_LOGS["VPC Endpoint\nCloudWatch Logs Interface"]
    end

    Internet([🌍 Internet]) --> IGW
    IGW <--> PUB_A & PUB_B
    NAT --> IGW
    PRIV_A & PRIV_B --> NAT
    LAM_A & LAM_B -->|"443 sin salir a internet"| EP_SQS & EP_DDB & EP_LOGS
    EKS_A & EKS_B -->|"pull imágenes ECR"| EP_ECR_API & EP_ECR_DKR

    RT_PUB -. asociada .-> PUB_A & PUB_B
    RT_PRIV -. asociada .-> PRIV_A & PRIV_B
    RT_PRIV -. gateway EP .-> EP_DDB
```

---

## Diagrama de Security Groups

```mermaid
graph LR
    EDGE_NET([Edge / Internet])
    
    subgraph SGs["Security Groups — desplegados en vpc-09ed9c229d1fcf766"]
        SG_ALB["sg-alb\nsg-0e3aed0992183408d\n✅ IN: 443/80 from 0.0.0.0/0\n✅ OUT: :8000 to sg-eks-nodes"]
        SG_EKS["sg-eks-nodes\nsg-0de9334d0743b9a00\n✅ IN: from sg-alb :8000\n✅ IN: self inter-nodo\n✅ IN: cluster :10250\n✅ OUT: todo"]
        SG_LAMBDA["sg-lambda\nsg-0126488ddaa1145f7\n✅ OUT: 443 to 10.0.0.0/16\n❌ IN: gestionado por AWS"]
        SG_MQTT["sg-mqtt\nsg-070bf74915393ba4a\n✅ IN: 1883 TCP from Edge\n✅ IN: 8883 TLS from Edge"]
        SG_EP["sg-vpc-endpoints\nsg-0a09d7e0649c3f596\n✅ IN: 443 from 10.0.0.0/16\n✅ OUT: todo"]
    end

    EDGE_NET -->|"HTTPS :443"| SG_ALB
    EDGE_NET -->|"MQTT :1883"| SG_MQTT
    SG_ALB -->|":8000"| SG_EKS
    SG_EKS -->|"inter-pod"| SG_EKS
    SG_LAMBDA -->|":443"| SG_EP
    SG_EP -->|"VPC Endpoints"| AWS_SERVICES([SQS · DynamoDB · ECR · Logs])
    SG_MQTT --> SG_EKS
```

---

## Diagrama de Kubernetes (EKS)

```mermaid
graph TB
    subgraph EKS["EKS Cluster campuspulse — K8s 1.31"]
        subgraph NS["Namespace: campuspulse"]
            subgraph FOG_A["Deployment: fog-a"]
                POD_A1[Pod fog-a\n:8000]
            end
            subgraph FOG_B["Deployment: fog-b"]
                POD_B1[Pod fog-b\n:8000]
            end
            subgraph FOG_C["Deployment: fog-c"]
                POD_C1[Pod fog-c\n:8000]
            end
            subgraph CP["Deployment: control-plane"]
                POD_CP[Pod control-plane\n:8000 HTTP + WS]
            end
            subgraph MQTTD["Deployment: mosquitto"]
                POD_MQ[Pod Mosquitto\n:1883]
            end

            HPA_A[HPA fog-a\nmin=1 max=3\nCPU>70%]
            HPA_B[HPA fog-b]
            HPA_C[HPA fog-c]
            CM[ConfigMap\nfog-config]
            SVC_FOG[Service fog-a/b/c\nClusterIP]
            SVC_MQ[Service mosquitto\nNLB :1883]
            ING[Ingress ALB\n/api /ws]

            HPA_A -. escala .-> FOG_A
            HPA_B -. escala .-> FOG_B
            HPA_C -. escala .-> FOG_C
            CM -. configura .-> FOG_A & FOG_B & FOG_C
            SVC_FOG --> FOG_A & FOG_B & FOG_C
            ING --> CP
        end

        subgraph NODES["Node Group: fog-nodes"]
            N1[t3.medium\nus-east-1a]
            N2[t3.medium\nus-east-1b]
        end

        CA[Cluster Autoscaler\nmin=1 max=3 nodes]
        CA -. añade/quita nodos .-> NODES
    end

    EDGE([Edge Simulator]) -->|"MQTT :1883"| SVC_MQ
    SVC_MQ --> POD_MQ
    POD_MQ --> SVC_FOG
    FOG_A & FOG_B & FOG_C -->|"HTTPS POST /v1/events"| APIGW([API Gateway AWS])
```

---

## Diagrama de flujo de un evento (E2E)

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
    LI->>LI: Validar payload
    LI->>SQS: SendMessage(body, dedup=event_id)
    LI-->>A: 202 Accepted {event_id}
    A-->>F: 202 OK
    SQS->>LP: TriggerBatch(size=10)
    LP->>DB: PutItem (ConditionExpression: attribute_not_exists)
    LP-->>SQS: ACK / ReportBatchItemFailures
    CP->>DB: Query (trace_id)
    CP->>UI: WebSocket broadcast {event}
    UI->>UI: Actualizar dashboard en tiempo real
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
| Cloud Storage | AWS DynamoDB | on-demand |
| Cloud API | AWS API Gateway HTTP v2 | — |
| Red | AWS VPC + Subnets + SGs | — |
| Registry | AWS ECR | — |
| IaC | Terraform | 1.17 |
| ML | Scikit-learn Ridge | — |
| Frontend | Vue 3 + TypeScript + Vite | — |
| Tests carga | k6 | — |
| CI/CD | GitHub Actions | — |
