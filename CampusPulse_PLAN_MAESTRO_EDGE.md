# CampusPulse — Plan maestro y guía de implementación Edge

**Proyecto:** Diseño y evaluación experimental de una arquitectura distribuida Edge–Fog–Serverless para el monitoreo resiliente de infraestructura universitaria.  
**Curso:** Cloud Computing / AWS Academy Cloud Architecting [195326], EPCC–UNSA.  
**Equipo:** 5 integrantes. **Alcance:** avanzado; sensores y actuadores virtuales.  
**Cronograma original:** 29 de noviembre–5 de diciembre de 2026.  
**Consolidación:** 6 de diciembre de 2026. La fecha original de entrega ya pasó; no se presupone una prórroga ni que las tareas estén terminadas.

> Este documento reúne el plan maestro, el trabajo guiado del Edge & Simulation Engineer y la propuesta integral de interfaz. El código propuesto en las conversaciones y los resultados ilustrativos no constituyen evidencias de ejecución. Marcar tareas únicamente después de verificar su funcionamiento.

## 1. Objetivos y alcance

Campus experimental inspirado en la UNSA, no representación de sus instalaciones reales. Se propone observar y controlar ambientes virtuales y demostrar dónde se procesa cada dato, con qué costo y cómo se recupera el sistema ante fallos.

- 3 edificios (A, B, C), 4 aulas por edificio, 12 aulas.
- 4 sensores por aula: temperatura (°C), CO₂ (ppm), ocupación (personas), potencia eléctrica (W). Total: 48 sensores.
- 3 actuadores por aula: ventilación, climatización e iluminación. Total: 36.
- 3 nodos Fog, muestreo cada 2 s y agregación cada 30 s, configurables.
- Modos Cloud-only y Fog-Cloud, trazabilidad, IaC, CI/CD, failover y ML.
- Escalamiento experimental a 100, 500 y 1 000 sensores, limitado por capacidad y créditos.
- Sin dependencia de EKS, Kubernetes, GitHub de pago ni hardware físico.

**Pregunta experimental:** ¿En qué medida Fog-Cloud mejora la latencia de actuación, el tráfico hacia AWS y la continuidad operativa respecto a Cloud-only? Evaluar también sus costos y complejidad local.

Prioridad P0: simulación, MQTT bidireccional, Fog autónomo, AWS real, dashboard, recuperación y comparación. P1: trazas, IaC, CI, failover, ML y reportes. P2: despliegue remoto del frontend. No sacrificar P0 por P1.

## 2. Arquitectura y tecnologías

```mermaid
flowchart TD
  subgraph E[Edge — Campus virtual]
    A[Edificio A]
    B[Edificio B]
    C[Edificio C]
    ACT[Actuadores virtuales]
  end
  subgraph F[Fog — Red local]
    MA[Broker A] --> FA[Fog A]
    MB[Broker B] --> FB[Fog B]
    MC[Broker C] --> FC[Fog C]
    FA --> OA[(Outbox A)]
    FB --> OB[(Outbox B)]
    FC --> OC[(Outbox C)]
    CO[Coordinador de failover]
    CO -.-> FA & FB & FC
  end
  A --> MA
  B --> MB
  C --> MC
  FA --> MA --> ACT
  FB --> MB --> ACT
  FC --> MC --> ACT
  subgraph AWS[AWS Serverless]
    API[API Gateway] --> LI[Lambda Ingest] --> SQ[SQS] --> LW[Lambda Worker] --> DB[(DynamoDB)]
    SQ -.-> DLQ[Dead Letter Queue]
    LW --> S3[(S3)]
    LI -.-> CW[CloudWatch]
    LW -.-> CW
    API --> LR[Lambda Rules]
    API --> LQ[Lambda Query]
    LQ --> DB
    API --> ML[Lambda Predict]
  end
  OA & OB & OC --> API
  subgraph CP[Control Plane local]
    BE[FastAPI]
    TM[Telemetry Collector] --> BE
    BE --> WS[WebSockets]
    BE --> EX[Experiment Controller]
  end
  FA & FB & FC -.-> TM
  BE <--> API
  EX --> CO
  EX --> A & B & C
  UI[Vue Dashboard] <--> BE
  WS --> UI
```

| Capa | Tecnología | Función |
|---|---|---|
| Edge | Python 3.12, Paho MQTT | Modelar, medir, validar y actuar |
| Mensajería | Eclipse Mosquitto, MQTT QoS 1 | Comunicación pub/sub |
| Fog | Python, SQLite, Docker | Reglas, agregación, outbox y coordinación |
| Control plane | FastAPI, WebSockets | API, estados, trazas y experimentos |
| Cloud | API Gateway, Lambda, SQS, DynamoDB, S3, CloudWatch, IAM | Procesamiento administrado, persistencia y análisis |
| UI | Vue 3, TypeScript, Vite, Tailwind, Vue Router, Vue Flow, ECharts, SVG | Visualización y control |
| ML | Scikit-learn, regresión Ridge/lineal | Predicción de potencia a 5 min |
| DevOps | Docker Compose, AWS SAM, GitHub Actions | IaC, CI, releases y despliegue reproducible |
| QA | Pytest, Vitest, k6 | Pruebas y experimentos |

Cloud-only: Fog actúa como relay y Lambda Rules devuelve la decisión síncrona; Fog-Cloud: Fog decide localmente y envía agregados, alertas y confirmaciones. Ambos usan las mismas reglas y escenarios. El Control Plane no reemplaza la autonomía de Fog. El navegador nunca recibe credenciales AWS.

