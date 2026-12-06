# CampusPulse frontend: contrato de integración

La interfaz se inicia con `npm install --no-package-lock` y `npm run dev` desde `frontend/`.
Vite redirige `/api` y `/ws` al Control Plane en `localhost:8000`. Para otro host, usar
`VITE_API_URL`. `npm run build` ejecuta el chequeo de tipos y la compilación.

## Datos conectados hoy

| Vista | Fuente actual |
| --- | --- |
| Campus Overview | `GET /api/campus`, WebSocket `/ws/events`; mapa SVG, plano de edificio y aula interactiva |
| Architecture Live | `GET /api/architecture`, `GET /api/health`, WebSocket; asignaciones Fog del snapshot |
| Data Explorer | `GET /api/events`, WebSocket; comparación de etapas y trazas solo con eventos observados |
| Analytics | Contadores de `GET /api/metrics` y muestras recientes del navegador; gráficos ECharts |
| Predictions | `POST /api/predictions`; puede responder `source: local-mock` |
| Experiment Lab | Intervenciones ambientales y de sensores en Edge; experimentos distribuidos aún pendientes |

Una orden manual usa `POST /api/actuators/command`. La respuesta
`published_mqtt: true` indica publicación, no actuación. La interfaz espera el
evento `actuator_ack` con `success: true` antes de cambiar el estado visible.
El Control Plane conserva la misma regla en su snapshot.

En Campus Overview, un aula permite editar ocupación (0–40), temperatura
(10–45 °C) y CO₂ (350–5000 ppm). `POST /api/rooms/environment` acepta
`{building_id, room_id, occupancy, temperature, co2}`. También se puede
conectar o desconectar cada sensor mediante `POST /api/rooms/sensor` con
`{building_id, room_id, metric, enabled}`. Ambos endpoints publican
`room_control_command` en MQTT y devuelven `command_id`; Edge responde con
`room_control_ack` y Control Plane lo difunde por WebSocket. El estado de
`sensor_enabled` del snapshot cambia solo con ACK satisfactorio. La potencia
 es una salida calculada; los valores ambientales siguen evolucionando después
 de aplicarlos. Si MQTT está desconectado, los endpoints devuelven 503.

`POST /api/rooms/mode` con `{building_id, room_id, manual}` conmuta el control
del aula. El estado `manual_control` se actualiza tras `room_control_ack`.
En modo manual, Edge rechaza comandos de actuadores provenientes de Fog y
acepta los emitidos por Control Plane desde la interfaz. Al volver a automático,
las reglas Fog pueden actuar otra vez.

El botón global de pausa publica `system_control_command` mediante
`POST /api/system/simulation` con `{paused: true|false}`. Edge responde
`system_control_ack`; el Control Plane y la interfaz cambian el estado efectivo
solo tras el ACK. La pausa detiene las nuevas lecturas del simulador, pero
mantiene el canal MQTT disponible para reanudar y aceptar comandos.

La navegación utiliza Vue Router y conserva las vistas visitadas con
`KeepAlive`. El campus carga primero; Vue Flow y ECharts se descargan al abrir
sus respectivas vistas. El selector Cloud-only permanece deshabilitado porque
el circuito operativo de comparación todavía no está implementado.

El snapshot del aula incluye `last_reading_at` y `metric_updated_at`. Estos
campos proceden solo de `sensor_reading`; un ACK de actuador no renueva la
frescura ambiental. La interfaz considera desactualizada una lectura tras
12 s sin muestra nueva. El historial del navegador añade un punto únicamente
cuando avanza `last_reading_at`, por lo que el polling REST no fabrica una
serie plana. Los planos sin datos son estructura ilustrativa y la vista previa
de entradas se identifica antes de enviarla a Edge.

## Contratos necesarios para completar las funciones del plan maestro

Estos endpoints **aún no existen**. No deben sustituirse por respuestas simuladas
en una demostración de resultados.

| Función | Contrato sugerido |
| --- | --- |
| Escenarios reproducibles | Ampliar `/api/rooms/environment` con semilla y secuencia programada; los presets actuales son valores iniciales manuales |
| Modo del sistema | `POST /api/system/mode` con `fog-cloud` o `cloud-only`; devolver modo efectivo |
| Experimentos | `POST /api/experiments`, `GET /api/experiments/{id}`; incluir parámetros, semilla, estado, tiempos, medidas, errores y fuente |
| Resultados de comparación | Exponer series con latencia p50/p95, bytes, pérdidas, ACK y persistencia; indicar ventana y unidades |
| Trazas | `GET /api/traces/{id}` con etapas realmente observadas, timestamps y estado; no fabricar spans faltantes |
| ML | Ampliar `/api/predictions` con horizonte, versión, fuente, MAE, RMSE, R², baseline y latencia solo cuando se hayan calculado |

El navegador nunca debe recibir credenciales AWS. Las llamadas a Cloud pasan por
Control Plane. `cloud_mode: cloud` indica que hay URL configurada; la prueba de
persistencia debe venir de eventos o métricas específicas. Los valores de
`Analytics` conservados en el navegador se reinician al recargar y no son
resultados experimentales.
