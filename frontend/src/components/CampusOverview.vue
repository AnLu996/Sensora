<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import SparklineChart from '@/components/SparklineChart.vue'
import CampusTwinMap from '@/components/CampusTwinMap.vue'
import ClassroomTwinPlan from '@/components/ClassroomTwinPlan.vue'
import BuildingFloorPlan from '@/components/BuildingFloorPlan.vue'
import SensorInspector from '@/components/SensorInspector.vue'
import type { CampusHistoryPoint } from '@/composables/useCampusLive'
import type { ArchitectureSnapshot, BuildingSummary, CampusEvent, CampusSnapshot, RoomSnapshot } from '@/types/campus'
import { hasReading, isMetricFresh, isReadingFresh } from '@/utils/telemetry'

const campusBuildings = [
  { id: 'A', name: 'Ciencias' },
  { id: 'B', name: 'Ingeniería' },
  { id: 'C', name: 'Administración' },
]
const sensors = [
  { metric: 'temperature', label: 'Temperatura', unit: '°C', icon: '◒' },
  { metric: 'co2', label: 'CO₂', unit: 'ppm', icon: '◌' },
  { metric: 'occupancy', label: 'Ocupación', unit: 'personas', icon: '▦' },
  { metric: 'energy', label: 'Potencia', unit: 'W', icon: 'ϟ' },
]
const actuators = [
  { type: 'ventilation', label: 'Ventilación', icon: '✳' },
  { type: 'ac', label: 'Climatización', icon: '❄' },
  { type: 'lighting', label: 'Iluminación', icon: '☼' },
]

const props = defineProps<{
  campus: CampusSnapshot
  architecture: ArchitectureSnapshot
  nowMs: number
  connectionState: 'loading' | 'offline' | 'paused' | 'waiting' | 'stale' | 'live'
  campusHistory: CampusHistoryPoint[]
  roomHistory: Record<string, Record<string, number[]>>
  events: CampusEvent[]
  pendingCommands: Record<string, string>
  commandFeedback: Record<string, string>
  pendingControls: Record<string, string>
  controlFeedback: Record<string, string>
  mqttConnected: boolean
  onToggleActuator: (
    buildingId: string,
    roomId: string,
    actuatorType: string,
    currentState: boolean,
  ) => Promise<void>
  onSetEnvironment: (buildingId: string, roomId: string, occupancy: number, temperature: number, co2: number) => Promise<void>
  onSetSensor: (buildingId: string, roomId: string, metric: string, enabled: boolean) => Promise<void>
  onSetMode: (buildingId: string, roomId: string, manual: boolean) => Promise<void>
}>()

const selectedBuilding = ref<string>('ALL')
const selectedRoom = ref<string | null>(null)
const deviceFocused = ref(false)
const busyKey = ref<string | null>(null)
const detailElement = ref<HTMLElement | null>(null)
const buildingPlanElement = ref<HTMLElement | null>(null)
const activeDevice = ref('temperature')
const draft = ref({ occupancy: 0, temperature: 23, co2: 550 })
const draftEdited = ref(false)
const presets = [
  { label: 'Aula vacía', occupancy: 0, temperature: 22, co2: 420 },
  { label: 'Clase normal', occupancy: 24, temperature: 24, co2: 750 },
  { label: 'Alta ocupación', occupancy: 40, temperature: 29, co2: 1400 },
]

function choosePreset(preset: typeof presets[number]) {
  draft.value = { occupancy: preset.occupancy, temperature: preset.temperature, co2: preset.co2 }
  draftEdited.value = true
}

function validDraft(): boolean {
  const { occupancy, temperature, co2 } = draft.value
  return Number.isInteger(occupancy) && occupancy >= 0 && occupancy <= 40 &&
    Number.isFinite(temperature) && temperature >= 10 && temperature <= 45 &&
    Number.isFinite(co2) && co2 >= 350 && co2 <= 5000
}