## 3. Edge & Simulation Engineer — guía detallada

### 3.1 Estado del trabajo preparado anteriormente

- [ ] Verificar entorno Python, Git, VS Code, Docker; repositorio y rama `feature/edge-simulator`.
- [ ] Verificar primer sensor individual en `edge/simulator.py`.
- [ ] Verificar modelos `Sensor`, `Actuator`, `Classroom`, `Building`, `Campus`.
- [ ] Verificar modelo ambiental relacionado y generación de 48 eventos por ciclo.
- [ ] Ejecutar las siete pruebas iniciales.
- [ ] Verificar broker Docker y prueba manual pub/sub.
- [ ] Verificar cliente Paho MQTT, publicación opcional y tres pruebas MQTT.

Estos elementos fueron explicados y se proporcionó código en las sesiones previas; su ejecución en el repositorio actual no ha sido comprobada aquí.

### 3.2 Preparación (Windows PowerShell)

```powershell
python --version
git --version
code --version
docker --version
docker compose version
# Desde el repositorio del equipo:
git switch develop
git pull
git switch -c feature/edge-simulator # solo si no existe
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install 'paho-mqtt>=2.1,<3' pytest
```

Excluir `.venv/`, `__pycache__/`, `.env`, `*.db`, `*.sqlite3`, cachés, credenciales y estados IaC sensibles. No recrear archivos existentes con comandos destructivos.

### 3.3 Modelo orientado a objetos

```mermaid
classDiagram
  Campus "1" *-- "3" Building
  Building "1" *-- "4" Classroom
  Classroom "1" *-- "4" Sensor
  Classroom "1" *-- "3" Actuator
  class Campus {
    update(dt)
    collect_events(mode)
    get_classroom(room_id)
    execute_command(room_id, actuator_type, action)
    get_summary()
  }
  class Sensor {
    active
    read(value, mode)
    disconnect()
    reconnect()
  }
  class Classroom {
    temperature
    co2
    occupancy
    energy
    update(dt)
    collect_events(mode)
  }
  class Actuator {
    state
    execute(action)
  }
```

| Archivo | Responsabilidad |
|---|---|
| `edge/models/sensor.py` | UUID, timestamp UTC, JSON, estado activo |
| `edge/models/actuator.py` | Encendido/apagado y validación de órdenes |
| `edge/models/classroom.py` | Estado ambiental, sensores y actuadores |
| `edge/models/building.py` | Colección de aulas |
| `edge/models/campus.py` | Colección de edificios y operaciones globales |
| `edge/simulator.py` | Argumentos CLI, semilla, ciclo temporal, publicación |
| `edge/communication/mqtt_client.py` | Conexión, topics, callbacks, publicación y suscripción |
| `edge/tests/test_campus.py` | Pruebas del modelo |
| `edge/tests/test_mqtt.py` | Pruebas unitarias de comunicación |

### 3.4 Modelo ambiental original

Capacidad de aula: 40 personas. Ocupación inicial entre 0 y 30; cambios ocasionales de hasta 2 personas, limitados a la capacidad. Temperatura inicial 21–25 °C y CO₂ inicial 420–650 ppm.

```text
T_obj = 22 + 0.18 * ocupacion - 4 * AC - 0.8 * ventilacion
CO2_obj = 420 + ocupacion * (8 si ventilacion ON, 30 si OFF)
P = 35 + 3 * ocupacion + 180 * luces + 650 * AC + 80 * ventilacion + ruido
T = T + (T_obj - T) * min(dt/40, 1)
CO2 = CO2 + (CO2_obj - CO2) * min(dt/30, 1)
```

Los estados ON/OFF equivalen a 1/0. El ruido de potencia es uniforme entre -5 y 5 W. Son ecuaciones ilustrativas, no un modelo físico validado. `energy` representa potencia instantánea en W; energía acumulada: sumar `P * dt / 3_600_000` en kWh. Edge no decide reglas automáticas: simula el ambiente y ejecuta comandos.

### 3.5 Ejecución y escalabilidad local

```powershell
python -m edge.simulator
python -m edge.simulator --verbose
python -m edge.simulator --buildings 1 --rooms 1
python -m edge.simulator --buildings 5 --rooms 5
python -m edge.simulator --buildings 5 --rooms 25
python -m edge.simulator --buildings 10 --rooms 25 --interval 1
python -m edge.simulator --mode cloud-only --seed 42
```

Configuración base: 48 eventos cada 2 s (24 eventos/s teóricos). Los tamaños anteriores producen 4, 100, 500 y 1 000 sensores respectivamente. La semilla permite repetir la evolución ambiental, no los UUID ni timestamps. Para comparación rigurosa, guardar/reproducir la misma secuencia de lecturas o usar escenarios equivalentes.

### 3.6 Pruebas anteriores y su significado

```powershell
python -m pytest edge/tests -v
```

| Test | Qué verifica | Qué no demuestra |
|---|---|---|
| `test_default_campus` | 3 edificios, 12 aulas, 48 sensores, 36 actuadores | Conectividad |
| `test_event_generation` | 48 lecturas e IDs únicos en un lote | Idempotencia distribuida |
| `test_sensor_disconnect` | 4 → 3 → 4 eventos al desconectar/reconectar | Fallo físico de red |
| `test_ventilation_reduces_co2` | CO₂ disminuye tras 10 ciclos de 2 s simulados | Exactitud física |
| `test_lighting_consumption` | Apagar luces reduce potencia | Ahorro real en un edificio |
| `test_scalability` | Se generan 1 000 eventos | Rendimiento bajo carga |
| `test_cloud_only_mode` | Etiqueta de modo en eventos | Decisión real en AWS |
| `test_topic_generation` | Topic correcto | Entrega por red |
| `test_publish_when_disconnected` | No llama a publish sin conexión | Recuperación persistente |
| `test_publish_when_connected` | Llama a publish una vez y acepta código de éxito | Confirmación de procesamiento Fog |

