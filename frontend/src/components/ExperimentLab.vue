<script setup lang="ts">
import { computed, ref } from 'vue'
import type { CampusSnapshot, MetricsSummary } from '@/types/campus'

const props = defineProps<{
  metrics: MetricsSummary
  campus: CampusSnapshot
  mqttConnected: boolean
  pendingControls: Record<string, string>
  controlFeedback: Record<string, string>
  onSetEnvironment: (buildingId: string, roomId: string, occupancy: number, temperature: number, co2: number) => Promise<void>
  onSetSensor: (buildingId: string, roomId: string, metric: string, enabled: boolean) => Promise<void>
}>()
const experiments = [
  { id: 'E1', name: 'Latencia Fog-Cloud vs Cloud-only', requirement: 'Modo Cloud-only y timestamps lectura → ACK', kind: 'Comparación' },
  { id: 'E2', name: 'Tráfico hacia AWS', requirement: 'Contadores de bytes y confirmaciones de ingestión', kind: 'Comparación' },
  { id: 'E3', name: 'Desconexión y recuperación', requirement: 'Control del enlace Cloud y métricas del outbox', kind: 'Resiliencia' },
  { id: 'E4', name: 'Caída de un nodo Fog', requirement: 'Control de contenedores y medición de reasignación', kind: 'Resiliencia' },
  { id: 'E5', name: 'Escalabilidad 48–1000 sensores', requirement: 'Generador de carga y registro de p95', kind: 'Carga' },
  { id: 'E6', name: 'Predicción contra baseline', requirement: 'Modelo entrenado y conjunto de evaluación', kind: 'ML' },
  { id: 'E7', name: 'Idempotencia', requirement: 'Reenvío controlado por event_id y consulta Cloud', kind: 'Confiabilidad' },
  { id: 'E8', name: 'Mensaje inválido', requirement: 'Inyección controlada y registro de rechazo', kind: 'Confiabilidad' },
]
// Resultados de experiments/run.py y ml/evaluate.py (7 dic 2026). No se calculan en vivo.
const results: Record<string, string> = {
  "E1": "Mediana lectura → orden: Fog-Cloud 44.0 ms (p95 44.9) frente a Cloud-only 226.3 ms (p95 320.7). 30 repeticiones por modo.",
  "E2": "En 120 s: Fog-Cloud 77 peticiones y 30747 bytes; Cloud-only 5040 y 1252104. Reducción: 98.5 % en peticiones y 97.5 % en bytes.",
  "E3": "Sin AWS el Fog siguió actuando (mediana 43.3 ms). 99 eventos en cola local, 0 pendientes 26.2 s después de reconectar.",
  "E4": "5 caídas de fog-a: reasignación media 5.57 s (máximo 5.83 s); retorno del primario en unos 2.97 s.",
  "E5": "48, 100, 500 y 1000 sensores: se procesaron todas las lecturas enviadas. Con 1000 sensores (500 lecturas/s) la mediana fue 41.8 ms. Prueba local, sin nube.",
  "E6": "Ridge: MAE 66.9 W, RMSE 90.7 W, R² 0.986. Persistencia: MAE 74.0 W, RMSE 102.9 W, R² 0.982. Datos sintéticos.",
  "E7": "El mismo event_id enviado dos veces quedó en 1 registro en DynamoDB.",
  "E8": "Un mensaje inválido se rechazó con HTTP 400."
}
const selected = ref(experiments[0]!)
const theoreticalRaw = computed(() => props.metrics.known_sensors * 3600 / 2)
const theoreticalAggregates = computed(() => props.metrics.known_sensors * 3600 / 30)
const buildingId = ref('A')
const roomId = ref('A101')
const action = ref<'occupancy' | 'co2' | 'temperature' | 'sensor'>('co2')
const occupancy = ref(35)
const temperature = ref(32)
const co2 = ref(1800)
const sensorMetric = ref('co2')
const confirmation = ref(false)
const lastKey = ref('')
const lastAction = ref('')
const currentRoom = computed(() => props.campus.buildings.find((building) => building.building_id === buildingId.value)?.rooms.find((room) => room.room_id === roomId.value))
function changeBuilding() { roomId.value = `${buildingId.value}101` }
function prepare() { confirmation.value = true }
const validInput = computed(() => action.value === 'sensor' || (action.value === 'occupancy'
  ? Number.isInteger(occupancy.value) && occupancy.value >= 0 && occupancy.value <= 40
  : action.value === 'co2'
    ? Number.isFinite(co2.value) && co2.value >= 350 && co2.value <= 5000
    : Number.isFinite(temperature.value) && temperature.value >= 10 && temperature.value <= 45))
async function confirm() {
  if (!props.mqttConnected || !validInput.value) return
  confirmation.value = false
  const current = currentRoom.value?.metrics
  if (action.value === 'sensor') {
    lastKey.value = `${roomId.value}-sensor-${sensorMetric.value}`
    lastAction.value = `Desconexión del sensor ${sensorMetric.value} en ${roomId.value}`
    await props.onSetSensor(buildingId.value, roomId.value, sensorMetric.value, false)
  } else {
    lastKey.value = `${roomId.value}-environment`
    lastAction.value = `${action.value} en ${roomId.value}`
    await props.onSetEnvironment(buildingId.value, roomId.value,
      action.value === 'occupancy' ? occupancy.value : current?.occupancy ?? 18,
      action.value === 'temperature' ? temperature.value : current?.temperature ?? 23,
      action.value === 'co2' ? co2.value : current?.co2 ?? 550)
  }
}
async function restore() {
  lastKey.value = `${roomId.value}-environment`
  lastAction.value = `Restauración ambiental en ${roomId.value}`
  await props.onSetEnvironment(buildingId.value, roomId.value, 18, 23, 550)
  if (action.value === 'sensor') await props.onSetSensor(buildingId.value, roomId.value, sensorMetric.value, true)
}
</script>