async function applyInputs() {
  if (!roomDetails.value || !validDraft()) return
  await props.onSetEnvironment(roomDetails.value.building_id, roomDetails.value.room_id,
    draft.value.occupancy, draft.value.temperature, draft.value.co2)
}

function makeRoom(buildingId: string, index: number): RoomSnapshot {
  return {
    building_id: buildingId,
    room_id: `${buildingId}${101 + index}`,
    metrics: {}, units: {},
    actuators: { ventilation: false, ac: false, lighting: false },
    last_updated: null,
  }
}

const displayBuildings = computed<BuildingSummary[]>(() => {
  const ids = [...new Set([...campusBuildings.map((building) => building.id), ...props.campus.buildings.map((building) => building.building_id)])]
  return ids.map((id) => {
    const observed = props.campus.buildings.find((building) => building.building_id === id)
    const rooms = Array.from({ length: 4 }, (_, index) => {
      const roomId = `${id}${101 + index}`
      return observed?.rooms.find((room) => room.room_id === roomId) ?? makeRoom(id, index)
    })
    for (const room of observed?.rooms ?? []) {
      if (!rooms.some((known) => known.room_id === room.room_id)) rooms.push(room)
    }
    return {
      building_id: id, room_count: rooms.length,
      avg_temperature: observed?.avg_temperature ?? null,
      avg_co2: observed?.avg_co2 ?? null,
      total_occupancy: observed?.total_occupancy ?? 0,
      total_energy_w: observed?.total_energy_w ?? 0,
      rooms,
    }
  })
})
const roomDetails = computed(() => displayBuildings.value.flatMap((building) => building.rooms).find((room) => room.room_id === selectedRoom.value) ?? null)
watch(() => [roomDetails.value?.metrics.occupancy, roomDetails.value?.metrics.temperature, roomDetails.value?.metrics.co2], () => {
  if (roomDetails.value && props.controlFeedback[`${roomDetails.value.room_id}-environment`] === 'Aplicado por Edge') {
    draftEdited.value = false
  }
})

const energySeries = computed(() => props.campusHistory.map((p) => p.energyW))
const freshRooms = computed(() => props.campus.buildings.flatMap((building) => building.rooms).filter((room) => isFresh(room)))
const freshRoomCount = computed(() => freshRooms.value.length)
function freshTotal(metric: string): number | null {
  const values = freshRooms.value.filter((room) => isMetricFresh(room, metric, props.nowMs)).map((room) => room.metrics[metric]!)
  return values.length ? values.reduce((total, value) => total + value, 0) : null
}
function freshAverage(metric: string): number | null {
  const readings = freshRooms.value.filter((room) => isMetricFresh(room, metric, props.nowMs)).map((room) => room.metrics[metric]!)
  return readings.length ? readings.reduce((sum, value) => sum + value, 0) / readings.length : null
}
const maxCapacity = computed(() => props.campus.room_count * 40)

const visibleBuildings = computed(() => {
  if (selectedBuilding.value === 'ALL') return displayBuildings.value
  return displayBuildings.value.filter((b) => b.building_id === selectedBuilding.value)
})

function isObserved(room: RoomSnapshot): boolean {
  return hasReading(room)
}

function isFresh(room: RoomSnapshot): boolean {
  return isReadingFresh(room, props.nowMs)
}