Pytest descubre funciones `test_*`; `assert` comprueba resultados, y `MagicMock` sustituye dependencias reales. Patrón Arrange–Act–Assert. Una fixture `autouse=True` con `random.seed(42)` estabiliza las pruebas aleatorias. Las pruebas unitarias no sustituyen integración con Mosquitto.

### 3.7 Broker MQTT y primera integración

`infrastructure/mosquitto/mosquitto.conf` (solo desarrollo local):

```conf
listener 1883
allow_anonymous true
persistence false
log_dest stdout
```

`docker-compose.mqtt.yml`:

```yaml
services:
  mqtt:
    image: eclipse-mosquitto:2
    container_name: campuspulse-mqtt
    ports:
      - "127.0.0.1:1883:1883"
    volumes:
      - ./infrastructure/mosquitto/mosquitto.conf:/mosquitto/config/mosquitto.conf:ro
    restart: unless-stopped
```

```powershell
docker compose -f docker-compose.mqtt.yml up -d
docker logs campuspulse-mqtt
# Terminal 1:
docker exec -it campuspulse-mqtt mosquitto_sub -h localhost -t 'campus/#' -v -q 1
# Terminal 2:
docker exec campuspulse-mqtt mosquitto_pub -h localhost -t 'campus/test' -m 'Hello CampusPulse' -q 1
# Terminal 3:
python -m edge.simulator --mqtt --buildings 1 --rooms 1
python -m edge.simulator --mqtt
```

Si 1883 está ocupado, identificar el proceso (`Get-NetTCPConnection -LocalPort 1883`), reutilizar el broker correcto o mapear 1884:1883 y pasar `--mqtt-port 1884`. Si aparece `not a directory` en el bind mount, verificar que el archivo de configuración exista y sea un archivo (`Test-Path ... -PathType Leaf`), corregir la ruta y recrear el contenedor. No borrar volúmenes ajenos. Para red entre laptops, configurar autenticación, ACL, firewall y TLS según alcance; no exponer el broker anónimo públicamente.

Paho usa callbacks VERSION2, `loop_start()` para procesamiento de red concurrente y `threading.Event` para conexión. QoS 1 admite duplicados; aceptar una solicitud de publicación no equivale a que Fog la haya procesado. Distinguir en métricas: generado, aceptado por cliente, confirmado por broker, recibido por Fog y persistido en AWS.

### 3.8 Trabajo Edge pendiente: comunicación bidireccional

- [ ] E07: suscribirse a comandos MQTT en `on_connect` (también al reconectar).
- [ ] E08: implementar `command_handler.py`, validar esquema, destino, acción e ID.
- [ ] E09: publicar `actuator_ack` correlacionado con `command_id` y `trace_id`.
- [ ] E10: activar/desactivar sensores remotamente y confirmar estado.
- [ ] E11: modificar ocupación y condiciones ambientales por comandos.
- [ ] E12: crear `scenario_manager.py`: CO₂ alto, sobrecalentamiento, aula vacía, fallo de sensor, carga.
- [ ] E13: reconectar automáticamente; implementar brokers alternativos y epoch de asignación.
- [ ] E14: implementar deduplicación de comandos y manejo de errores.
- [ ] E15: instrumentar trazas, timestamps y métricas.
- [ ] E16: Dockerfile, configuración por variables de entorno y pruebas de integración.

El callback MQTT debería encolar comandos en `queue.Queue`; el hilo principal los valida y aplica antes de `campus.update()`, evitando que dos hilos modifiquen el modelo simultáneamente. Las órdenes deben ser explícitas (`on`, `off`), no toggles ambiguos. Usar `retain=False` para comandos, IDs únicos, confirmación y expiración si corresponde. En modo manual, suspender reglas automáticas de ese actuador hasta regresar a automático. Si se pierde el broker, definir qué lecturas se conservan y cuáles se descartan; no prometer cero pérdida sin persistencia.

Próximos archivos: `edge/communication/command_handler.py`, `failover_client.py`, `edge/scenarios/scenario_manager.py`, `edge/tests/test_commands.py`; ampliar `mqtt_client.py`, `classroom.py`, `campus.py` y `simulator.py`.

**Pruebas nuevas:** comando válido e inválido; sensor desactivado; ocupación fuera de rango; ACK con ID correcto; duplicado de comando; epoch obsoleto; reconexión; ventilación disminuye CO₂; integración pub/sub real. Guardar capturas y logs.

## 4. Contratos compartidos

### Topics MQTT

| Topic | Uso |
|---|---|
| `campus/building/{building_id}/room/{room_id}/sensor/{metric}` | Telemetría |
| `campus/building/A/room/A101/actuator/ventilation` | Comando |
| `campus/building/A/room/A101/actuator/ventilation/ack` | Confirmación |
| `campus/building/A/room/A101/config` | Configuración |
| `campus/building/A/room/A101/scenario` | Anomalía |
| `campus/fog/fog-a/heartbeat` | Heartbeat |
| `campus/fog/fog-a/status` | Estado Fog |
| `campus/trace/events` | Trazabilidad |