<template>
  <div class="view-stack">
    <div class="page-heading"><div><p class="eyebrow">INTERVENCIÓN CONTROLADA</p><h2>Experiment Lab</h2><p>Modifica Edge en vivo y observa el efecto en las demás vistas.</p></div><span class="pill" :class="mqttConnected ? 'ok' : 'warn'">{{ mqttConnected ? 'MQTT disponible' : 'MQTT desconectado' }}</span></div>
    <section class="card experiment-runner"><div><p class="eyebrow">ESCENARIO DE AULA</p><h3 class="section-title">Preparar intervención</h3><div class="experiment-controls"><label>Edificio<select v-model="buildingId" class="select" @change="changeBuilding"><option v-for="id in ['A','B','C']" :key="id" :value="id">{{ id }}</option></select></label><label>Aula<select v-model="roomId" class="select"><option v-for="index in 4" :key="index" :value="`${buildingId}${100 + index}`">{{ buildingId }}{{ 100 + index }}</option></select></label><label>Acción<select v-model="action" class="select"><option value="occupancy">Aumentar ocupación</option><option value="co2">Anomalía de CO₂</option><option value="temperature">Aumentar temperatura</option><option value="sensor">Desconectar sensor</option></select></label><label v-if="action === 'occupancy'">Personas<input v-model.number="occupancy" class="input" type="number" min="0" max="40"></label><label v-if="action === 'co2'">CO₂ (ppm)<input v-model.number="co2" class="input" type="number" min="350" max="5000"></label><label v-if="action === 'temperature'">Temperatura (°C)<input v-model.number="temperature" class="input" type="number" min="10" max="45"></label><label v-if="action === 'sensor'">Sensor<select v-model="sensorMetric" class="select"><option v-for="metric in ['temperature','co2','occupancy','energy']" :key="metric" :value="metric">{{ metric }}</option></select></label></div><div class="controls-row"><button type="button" class="btn" :disabled="!mqttConnected || !validInput || Boolean(pendingControls[lastKey])" @click="prepare">Preparar intervención</button><button type="button" class="btn-secondary" :disabled="!mqttConnected" @click="restore">Restaurar ambiente normal</button></div><p v-if="lastAction" class="helper-text" role="status">{{ lastAction }} · {{ controlFeedback[lastKey] || 'Esperando resultado' }}</p></div><div v-if="confirmation" class="experiment-confirm" role="dialog" aria-label="Confirmar intervención"><strong>Confirmar intervención en {{ roomId }}</strong><p>Esta acción cambiará el estado del simulador Edge y podrá generar eventos y alertas en Fog.</p><div class="controls-row"><button type="button" class="btn" :disabled="!validInput || !mqttConnected" @click="confirm">Confirmar envío</button><button type="button" class="btn-secondary" @click="confirmation = false">Cancelar</button></div></div></section>
    <div class="two-col experiment-layout"><section class="card"><h3 class="section-title">Experimentos</h3><div class="experiment-list"><button v-for="item in experiments" :key="item.id" type="button" class="experiment-item" :class="{ selected: selected.id === item.id }" @click="selected = item"><span class="experiment-id">{{ item.id }}</span><span><strong>{{ item.name }}</strong><small>{{ item.kind }}</small></span><span class="pill ok">Medido</span></button></div></section>
    <section class="card"><p class="eyebrow">{{ selected.id }} · {{ selected.kind }}</p><h3 class="section-title">{{ selected.name }}</h3><p class="helper-text">Se midió con: {{ selected.requirement }}.</p><div class="notice-panel"><strong>Resultado medido</strong><p>{{ results[selected.id] }}</p></div><p class="helper-text">Corrida del 7 de diciembre de 2026. Detalle en experiments/results/.</p></section></div>
    <section class="card"><h3 class="section-title">Estimación teórica de mensajes</h3><div class="summary-row experiment-summary"><div class="kpi-card"><span class="kpi-label">Sensores observados</span><strong class="kpi-value">{{ metrics.known_sensors }}</strong></div><div class="kpi-card"><span class="kpi-label">Lecturas / hora a 2 s</span><strong class="kpi-value">{{ theoreticalRaw.toLocaleString() }}</strong></div><div class="kpi-card"><span class="kpi-label">Valores en ventanas de 30 s</span><strong class="kpi-value">{{ theoreticalAggregates.toLocaleString() }}</strong></div><div class="kpi-card"><span class="kpi-label">Aulas observadas</span><strong class="kpi-value">{{ campus.room_count }}</strong></div></div><p class="helper-text">Cálculo ideal a partir de sensores conocidos. Los agregados reales se envían por edificio y ventana; estos valores no son tráfico medido ni ahorro AWS.</p></section>
  </div>
</template>