async function openRoom(roomId: string) {
  selectedRoom.value = roomId
  selectedBuilding.value = roomId[0] ?? selectedBuilding.value
  deviceFocused.value = false
  draftEdited.value = false
  const room = displayBuildings.value.flatMap((building) => building.rooms).find((item) => item.room_id === roomId)
  draft.value = {
    occupancy: room?.metrics.occupancy ?? 0,
    temperature: room?.metrics.temperature ?? 23,
    co2: room?.metrics.co2 ?? 550,
  }
  await nextTick()
  detailElement.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function selectBuilding(buildingId: string) {
  selectedBuilding.value = buildingId
  selectedRoom.value = null
  deviceFocused.value = false
  if (buildingId !== 'ALL') window.setTimeout(() => {
    if (selectedBuilding.value === buildingId) buildingPlanElement.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, 520)
}

function selectDevice(metric: string) {
  activeDevice.value = metric
  deviceFocused.value = true
}

async function handleToggle(
  buildingId: string,
  roomId: string,
  actuatorType: string,
  current: boolean,
) {
  const key = `${roomId}-${actuatorType}`
  busyKey.value = key
  try {
    await props.onToggleActuator(buildingId, roomId, actuatorType, current)
  } catch {
    // The composable reports delivery errors beside the actuator.
  } finally {
    busyKey.value = null
  }
}
</script>

<template>
  <div>
    <div class="page-heading"><div><p class="eyebrow">CAMPUS VIRTUAL</p><h2>Edificios y aulas</h2><p>Selecciona un edificio y abre un aula para ver sus sensores y actuadores.</p></div><span class="pill" :class="freshRoomCount ? 'ok' : 'warn'">{{ freshRoomCount }} de 12 aulas con lecturas vigentes</span></div>
    <!-- Top Summary KPIs + Live Energy Curve -->
    <div class="summary-row">
      <div class="kpi-card">
        <div class="kpi-label">Demanda total</div>
        <div class="kpi-value">{{ freshTotal('energy')?.toFixed(0) ?? '—' }} W</div>
        <div class="kpi-sub">{{ campus.building_count }} edificios · {{ campus.room_count }} aulas con telemetría</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">Ocupación</div>
        <div class="kpi-value">{{ freshTotal('occupancy') ?? '—' }}</div>
        <div class="kpi-sub">{{ campus.room_count ? `de ${maxCapacity} plazas` : 'sin aulas observadas' }}</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">Temp media</div>
        <div class="kpi-value">{{ freshAverage('temperature')?.toFixed(1) ?? '—' }} °C</div>
        <div class="kpi-sub">Umbral Fog: 28 °C</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">CO₂ medio</div>
        <div class="kpi-value">{{ freshAverage('co2')?.toFixed(0) ?? '—' }}</div>
        <div class="kpi-sub">ppm · Umbral 1000 ppm</div>
      </div>

      <div class="chart-card">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px">
          <span class="kpi-label">Tendencia energética</span>
          <span class="pill info">{{ campusHistory.length }} muestras</span>
        </div>
        <SparklineChart v-if="energySeries.length"
          :values="energySeries"
          color="#2563eb"
          :height="54"
          :width="280"
        />
        <span v-else class="helper-text">Sin muestras todavía</span>
      </div>
    </div>

    <nav class="twin-breadcrumb" aria-label="Ruta del gemelo digital"><button type="button" @click="selectedBuilding = 'ALL'; selectedRoom = null; deviceFocused = false">Campus</button><template v-if="selectedBuilding !== 'ALL'"><span>›</span><button type="button" @click="selectedRoom = null; deviceFocused = false">Edificio {{ selectedBuilding }}</button></template><template v-if="selectedRoom"><span>›</span><button type="button" @click="deviceFocused = false">Aula {{ selectedRoom }}</button></template><template v-if="selectedRoom && deviceFocused"><span>›</span><strong>{{ sensors.find((sensor) => sensor.metric === activeDevice)?.label }}</strong></template></nav>
    <CampusTwinMap :buildings="displayBuildings" :selected-building="selectedBuilding" :now-ms="nowMs" :observed-buildings="campus.buildings.filter((item) => item.rooms.some(hasReading)).map((item) => item.building_id)" :architecture="architecture" :anomalies="campus.recent_anomalies" @select="selectBuilding" />

    <!-- Segmented Building Filter -->
    <div class="toolbar-row">
      <div class="segmented">
        <button
          type="button"
          class="seg-btn"
          :class="{ active: selectedBuilding === 'ALL' }"
          @click="selectedBuilding = 'ALL'; selectedRoom = null"
        >
          Todos ({{ displayBuildings.length }})
        </button>
        <button
          v-for="b in displayBuildings"
          :key="`seg-${b.building_id}`"
          type="button"
          class="seg-btn"
          :class="{ active: selectedBuilding === b.building_id }"
          @click="selectedBuilding = b.building_id; selectedRoom = null"
        >
          Edificio {{ b.building_id }}
        </button>
      </div>

      <span
        v-if="campus.recent_anomalies.length > 0"
        class="pill warn"
      >
        {{ campus.recent_anomalies.length }} alertas recientes
      </span>
    </div>

    <div v-if="campus.buildings.length === 0" class="card campus-info">
      <strong>Campus listo para explorar</strong>
      <p>Se muestra la estructura prevista de 3 edificios y 12 aulas. Las lecturas y estados aparecerán cuando Edge, Fog y Control Plane estén conectados.</p>
    </div>

    <section v-if="selectedBuilding !== 'ALL'" ref="buildingPlanElement" class="building-plan-section">
      <div v-for="building in visibleBuildings" :key="building.building_id">
        <div class="building-section-head"><h2>Edificio {{ building.building_id }}</h2><div class="building-meta"><span>{{ building.room_count }} aulas</span><span>Temp: <strong>{{ building.avg_temperature ?? '—' }} °C</strong></span><span>CO₂: <strong>{{ building.avg_co2 ?? '—' }} ppm</strong></span><span>Ocupación: <strong>{{ building.total_occupancy }}</strong></span></div></div>
        <BuildingFloorPlan :building="building" :selected-room="selectedRoom" :now-ms="nowMs" @select="openRoom" />
      </div>
    </section>
    <section v-if="roomDetails" ref="detailElement" class="card room-detail" aria-label="Detalle del aula">
      <div class="room-detail-header">
        <div>
          <p class="eyebrow">EDIFICIO {{ roomDetails.building_id }} / AULA</p>
          <h2>{{ roomDetails.room_id }}</h2>
          <p class="helper-text">{{ isObserved(roomDetails) ? `Última lectura: ${new Date(roomDetails.last_reading_at ?? roomDetails.last_updated ?? '').toLocaleString()} · ${isFresh(roomDetails) ? 'vigente' : 'desactualizada'}` : 'Aula configurada · esperando telemetría' }}</p>
        </div>
        <button class="btn-secondary" type="button" @click="selectedRoom = null">Cerrar aula ×</button>
      </div>

      <div class="room-interior">
        <ClassroomTwinPlan :room="roomDetails" :draft="draft" :preview="draftEdited" :now-ms="nowMs" :active-device="activeDevice" :pending-commands="pendingCommands" :control-enabled="mqttConnected && isFresh(roomDetails) && connectionState !== 'offline'" @select="selectDevice" @toggle="(actuator) => handleToggle(roomDetails!.building_id, roomDetails!.room_id, actuator, Boolean(roomDetails!.actuators[actuator]))" />
        <div class="room-devices">
          <div class="device-section-head"><h3>Sensores</h3><span class="pill info">4 instalados</span></div>
          <div class="sensor-grid">
            <article v-for="sensor in sensors" :key="sensor.metric" class="sensor-card" :class="{ focused: activeDevice === sensor.metric }" @click="selectDevice(sensor.metric)">
              <div class="device-top"><span class="device-icon">{{ sensor.icon }}</span><span class="device-status" :class="{ live: roomDetails.sensor_enabled?.[sensor.metric] !== false && isFresh(roomDetails) }">{{ roomDetails.sensor_enabled?.[sensor.metric] === false ? 'Desconectado' : roomDetails.metrics[sensor.metric] === undefined ? 'Sin lectura' : !isFresh(roomDetails) ? 'Dato anterior' : 'Lectura vigente' }}</span></div>
              <strong>{{ sensor.label }}</strong>
              <div class="sensor-value">{{ roomDetails.metrics[sensor.metric] ?? '—' }} <small v-if="roomDetails.metrics[sensor.metric] !== undefined">{{ roomDetails.units[sensor.metric] ?? sensor.unit }}</small></div>
              <SparklineChart v-if="roomHistory[roomDetails.room_id]?.[sensor.metric]?.length" :values="roomHistory[roomDetails.room_id]?.[sensor.metric] ?? []" color="#319c86" :height="38" :width="160" />
              <span v-else class="sensor-no-history">Sin historial</span>
              <button type="button" class="sensor-toggle" :disabled="!mqttConnected || Boolean(pendingControls[`${roomDetails.room_id}-sensor-${sensor.metric}`])" @click.stop="onSetSensor(roomDetails.building_id, roomDetails.room_id, sensor.metric, roomDetails.sensor_enabled?.[sensor.metric] === false)">{{ pendingControls[`${roomDetails.room_id}-sensor-${sensor.metric}`] ? 'Esperando Edge…' : roomDetails.sensor_enabled?.[sensor.metric] === false ? 'Reconectar sensor' : 'Desconectar sensor' }}</button>
              <small v-if="controlFeedback[`${roomDetails.room_id}-sensor-${sensor.metric}`]" role="status">{{ controlFeedback[`${roomDetails.room_id}-sensor-${sensor.metric}`] }}</small>
            </article>
          </div>
          <SensorInspector :room="roomDetails" :metric="activeDevice" :now-ms="nowMs" :history="roomHistory[roomDetails.room_id]?.[activeDevice] ?? []" :events="events" :pending="Boolean(pendingControls[`${roomDetails.room_id}-sensor-${activeDevice}`])" :feedback="controlFeedback[`${roomDetails.room_id}-sensor-${activeDevice}`] ?? ''" :mqtt-connected="mqttConnected" @toggle="(metric, enabled) => onSetSensor(roomDetails!.building_id, roomDetails!.room_id, metric, enabled)" />
          <div class="device-section-head actuator-heading"><h3>Actuadores</h3><span class="pill info">3 instalados</span></div>
          <div class="control-mode-row"><div><strong>Control {{ roomDetails.manual_control ? 'manual' : 'automático' }}</strong><small>{{ roomDetails.manual_control ? 'Fog no ejecuta órdenes automáticas en esta aula.' : 'Fog puede emitir órdenes por sus reglas locales.' }}</small></div><button type="button" class="btn-secondary" :disabled="!mqttConnected || Boolean(pendingControls[`${roomDetails.room_id}-mode`])" @click="onSetMode(roomDetails.building_id, roomDetails.room_id, !roomDetails.manual_control)">{{ pendingControls[`${roomDetails.room_id}-mode`] ? 'Esperando Edge…' : roomDetails.manual_control ? 'Activar automático' : 'Activar manual' }}</button></div>
          <p v-if="controlFeedback[`${roomDetails.room_id}-mode`]" class="helper-text" role="status">{{ controlFeedback[`${roomDetails.room_id}-mode`] }}</p>
          <div class="actuator-grid">
            <div v-for="actuator in actuators" :key="actuator.type" class="actuator-card">
              <div class="device-top"><span class="device-icon">{{ actuator.icon }}</span><span class="device-status" :class="{ live: isObserved(roomDetails) }">{{ !isObserved(roomDetails) ? 'Sin confirmar' : pendingCommands[`${roomDetails.room_id}-${actuator.type}`] ? 'Orden pendiente' : roomDetails.actuators[actuator.type] ? 'Encendido' : 'Apagado' }}</span></div>
              <strong>{{ actuator.label }}</strong>
              <button type="button" class="btn-secondary actuator-control" :disabled="!isFresh(roomDetails) || !mqttConnected || busyKey === `${roomDetails.room_id}-${actuator.type}` || Boolean(pendingCommands[`${roomDetails.room_id}-${actuator.type}`])" @click="handleToggle(roomDetails.building_id, roomDetails.room_id, actuator.type, Boolean(roomDetails.actuators[actuator.type]))">{{ !mqttConnected ? 'MQTT sin conexión' : !isObserved(roomDetails) ? 'Esperando Edge' : !isFresh(roomDetails) ? 'Estado desactualizado' : roomDetails.actuators[actuator.type] ? 'Apagar' : 'Encender' }}</button>
              <p v-if="commandFeedback[`${roomDetails.room_id}-${actuator.type}`]" class="helper-text" role="status">{{ commandFeedback[`${roomDetails.room_id}-${actuator.type}`] }}</p>
            </div>
          </div>
        </div>
      </div>
      <div class="room-input-panel">
        <div class="room-input-heading"><div><p class="eyebrow">SIMULADOR EDGE</p><h3>Entradas del aula</h3><p>Modifica el ambiente inicial. Edge continuará la simulación desde estos valores.</p></div><span class="pill" :class="mqttConnected ? 'ok' : 'warn'">{{ mqttConnected ? 'MQTT conectado' : 'MQTT desconectado' }}</span></div>
        <div class="preset-row"><button v-for="preset in presets" :key="preset.label" type="button" class="preset-button" @click="choosePreset(preset)">{{ preset.label }}</button></div>
        <div class="input-controls">
          <label class="room-input"><span>Ocupación <small>personas / 40</small></span><input v-model.number="draft.occupancy" type="range" min="0" max="40" step="1" @input="draftEdited = true"><input v-model.number="draft.occupancy" type="number" min="0" max="40" step="1" aria-label="Ocupación en personas" @input="draftEdited = true"></label>
          <label class="room-input"><span>Temperatura <small>°C</small></span><input v-model.number="draft.temperature" type="range" min="10" max="45" step="0.5" @input="draftEdited = true"><input v-model.number="draft.temperature" type="number" min="10" max="45" step="0.5" aria-label="Temperatura en grados Celsius" @input="draftEdited = true"></label>
          <label class="room-input"><span>CO₂ <small>ppm</small></span><input v-model.number="draft.co2" type="range" min="350" max="5000" step="10" @input="draftEdited = true"><input v-model.number="draft.co2" type="number" min="350" max="5000" step="10" aria-label="CO2 en ppm" @input="draftEdited = true"></label>
        </div>
        <div class="room-input-footer"><p>La potencia se calcula con ocupación y actuadores. Las lecturas reflejan los cambios cuando Edge responde.</p><button type="button" class="btn-primary" :disabled="!mqttConnected || !validDraft() || Boolean(pendingControls[`${roomDetails.room_id}-environment`])" @click="applyInputs">{{ pendingControls[`${roomDetails.room_id}-environment`] ? 'Esperando Edge…' : 'Aplicar al aula' }}</button></div>
        <p v-if="!validDraft()" class="input-error" role="alert">Revisa los rangos: 0–40 personas, 10–45 °C y 350–5000 ppm.</p>
        <p v-if="controlFeedback[`${roomDetails.room_id}-environment`]" class="helper-text" role="status">{{ controlFeedback[`${roomDetails.room_id}-environment`] }}</p>
      </div>
    </section>

    <div v-if="campus.recent_anomalies.length > 0" class="card" style="margin-top: 22px">
      <h2 class="section-title">Últimas anomalías detectadas por Fog</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Hora</th>
              <th>Edificio / Aula</th>
              <th>Regla</th>
              <th>Métrica</th>
              <th>Valor</th>
              <th>Umbral</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="anom in campus.recent_anomalies" :key="anom.event_id">
              <td>{{ new Date(anom.timestamp).toLocaleTimeString() }}</td>
              <td>{{ anom.building_id }} / {{ anom.room_id }}</td>
              <td><span class="pill warn">{{ anom.rule_name }}</span></td>
              <td>{{ anom.metric }}</td>
              <td><strong>{{ anom.value }}</strong></td>
              <td>{{ anom.threshold }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