Suscripciones: `campus/#` (todo), `campus/building/A/room/+/sensor/+` (edificio A), `campus/building/+/room/+/sensor/co2` (CO₂). `+` cubre un nivel; `#` el resto.

### Lectura Edge (ejemplo)

```json
{
  "schema_version": "1.0",
  "event_id": "evt-000128",
  "trace_id": "trace-042",
  "event_type": "sensor_reading",
  "timestamp": "2026-12-01T15:30:00Z",
  "building_id": "A",
  "room_id": "A101",
  "sensor_id": "A101-co2",
  "metric": "co2",
  "value": 1420,
  "unit": "ppm",
  "fog_id": "fog-a",
  "mode": "fog-cloud"
}
```

### Comando y confirmación

```json
{
  "schema_version": "1.0",
  "event_type": "actuator_command",
  "command_id": "cmd-00001",
  "trace_id": "trace-042",
  "building_id": "A",
  "room_id": "A101",
  "actuator_type": "ventilation",
  "action": "on",
  "source": "fog-a",
  "control_mode": "automatic",
  "assignment_epoch": 1
}
```

```json
{
  "event_type": "actuator_ack",
  "event_id": "ack-00001",
  "command_id": "cmd-00001",
  "trace_id": "trace-042",
  "room_id": "A101",
  "actuator_type": "ventilation",
  "state": true,
  "status": "executed"
}
```

Operaciones: `actuator_on`, `actuator_off`, `sensor_enable`, `sensor_disable`, `set_occupancy`, `inject_anomaly`. Acordar campos exactos mediante JSON Schema/Pydantic antes de integrar. Agregar timestamps y versión a todos los contratos definitivos.

### Agregado Fog y traza

```json
{
  "event_id": "agg-000024",
  "event_type": "sensor_aggregate",
  "building_id": "A",
  "room_id": "A101",
  "metric": "co2",
  "window_seconds": 30,
  "sample_count": 15,
  "min": 1120,
  "max": 1420,
  "avg": 1268.4,
  "unit": "ppm",
  "fog_id": "fog-a"
}
```

```json
{
  "event_type": "trace_span",
  "trace_id": "trace-042",
  "span_id": "span-003",
  "parent_span_id": "span-002",
  "component": "fog-a",
  "layer": "fog",
  "operation": "evaluate_rules",
  "duration_ms": 6.2,
  "payload_bytes": 312,
  "status": "success"
}
```

Los agregados necesitan ID propio y referencias a lecturas de origen (guardar procedencia local o incluir referencias compactas; medir su costo). El registro Cloud agrega estado de persistencia, destino y fecha de procesamiento. Tipos adicionales: `anomaly_detected`, `sensor_status`, `fog_heartbeat`, `fog_status`, `cloud_status`, `failover_event`, `prediction`, `experiment_status`.

## 5. Fog Computing

Pipeline: MQTT receiver → validación y deduplicación → estado por aula → reglas → comando → ACK; en paralelo agregación → outbox persistente → conector AWS. Tres nodos independientes con configuración por edificio.

Reglas experimentales (no estándares de salud): CO₂ > 1 000 ppm durante varias lecturas → ventilación; temperatura > 28 °C → AC; aula vacía y potencia > 100 W durante un intervalo → luces OFF; sensor sin lecturas durante 10 s → alerta. Implementar histéresis, temporización y respeto del modo manual.

- [ ] F01 nodo reutilizable; F02 suscripción; F03 validación; F04 estado por aula.
- [ ] F05 reglas; F06 comandos; F07 histéresis; F08 agregación.
- [ ] F09 SQLite Outbox por nodo; F10 conector AWS; F11 reintentos con backoff.
- [ ] F12 heartbeats; F13 detección de fallos; F14 failover; F15 métricas/trazas.

Outbox: almacenar antes de intentar envío, conservar `event_id`, marcar aceptado solo tras confirmación de ingestión, comprobar persistencia final por separado. Alertas urgentes fuera de la ventana de agregación. Mantener decisiones locales independientes de internet.

### Failover

Fog B respalda A, C respalda B, A respalda C. Heartbeat cada 2 s; tras 6 s sin respuesta, coordinador reasigna edificio y aumenta epoch; sensores reconectan al broker alternativo; actuadores rechazan comandos obsoletos. Retorno controlado del primario. Probar detener realmente un proceso/contenedor y medir tiempo hasta la primera lectura procesada por respaldo. No equivale a consenso distribuido ni a alta disponibilidad absoluta: coordinador es punto único de fallo y outbox no replicada puede perderse si se destruye el disco.

## 6. AWS Serverless e IaC

| Servicio | Responsabilidad |
|---|---|
| API Gateway | Entrada HTTPS autenticada y consultas |
| Lambda Ingest | Validar y enviar a SQS |
| SQS Standard | Desacoplar productor y consumidor |
| Lambda Worker | Procesar lotes, persistencia idempotente |
| DynamoDB | Estado, históricos y registros por ID |
| S3 | Archivos y reportes históricos |
| Lambda Query | Consultas de históricos |
| Lambda Rules | Decisiones Cloud-only |
| Lambda Predict | Inferencia ML |
| CloudWatch | Logs, métricas y alarmas |
| IAM | Roles y mínimo privilegio |
| DLQ | Mensajes fallidos repetidamente |

