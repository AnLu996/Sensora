# Prueba de conectividad Edge ↔ Fog → AWS Cloud

> Fecha: 2026-12-06  
> Rama: `feature/rushell-changes`

## 1. Objetivo

Comprobar con el menor consumo de recursos posible que:
1. **Edge ↔ Fog** se comunican en ambas direcciones vía Mosquitto (lecturas de sensores hacia Fog y comandos de actuadores de vuelta hacia Edge con `ActuatorAck`).
2. **Fog → AWS Cloud** envía eventos reales por red (`POST /v1/events`), recibe `202 Accepted` y vacía su outbox SQLite (`outbox_pending: 0`).

---

## 2. Contexto de las cuentas AWS revisadas

- **Cuenta compartida del repo (`058264265206`):** al momento de la prueba, el API Gateway registrado en el README (`https://fensy11z89.execute-api.us-east-1.amazonaws.com`) devolvió `HTTP 500 {"message":"Internal Server Error"}` tanto en `GET /v1/history?limit=1` como en `POST /v1/decisions`.
- **Cuenta Lab conectada en AWS CLI (`695597497048`, rol `voclabs`):** sin recursos desplegados en `us-east-1` y con restricciones IAM (`apigatewayv2:CreateApi`, `sqs:CreateQueue`, `dynamodb:CreateTable` e `iam:CreateRole` denegados), pero con permisos `ec2:*` habilitados.

---

## 3. Arquitectura de la prueba mínima realizada

Para validar la salida real hacia AWS sin desplegar servicios costosos ni modificar la cuenta compartida:

1. **Receptor temporal en AWS (`695597497048`):**
   - Instancia `t3.micro` (`i-08c515df63da4b69c`, Amazon Linux 2023) en la VPC por defecto.
   - Security Group temporal (`sg-02be6111f388f5ea5`) con puerto `8000/tcp` abierto únicamente a la IP pública de origen.
   - Servidor HTTP mínimo en Python exponiendo `GET /health`, `POST /v1/events` (`202 Accepted`) y `GET /received`.
2. **Stack Fog + Mosquitto en local (OrbStack):**
   - Levantado con `docker-compose.yml` (`campuspulse-mqtt`, `campuspulse-fog-a`, `campuspulse-fog-b`, `campuspulse-fog-c`).
   - Variables usadas: `API_GATEWAY_URL=http://<IP_PUBLICA_EC2>:8000` y `FOG_AGGREGATION_WINDOW=5`.
3. **Simulador Edge en local:**
   - Ejecutado con `3` edificios × `4` aulas (`48` sensores) durante ~6 segundos, forzando `31.0 °C` en el aula `A101` para disparar la regla de temperatura alta (`> 28 °C`).

---

## 4. Resultados observados

### Tests automatizados (`pytest`)
```bash
.venv/bin/python -m pytest edge/tests/ fog/tests/ -v --tb=short
```
- **21 passed** (`8` tests en `edge/tests/test_campus.py` y `13` tests en `fog/tests/`).

### Prueba en vivo Edge ↔ Fog (OrbStack)
- `fog-a` detectó la temperatura alta en `A101` y publicó el comando `ac -> on`.
- Edge recibió el comando, activó el actuador (`A101_AC: True`) y emitió confirmación (`EDGE_ACKS: 1`).
- Métricas reportadas por los 3 contenedores Fog (`/metrics`):
  - `fog-a`: `mqtt_connected: true`, `active_sensors: 16`, `readings_processed: 96`, `commands_emitted: 1`, `aggregates_emitted: 1`, `anomalies_emitted: 1`, `outbox_pending: 0`
  - `fog-b`: `mqtt_connected: true`, `active_sensors: 16`, `readings_processed: 96`, `commands_emitted: 0`, `aggregates_emitted: 1`, `anomalies_emitted: 0`, `outbox_pending: 0`
  - `fog-c`: `mqtt_connected: true`, `active_sensors: 16`, `readings_processed: 96`, `commands_emitted: 0`, `aggregates_emitted: 1`, `anomalies_emitted: 0`, `outbox_pending: 0`

### Prueba en vivo Fog → AWS Cloud (`GET /received` en EC2)
- Total recibido en AWS: **`5` eventos**
  - `anomaly_detected`: `1`
  - `actuator_command`: `1`
  - `sensor_aggregate`: `3` (uno por cada edificio `A`, `B`, `C`)
- Todos los nodos Fog limpiaron su outbox SQLite (`outbox_pending: 0`) tras recibir `202 Accepted` desde AWS.

---

## 5. Limpieza ejecutada

- **Local (OrbStack):** `docker compose down -v` eliminó los 4 contenedores, los 3 volúmenes y la red `sensora_default` (`docker ps` vacío).
- **AWS (`695597497048`):** la instancia `i-08c515df63da4b69c` fue terminada (`State: terminated`, ~2 minutos activa) y el Security Group `sg-02be6111f388f5ea5` fue eliminado.

---

## 6. Conclusión y alcance pendiente

- **Confirmado:** la comunicación **Edge ↔ Fog** y el envío **Fog → AWS** vía `POST /v1/events` con drenado del outbox SQLite funcionan correctamente.
- **Pendiente para validar contra el Cloud definitivo (`API Gateway → λ ingest → SQS → λ process → DynamoDB`):**
  1. Completar los skeletons de `cloud/functions/` (en especial retirar `MessageDeduplicationId=None` / `MessageGroupId=None` en `cloud/functions/ingest_handler/handler.py` y convertir `float` a `Decimal` para DynamoDB en `cloud/functions/process_handler/handler.py`).
  2. Si en el futuro se activa autorización IAM en `POST /v1/events` de API Gateway, montar credenciales AWS en los contenedores Fog para validar el firmado SigV4 de `fog/forwarder.py`.