Configuración inicial: batch 10, timeout Worker 15 s, visibility timeout 120 s, DLQ tras 3 recepciones, concurrencia máxima 5 si se permite, DynamoDB on-demand, logs 3 días. Ajustar según permisos y pruebas. Escrituras condicionales por `event_id`, respuestas parciales de lotes, credenciales temporales fuera de Git y frontend. AWS SAM como IaC; Terraform si es exigencia docente, no administrar el mismo recurso con ambos.

### Validación AWS Academy (antes de desplegar)

```bash
aws --version
aws sts get-caller-identity
aws configure list
aws lambda list-functions
aws dynamodb list-tables
aws sqs list-queues
aws s3 ls
aws apigatewayv2 get-apis
aws cloudwatch list-metrics
aws cloudformation list-stacks
```

- [ ] Saldo, región, duración y cuotas.
- [ ] Lambda con LabRole autorizado: crear e invocar; verificar CloudWatch.
- [ ] DynamoDB: escritura y lectura desde Lambda.
- [ ] API Gateway: solicitud autenticada.
- [ ] SQS: publicación y consumo; integración SQS → Lambda.
- [ ] S3 privado: escritura/lectura.
- [ ] SAM/CloudFormation: stack mínimo, creación y limpieza.
- [ ] Persistencia de recursos y renovación de credenciales entre sesiones.

Listar no garantiza permiso de creación. Alternativas autorizadas: Function URL autenticada o SDK si API Gateway bloqueado; S3 si DynamoDB bloqueado; invocación asíncrona si SQS bloqueado; rol existente si IAM restringido; Terraform/script si CloudFormation bloqueado. Si Lambda no está permitido, solicitar apoyo docente; SAM local es respaldo de desarrollo, no evidencia de AWS administrado.

## 7. Control Plane — FastAPI y WebSockets

Mantener estado derivado de telemetría, no duplicar simulador. Inicializar snapshot REST y actualizar por WebSocket; tras reconexión solicitar snapshot nuevo. Actualizar UI por lotes de 250–500 ms; conservar eventos individuales en backend con límites de retención.

| Método | Endpoint | Función |
|---|---|---|
| GET | `/api/campus`, `/api/buildings` | Estructura |
| GET | `/api/rooms/{id}`, `/api/sensors` | Estado |
| POST | `/api/sensors/{id}/toggle` | Control de sensor; preferir estado deseado explícito |
| POST | `/api/rooms/{id}/actuators` | Comando manual |
| POST | `/api/rooms/{id}/environment` | Ocupación/anomalías |
| GET | `/api/architecture`, `/api/metrics` | Topología y métricas |
| GET | `/api/events`, `/api/traces/{id}` | Eventos y trazas |
| POST | `/api/experiments` | Ejecutar prueba |
| GET | `/api/experiments/{id}` | Resultado |
| POST | `/api/system/mode` | Cambiar arquitectura |
| GET | `/api/predictions`, `/api/health` | Predicciones y salud |
| WS | `/ws/events` | Telemetría y estados en vivo |

AWS: POST `/v1/events`, `/v1/decisions`; GET `/v1/events/{id}`, `/v1/history`, `/v1/predictions`. FastAPI actúa como proxy autenticado. Controlar acceso a endpoints de experimentos, limitar carga y no exponer operaciones arbitrarias de Docker.

```mermaid
sequenceDiagram
  participant UI as Vue
  participant CP as FastAPI
  participant F as Fog
  participant M as MQTT
  participant E as Edge
  UI->>CP: POST comando manual
  CP->>F: Solicitar actuación
  F->>M: actuator_command
  M->>E: Entregar comando
  E->>E: Aplicar acción
  E->>M: actuator_ack
  M->>F: Confirmar
  F->>CP: Telemetría
  CP-->>UI: WebSocket: estado confirmado
```

## 8. Propuesta integral de interfaz

Estética de centro de operaciones: fondo azul oscuro `#101722`, tipografía Inter, Edge `#319C86`, Fog `#648DCC`, AWS `#CF983E`, alertas `#E16C72`. Usar iconos y texto además de color. Navegación lateral, encabezado con conexión, modo y estado de simulación. SVG isométrico en vez de 3D complejo.

### 8.1 Campus Overview

Navegación Campus → Edificio → Aula → Sensores y actuadores. Mapa isométrico de tres edificios seleccionables (A Ciencias, B Ingeniería, C Administración; nombres hipotéticos). Cada edificio contiene cuatro aulas, identificadas A101–A104, B101–B104, C101–C104.

```text
┌ CampusPulse ─────────── Fog-Cloud | AWS conectado ┐
│ Sensores 48/48 | Ocupación | Potencia | Alertas   │
│ ┌──────── Mapa isométrico ────────┐              │
│ │ [Edificio A] [Edificio B] [C]   │  Alertas     │
│ └────────────────────────────────┘  recientes   │
│ Edificio A: [A101] [A102] [A103] [A104]           │
│ ┌ Plano A101 ──────┐ ┌ Sensores ─────────────┐   │
│ │ pupitres/personas│ │ temperatura  [ON/OFF]│   │
│ │ luz / AC / fan   │ │ CO2          [ON/OFF]│   │
│ │ ocupación 0–40   │ │ ocupación    [ON/OFF]│   │
│ │                  │ │ potencia     [ON/OFF]│   │
│ └──────────────────┘ └─────────────────────┘   │
│ Actuadores: ventilación | AC | iluminación       │
│ Control: automático / manual | nodo Fog asignado │
│ Gráficos históricos y última decisión            │
└──────────────────────────────────────────────────┘
```

- Edificios con estado, conteo de alertas, sensores disponibles y potencia.
- Aula con plano de 40 puestos, iconos de actuadores y ocupación virtual configurable.
- Tarjetas de sensores: valor, unidad, última lectura, gráfico y activar/desactivar.
- Sensor desconectado: mostrar sin datos actuales y última lectura marcada como antigua.
- Actuadores: estado confirmado, orden pendiente, error o timeout; no cambiar visualmente a ON antes del ACK.
- Modo manual/automático, retorno explícito a automático, explicación de última regla aplicada.
- Historial de temperatura, CO₂, ocupación y potencia.

### 8.2 Architecture Live

Vue Flow: grafo interactivo de Edge A/B/C → brokers → Fog A/B/C → HTTPS → API Gateway → Lambda Ingest → SQS → Worker → DynamoDB/S3. Incluir rama de decisión Cloud-only y flechas de comandos/ACK hacia Edge. Selector de modo, estado de conexión, reasignaciones y buffers.

Al seleccionar nodo: INPUT (datos que recibe), PROCESSING (qué hace), OUTPUT (datos que emite), tecnología, estado, métricas, payload reciente y enlace a traza. Mostrar también enlaces con protocolo, bytes y frecuencia.

Animación basada en eventos observados: turquesa lecturas, azul decisiones/agregados Fog, naranja Cloud, morado comandos, rojo errores, gris inactividad. Agrupar animaciones a alta carga. No fingir persistencia cuando un evento todavía está en cola. Mostrar timestamps de actualización; CloudWatch puede tener retraso, por lo que los eventos propios alimentan la vista en vivo.

| Nodo | Información |
|---|---|
| Edge | Sensores, frecuencia, lecturas, mensajes generados |
| MQTT | Topics, publicaciones, recepciones, suscripciones |
| Fog | CPU/RAM, decisiones, reglas, agregados, outbox |
| API Gateway | Requests, bytes, HTTP status, latencia |
| Lambda Ingest | Invocaciones, aceptados, errores |
| SQS | Pendientes, antigüedad, reintentos |
| Lambda Worker | Duración, concurrencia, procesados |
| DynamoDB/S3 | Persistencia, consultas, archivos y tamaño |

### 8.3 Data Explorer

Tabla en vivo con fecha, origen, edificio, tipo de evento y estado. Pausar, filtrar por capa/edificio/sensor/tipo, buscar ID, copiar JSON, descargar CSV/JSON. Inspector con pestañas Edge RAW, Fog Aggregate y Cloud Stored; mostrar bytes UTF-8 del payload, distinguir de bytes reales de red. Comparar lecturas individuales con agregados (min/max/avg/count). Mostrar destino exacto de almacenamiento y confirmación real.

Trace Waterfall: seguir lectura → recepción → regla → comando → ACK, y rama paralela hacia ingestión, SQS, Worker y persistencia. Cada etapa con operación, duración, status y relación padre/hijo; no inventar spans faltantes. Correlacionar trace IDs y referencias de agregados; sincronizar relojes entre hosts y medir round-trip con reloj monotónico desde un mismo origen cuando sea posible.

### 8.4 Analytics

Indicadores y series temporales por edificio/aula, comparación Cloud-only/Fog-Cloud, exportación de resultados. Métricas: potencia y kWh, ocupación, CO₂, temperatura, disponibilidad, anomalías, tiempo de actuadores, media/mediana/p95/máximo de latencia, throughput, payload/bytes, pérdidas/duplicados, CPU/RAM, outbox, Lambda invocaciones/duración/concurrencia/errores, SQS, persistencia, recuperación y costos estimados.

Calculadora de tráfico: `raw_messages=N*3600/intervalo`, `agg_messages=N*3600/ventana`, `bytes=mensajes*tamaño_payload`. Con 48 sensores, 2 s, 30 s: 86 400 vs 5 760 mensajes/h, reducción teórica 93,33%. Con payloads ilustrativos 300 y 450 bytes: 25,92 vs 2,592 MB/h, reducción de payload 90%. Excluye alertas, reintentos, cabeceras y confirmaciones. No confundir estimación con medición ni ahorro monetario real.

### 8.5 Experiment Lab

Catálogo de acciones: CO₂ alto, sobreocupación, temperatura elevada, aula vacía, desconectar sensor, interrumpir enlace AWS, reconectar, detener Fog A/B/C, retardo artificial, carga 48/100/500/1000, duplicar evento, enviar mensaje inválido y comparar modos. Estados pendiente/ejecutando/completado/fallido/cancelado. Configuración, semilla, tiempos, métricas y resultado por ejecución. Botón de restaurar condiciones iniciales; topes de carga y confirmación de experimentos disruptivos.

### 8.6 Predictions

Potencia real y prevista por edificio para los próximos 5 minutos, versión del modelo, horizonte, MAE, RMSE, R², baseline y latencia de inferencia. Datos sintéticos reproducibles; entrenamiento local Ridge/lineal con hora, día, ocupación, temperatura, potencia reciente y actuadores. División cronológica y baseline persistencia. Exportar coeficientes/preprocesamiento a JSON para inferencia ligera en Lambda. No afirmar generalización a edificios reales.

### Primer caso de uso visual integrado

1. Seleccionar A → A101.
2. Ajustar ocupación a 40 personas desde UI.
3. FastAPI envía comando MQTT y Edge confirma/aplica.
4. CO₂ aumenta gradualmente y el dashboard recibe lecturas reales.
5. Activar ventilación manualmente o dejar que Fog/Cloud decida según modo.
6. Mostrar ACK y descenso de CO₂.
7. Abrir Architecture Live y Data Explorer para ver ruta, JSON y decisión.
8. Repetir con enlace AWS desconectado: Fog sigue actuando y outbox crece.

## 9. Estructura objetivo del repositorio

```text
campuspulse/
├── edge/
│   ├── models/{sensor,actuator,classroom,building,campus}.py
│   ├── communication/{mqtt_client,command_handler,failover_client}.py
│   ├── scenarios/{scenario_manager,normal,high_co2,overheating,sensor_failure}.py
│   ├── tests/{test_campus,test_mqtt,test_commands}.py
│   ├── simulator.py
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   └── Dockerfile
├── fog/
│   ├── app/{main,mqtt_receiver,rule_engine,aggregator,outbox,cloud_client,heartbeat,telemetry,failover}.py
│   ├── tests/
│   └── Dockerfile
├── control-plane/
│   ├── app/main.py
│   ├── app/routers/{campus,sensors,actuators,architecture,events,metrics,experiments}.py
│   ├── app/services/{mqtt_service,state_store,websocket_manager,trace_collector,failover_coordinator}.py
│   ├── app/experiments/
│   └── Dockerfile
├── cloud/
│   ├── functions/{ingest,processor,query,cloud_rules,predict}/
│   ├── tests/
│   └── template.yaml
├── frontend/
│   ├── src/views/{CampusOverview,ArchitectureLive,DataExplorer,Analytics,ExperimentLab,Predictions}.vue
│   ├── src/components/campus/{CampusMap,BuildingCard,ClassroomMap,SensorCard,ActuatorControl}.vue
│   ├── src/components/architecture/{NetworkGraph,ServiceNode,NodeInspector}.vue
│   ├── src/components/events/{EventStream,JsonInspector,TraceWaterfall}.vue
│   ├── src/components/{charts,layout}/
│   ├── src/{stores,services,types,router}/
│   ├── tests/
│   └── Dockerfile
├── ml/{generate_dataset.py,train.py,evaluate.py,artifacts/,tests/}
├── shared/{schemas,models,rules}/
├── infrastructure/{local,mosquitto,scripts}/
├── experiments/{load,latency,resilience,results}/
├── docs/{architecture,evidence,decisions,aws-permissions.md,demo-guide.md}
├── .github/workflows/{ci.yml,release.yml}
├── docker-compose.yml
├── docker-compose.mqtt.yml
├── docker-compose.distributed.yml
├── .env.example
├── .gitignore
├── Makefile
└── README.md
```

Llaves indican agrupación de archivos, no nombres literales. Crear solo cuando se necesiten. Ramas `main`, `develop`, `feature/edge-*`, `feature/fog-*`, `feature/aws-*`, `feature/ui-*`, `feature/experiments-*`. CI: lint Ruff/ESLint, SAM validate, Pytest/Vitest, build, integración Compose y release. CD desde equipo autorizado con credenciales temporales; automatizar remotamente solo si hay mecanismo autorizado. No afirmar CD desatendido si el despliegue es manual reproducible.

## 10. Reparto de tareas

| Integrante | Responsabilidad | Entrega |
|---|---|---|
| I1 Edge & Simulation Engineer | Modelos, MQTT bidireccional, ACK, escenarios, reconexión, Docker y tests | Simulador controlable |
| I2 Fog & Distributed Systems | Reglas, agregación, outbox, reintentos, heartbeats y failover | Fog autónomo |
| I3 AWS Cloud & DevOps | Permisos, servicios, IAM, SAM, CloudWatch, CI | AWS real reproducible |
| I4 Frontend & Visualization | Seis vistas, SVG, Vue Flow, ECharts, estados y controles | Dashboard conectado |
| I5 Integration, ML & Performance | Contratos, FastAPI, WebSockets, coordinador, trazas, ML y comparación | Integración y resultados |

I1 e I2 acuerdan MQTT; I2 e I3 acuerdan AWS; I4 e I5 acuerdan REST/WS; I1 e I3 apoyan ML. Todos producen pruebas de su módulo y evidencias. I5 no debe asumir toda la documentación y QA.

## 11. Plan de trabajo e integración

El cronograma original se conserva como referencia histórica; reprogramar fechas según situación real.

| Fecha original | Hito |
|---|---|
| 29 nov | Viabilidad, contratos, repositorio, entorno |
| 30 nov | Un aula → MQTT → Fog → AWS → dashboard |
| 1 dic | 48 sensores, 3 Fog, SQS, buffer, UI base, Cloud-only |
| 2 dic | Failover, ML, trazas, UI avanzada e IaC; cierre funcional |
| 3 dic | Experimentos y métricas |
| 4 dic | Correcciones, informe, video y ensayo |
| 5 dic | Entrega |

Orden de integración recomendado ahora: (1) verificar Edge existente; (2) MQTT bidireccional y ACK; (3) FastAPI+Vue para un aula; (4) automatización Fog; (5) AWS real; (6) topología, trazas y estadísticas; (7) recuperación y failover; (8) comparación y ML. Verificar AWS en paralelo desde el inicio.

### Backlog por subsistema

- [ ] Edge: completar sección 3 y sus pruebas.
- [ ] Fog: completar sección 5 y aislamiento de fallos.
- [ ] Backend: FastAPI, MQTT, estado, REST, WS, control, eventos, trazas, métricas, experimentos, coordinador y proxy AWS.
- [ ] UI: layout, router, campus SVG, edificios/aulas, sensores, actuadores, REST/WS, Vue Flow, animación, inspector, JSON, waterfall, ECharts, comparaciones, experimentos, ML y estados de error.
- [ ] AWS: permisos, Ingest, API, SQS, Worker, DynamoDB, idempotencia, DLQ, Query, Rules, S3, CloudWatch, IAM, SAM y limpieza.
- [ ] ML: dataset, features temporales, entrenamiento, baseline, métricas, exportación, inferencia y vista.
- [ ] QA: Compose integrado, unitarias, MQTT, WS, E2E, CI, comparación, CSV, documentación y ensayo.

## 12. Experimentos y criterios de aceptación

| Experimento | Diseño y métricas |
|---|---|
| E1 Latencia | Ambos modos; retardo añadido 0/50/100/200/500 ms; ≥30 eventos por condición; tiempo lectura→ACK, p95 y errores |
| E2 Tráfico | Igual escenario y duración; contar mensajes y bytes enviados a AWS, incluyendo alertas y reintentos |
| E3 Desconexión | 60 s conectado, 60 s sin enlace Cloud, recuperación hasta vaciar buffer; acciones, pérdidas y duplicados |
| E4 Failover | Detener un nodo; ≥5 repeticiones por nodo; detección, reasignación, primera lectura, pérdida y carga del respaldo |
| E5 Escalabilidad | 48/100/500/1000 sensores, inicialmente 60 s por nivel; throughput, p95, SQS, concurrencia Lambda, errores y presupuesto |
| E6 ML | Dataset sintético, división temporal, MAE/RMSE/R² e inferencia frente a persistencia |
| E7 Idempotencia | Reenviar mismo event_id y verificar un registro lógico |
| E8 Mensaje inválido | Rechazo controlado; DLQ solo para fallos de procesamiento aplicables |

No presentar valores de maqueta como resultados. Si no se observa concurrencia creciente, reportarlo. Medir tiempo con reloj monotónico y sincronizar hosts para trazas.

| CA | Meta propuesta |
|---|---|
| CA01–03 | 48 sensores, actuadores modifican ambiente, tres Fog independientes |
| CA04 | p95 local <100 ms en red de prueba |
| CA05 | Eventos verificables en AWS real |
| CA06 | UI actualizada en <2 s |
| CA07–09 | Operación local 60 s sin AWS; recuperación de eventos confirmados en buffer; sin registros duplicados por ID |
| CA10 | Failover <15 s |
| CA11–13 | Comparación medida, trazabilidad completa, ML evaluado |
| CA14–16 | IaC reproducible, CI falla ante test fallido, sin secretos en Git/UI |
| CA17–18 | Instalación reproducible y demo integrada |

## 13. Riesgos, entregables y defensa

| Riesgo | Mitigación |
|---|---|
| Permisos, créditos o credenciales AWS | Validación inicial, límites de carga y alternativas autorizadas |
| Integración tardía | Contratos compartidos, flujo mínimo temprano y pruebas frecuentes |
| Broker/puertos/bind mounts | Diagnóstico local, Compose reproducible |
| Internet o red local | Operación Fog, outbox, despliegue alternativo en una laptop |
| Failover incompleto | Alcance de fallo único, epochs, documentar coordinador y estado no replicado |
| Eventos duplicados o pérdidas | IDs, ACK, persistencia, reintentos e idempotencia |
| Sobrecarga UI | SVG, render por lotes, retención limitada |
| Datos o métricas ficticios | Etiquetar demo, mostrar evidencia y fuente de cada indicador |
| ML poco generalizable | Baseline y limitación de datos sintéticos |

Entregables: repositorio, README, Compose, SAM, dashboard, artefacto ML, pruebas, CSV/gráficos, informe, diapositivas, video de respaldo, evidencias AWS/CI/failover y manual de demo. Informe: problema, objetivos, marco teórico, arquitectura, implementación, interfaz, metodología, resultados, seguridad/costos, limitaciones y conclusiones.

Demo propuesta de 15 min (duración por confirmar): 0–2 problema; 2–4 campus; 4–6 anomalía y Fog sin AWS; 6–8 consola AWS; 8–10 failover real; 10–12 comparación; 12–14 trazas y ML; 14–15 conclusiones. Mostrar servicios reales y distinguir simulación ambiental de infraestructura ejecutada.

Relacionar con Well-Architected: excelencia operativa (CI/IaC), seguridad (IAM), fiabilidad (reintentos/DLQ), eficiencia (Fog/Lambda), costos (agregación) y sostenibilidad (uso eficiente). Contrastar con la rúbrica y temario específico del docente, todavía no verificados.

## 14. Próxima acción inmediata

- [ ] Ejecutar pruebas actuales Edge y comprobar Mosquitto.
- [ ] Acordar contrato de comandos y ACK con Fog y Control Plane.
- [ ] Implementar recepción bidireccional mediante cola de comandos y pruebas.
- [ ] Verificar un aula controlada remotamente por MQTT.
- [ ] Integrar esa aula con FastAPI y Vue; ampliar a tres edificios.
- [ ] Registrar evidencia de cada hito y actualizar cronograma real.

**Nota de alcance:** este Markdown consolida especificaciones y guía de trabajo, no contiene un repositorio ejecutable ni certifica el estado del código. Las maquetas interactivas de la conversación se trasladaron a especificaciones, diagramas Mermaid y wireframe textual para mantener compatibilidad con Markdown/GitHub. Las decisiones de tecnología, umbrales, prioridades y fechas internas son propuestas; los permisos AWS y la rúbrica oficial siguen pendientes de verificación.
