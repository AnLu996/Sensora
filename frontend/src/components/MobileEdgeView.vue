<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import {
  Activity,
  ArrowLeft,
  Flame,
  Lightbulb,
  Pause,
  Play,
  Radio,
  RotateCcw,
  Send,
  Smartphone,
  Wind,
  Wifi,
  WifiOff,
  Zap,
} from '@lucide/vue'
import { useMobileEdge } from '@/composables/useMobileEdge'
import type { BuildingId, EdgeActuator, EdgeMetric } from '@/utils/mobileEdgeSim'

const router = useRouter()
const {
  brokerUrl,
  connectionState,
  lastError,
  intervalSeconds,
  simulating,
  room,
  roomIdValid,
  fogTarget,
  tickCount,
  publishedCount,
  commandsReceived,
  acksPublished,
  lastSentAt,
  trafficLogs,
  connect,
  disconnect,
  sendTickNow,
  toggleSimulation,
  setBuilding,
  applyPreset,
  toggleSensor,
  toggleActuatorLocal,
} = useMobileEdge()

const isConnected = computed(() => connectionState.value === 'connected')

const statusLabel = computed(() => {
  switch (connectionState.value) {
    case 'connected':
      return 'MQTT WS conectado'
    case 'connecting':
      return 'Conectando…'
    case 'reconnecting':
      return 'Reconectando…'
    case 'error':
      return 'Error de conexión'
    default:
      return 'Desconectado'
  }
})

const statusClass = computed(() => {
  if (connectionState.value === 'connected') return 'ok'
  if (connectionState.value === 'connecting' || connectionState.value === 'reconnecting') return 'warn'
  return 'danger'
})

const metricCards = computed<
  Array<{
    key: EdgeMetric
    label: string
    unit: string
    min: number
    max: number
    step: number
    value: number
  }>
>(() => [
  {
    key: 'temperature',
    label: 'Temperatura',
    unit: '°C',
    min: 14,
    max: 40,
    step: 0.5,
    value: room.temperature,
  },
  {
    key: 'co2',
    label: 'CO₂',
    unit: 'ppm',
    min: 380,
    max: 2500,
    step: 25,
    value: room.co2,
  },
  {
    key: 'occupancy',
    label: 'Ocupación',
    unit: 'pers',
    min: 0,
    max: 40,
    step: 1,
    value: room.occupancy,
  },
  {
    key: 'energy',
    label: 'Energía',
    unit: 'W',
    min: 0,
    max: 1500,
    step: 10,
    value: room.energy,
  },
])

const actuatorItems: Array<{ key: EdgeActuator; label: string }> = [
  { key: 'ventilation', label: 'Ventilación' },
  { key: 'ac', label: 'Aire Acond.' },
  { key: 'lighting', label: 'Iluminación' },
]

function updateMetricValue(metric: EdgeMetric, raw: string) {
  const numeric = Number(raw)
  if (!Number.isFinite(numeric)) return
  room[metric] = metric === 'occupancy' ? Math.max(0, Math.min(40, Math.round(numeric))) : numeric
}

onMounted(() => {
  connect()
})
</script>

<template>
  <div class="mobile-edge-shell">
    <header class="mobile-header">
      <button type="button" class="mobile-back-btn" @click="router.push({ name: 'campus' })">
        <ArrowLeft :size="16" />
        <span>Consola</span>
      </button>
      <div class="mobile-title">
        <span class="mobile-badge">
          <Smartphone :size="15" />
          EDGE WEB · MQTT WS
        </span>
        <h1>Simulador Móvil</h1>
      </div>
      <span class="pill" :class="statusClass">
        <span class="dot"></span>
        {{ statusLabel }}
      </span>
    </header>

    <section class="mobile-card">
      <div class="card-head">
        <div>
          <p class="eyebrow">TRANSPORTE DIRECTO AL BROKER</p>
          <h2>Conexión MQTT sobre WebSocket</h2>
        </div>
        <button
          type="button"
          class="action-btn"
          :class="isConnected ? 'secondary' : 'primary'"
          @click="isConnected ? disconnect() : connect()"
        >
          <Wifi v-if="!isConnected" :size="15" />
          <WifiOff v-else :size="15" />
          {{ isConnected ? 'Desconectar' : 'Conectar' }}
        </button>
      </div>

      <label class="field-label" for="mqtt-ws-url">Broker WebSocket URL</label>
      <div class="url-row">
        <input
          id="mqtt-ws-url"
          v-model="brokerUrl"
          class="field-input mono"
          type="url"
          placeholder="ws://localhost:5173/mqtt"
        />
        <button type="button" class="action-btn secondary" @click="connect()">Aplicar</button>
      </div>
      <p class="hint-text">
        Publica directo a Mosquitto (<code class="mono">ws://</code>) →
        <strong class="mono">{{ fogTarget }}</strong> → Control Plane / Cloud.
      </p>
      <p v-if="lastError" class="error-inline" role="alert">{{ lastError }}</p>
    </section>

    <section class="mobile-card">
      <div class="card-head">
        <div>
          <p class="eyebrow">NODO VIRTUAL</p>
          <h2>Edificio, aula y ritmo</h2>
        </div>
        <span class="pill info mono">{{ room.buildingId }} / {{ room.roomId }}</span>
      </div>

      <div class="controls-grid">
        <div>
          <span class="field-label">Edificio</span>
          <div class="segmented">
            <button
              v-for="b in (['A', 'B', 'C'] as BuildingId[])"
              :key="b"
              type="button"
              class="seg-btn"
              :class="{ active: room.buildingId === b }"
              @click="setBuilding(b)"
            >
              {{ b }}
            </button>
          </div>
        </div>

        <div>
          <label class="field-label" for="mobile-room-id">Aula (room_id)</label>
          <input
            id="mobile-room-id"
            v-model="room.roomId"
            class="field-input mono"
            type="text"
            placeholder="A-MOBILE-1"
          />
          <p v-if="!roomIdValid" class="error-inline">Usa solo letras, números, - o _.</p>
        </div>

        <div>
          <span class="field-label">Intervalo</span>
          <div class="segmented">
            <button
              v-for="sec in [1, 2, 5]"
              :key="sec"
              type="button"
              class="seg-btn"
              :class="{ active: intervalSeconds === sec }"
              @click="intervalSeconds = sec"
            >
              {{ sec }}s
            </button>
          </div>
        </div>
      </div>

      <div class="run-row">
        <button
          type="button"
          class="action-btn full"
          :class="simulating ? 'danger' : 'primary'"
          :disabled="!isConnected || !roomIdValid"
          @click="toggleSimulation"
        >
          <Pause v-if="simulating" :size="16" />
          <Play v-else :size="16" />
          {{ simulating ? 'Pausar simulación' : 'Iniciar simulación continua' }}
        </button>
        <button
          type="button"
          class="action-btn secondary"
          :disabled="!isConnected || !roomIdValid"
          @click="sendTickNow(true)"
        >
          <Send :size="15" />
          Enviar 1 tick
        </button>
      </div>

      <div class="stats-strip">
        <div>
          <small>Ticks</small>
          <strong class="mono">{{ tickCount }}</strong>
        </div>
        <div>
          <small>Lecturas TX</small>
          <strong class="mono">{{ publishedCount }}</strong>
        </div>
        <div>
          <small>Comandos RX</small>
          <strong class="mono">{{ commandsReceived }}</strong>
        </div>
        <div>
          <small>ACKs TX</small>
          <strong class="mono">{{ acksPublished }}</strong>
        </div>
      </div>
      <p v-if="lastSentAt" class="hint-text">Último envío: <span class="mono">{{ lastSentAt }}</span></p>
    </section>

    <section class="mobile-card">
      <div class="card-head">
        <div>
          <p class="eyebrow">DISPARADORES RÁPIDOS</p>
          <h2>Escenarios de prueba Fog / Cloud</h2>
        </div>
      </div>
      <div class="preset-grid">
        <button type="button" class="preset-btn warn" @click="applyPreset('high_co2')">
          <Wind :size="15" />
          <span>Pico CO₂ (1350 ppm)</span>
        </button>
        <button type="button" class="preset-btn danger" @click="applyPreset('high_temp')">
          <Flame :size="15" />
          <span>Calor (31.5 °C)</span>
        </button>
        <button type="button" class="preset-btn violet" @click="applyPreset('empty_energy')">
          <Zap :size="15" />
          <span>Sala vacía + energía</span>
        </button>
        <button type="button" class="preset-btn ok" @click="applyPreset('normal')">
          <RotateCcw :size="15" />
          <span>Normalizar valores</span>
        </button>
      </div>
    </section>

    <section class="mobile-card">
      <div class="card-head">
        <div>
          <p class="eyebrow">SENSORES SIMULADOS</p>
          <h2>Telemetría del aula</h2>
        </div>
      </div>
      <div class="metrics-grid">
        <article
          v-for="item in metricCards"
          :key="item.key"
          class="metric-tile"
          :class="{ disabled: !room.sensorEnabled[item.key] }"
        >
          <div class="metric-top">
            <span>{{ item.label }}</span>
            <button
              type="button"
              class="sensor-toggle"
              :class="room.sensorEnabled[item.key] ? 'on' : 'off'"
              @click="toggleSensor(item.key)"
            >
              {{ room.sensorEnabled[item.key] ? 'Activo' : 'Off' }}
            </button>
          </div>
          <div class="metric-val mono">
            {{ item.key === 'occupancy' ? Math.round(item.value) : item.value.toFixed(1) }}
            <small>{{ item.unit }}</small>
          </div>
          <input
            type="range"
            class="slider"
            :min="item.min"
            :max="item.max"
            :step="item.step"
            :value="item.value"
            @input="updateMetricValue(item.key, ($event.target as HTMLInputElement).value)"
          />
        </article>
      </div>
    </section>

    <section class="mobile-card">
      <div class="card-head">
        <div>
          <p class="eyebrow">ACTUADORES BIDIRECCIONALES</p>
          <h2>Estado y respuesta a Fog</h2>
        </div>
        <button
          type="button"
          class="sensor-toggle"
          :class="room.manualControl ? 'off' : 'on'"
          @click="room.manualControl = !room.manualControl"
        >
          {{ room.manualControl ? 'Modo manual' : 'Auto (Fog)' }}
        </button>
      </div>
      <div class="actuators-row">
        <button
          v-for="act in actuatorItems"
          :key="act.key"
          type="button"
          class="actuator-chip"
          :class="{ active: room.actuators[act.key] }"
          @click="toggleActuatorLocal(act.key)"
        >
          <Lightbulb v-if="act.key === 'lighting'" :size="15" />
          <Wind v-else-if="act.key === 'ventilation'" :size="15" />
          <Activity v-else :size="15" />
          <span>{{ act.label }}</span>
          <strong class="mono">{{ room.actuators[act.key] ? 'ON' : 'OFF' }}</strong>
        </button>
      </div>
    </section>

    <section class="mobile-card">
      <div class="card-head">
        <div>
          <p class="eyebrow">TRAZA MQTT EN VIVO</p>
          <h2>Últimos paquetes TX / RX</h2>
        </div>
        <Radio :size="16" class="text-emerald-400" />
      </div>
      <p v-if="!trafficLogs.length" class="hint-text">
        Aún no hay mensajes. Conecta y presiona «Enviar 1 tick» o inicia la simulación.
      </p>
      <ul v-else class="traffic-list">
        <li v-for="entry in trafficLogs" :key="entry.id" class="traffic-row">
          <span class="dir-tag mono" :class="entry.direction">{{ entry.direction.toUpperCase() }}</span>
          <div class="traffic-body">
            <div class="traffic-summary">{{ entry.summary }}</div>
            <div class="traffic-topic mono">{{ entry.at }} · {{ entry.topic }}</div>
          </div>
        </li>
      </ul>
    </section>
  </div>
</template>

<style scoped>
.mobile-edge-shell {
  max-width: 680px;
  margin: 0 auto;
  padding: 16px 14px 48px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.mobile-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
}

.mobile-back-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 12px;
  border-radius: 9px;
  border: 1px solid var(--border);
  background: var(--surface);
  cursor: pointer;
  font-size: 0.84rem;
}

.mobile-title {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.mobile-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 0.7rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--accent);
}

.mobile-title h1 {
  margin: 0;
  font-size: 1.2rem;
}

.mobile-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.card-head h2 {
  margin: 2px 0 0;
  font-size: 0.98rem;
}

.field-label {
  display: block;
  font-size: 0.76rem;
  color: var(--muted);
  margin-bottom: 5px;
}

.url-row,
.run-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.field-input {
  flex: 1 1 200px;
  min-width: 0;
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  border-radius: 9px;
  padding: 8px 10px;
  font-size: 0.84rem;
}

.controls-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
}

.segmented {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 6px;
}

.seg-btn {
  padding: 8px 6px;
  border-radius: 9px;
  border: 1px solid var(--border);
  background: var(--surface-subtle);
  cursor: pointer;
  font-weight: 600;
  font-size: 0.84rem;
}

.seg-btn.active {
  background: var(--ok-bg);
  border-color: var(--accent);
  color: var(--accent);
}

.action-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 9px 14px;
  border-radius: 10px;
  border: 1px solid var(--border);
  cursor: pointer;
  font-weight: 600;
  font-size: 0.86rem;
}

.action-btn.full {
  flex: 1 1 220px;
}

.action-btn.primary {
  background: var(--accent);
  color: #07201a;
  border-color: var(--accent);
}

.action-btn.secondary {
  background: var(--surface-subtle);
  color: var(--text);
}

.action-btn.danger {
  background: var(--danger-bg);
  color: var(--danger);
  border-color: var(--danger);
}

.action-btn:disabled {
  opacity: 0.48;
  cursor: not-allowed;
}

.stats-strip {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  padding: 10px;
  border-radius: 10px;
  background: var(--surface-subtle);
  text-align: center;
}

.stats-strip small {
  display: block;
  font-size: 0.7rem;
  color: var(--muted);
}

.stats-strip strong {
  font-size: 1rem;
}

.preset-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));
  gap: 8px;
}

.preset-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 9px 10px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface-subtle);
  cursor: pointer;
  font-size: 0.82rem;
  font-weight: 600;
}

.preset-btn.warn {
  border-color: rgba(234, 182, 101, 0.45);
  color: var(--warn);
}

.preset-btn.danger {
  border-color: rgba(245, 138, 130, 0.45);
  color: var(--danger);
}

.preset-btn.violet {
  border-color: rgba(182, 162, 235, 0.45);
  color: var(--violet);
}

.preset-btn.ok {
  border-color: rgba(67, 215, 178, 0.45);
  color: var(--accent);
}

.metrics-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
}

.metric-tile {
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  border-radius: 11px;
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.metric-tile.disabled {
  opacity: 0.55;
}

.metric-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 0.8rem;
  color: var(--text-secondary);
}

.metric-val {
  font-size: 1.25rem;
  font-weight: 700;
}

.metric-val small {
  font-size: 0.74rem;
  color: var(--muted);
  font-weight: 500;
}

.slider {
  width: 100%;
  accent-color: var(--accent);
}

.sensor-toggle {
  padding: 3px 8px;
  border-radius: 999px;
  border: 1px solid var(--border);
  font-size: 0.72rem;
  cursor: pointer;
}

.sensor-toggle.on {
  background: var(--ok-bg);
  color: var(--accent);
  border-color: rgba(67, 215, 178, 0.45);
}

.sensor-toggle.off {
  background: var(--danger-bg);
  color: var(--danger);
  border-color: rgba(245, 138, 130, 0.45);
}

.actuators-row {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}

.actuator-chip {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 10px 6px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface-subtle);
  cursor: pointer;
  font-size: 0.78rem;
}

.actuator-chip.active {
  background: var(--ok-bg);
  border-color: var(--accent);
  color: var(--accent);
}

.traffic-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 7px;
  max-height: 280px;
  overflow-y: auto;
}

.traffic-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 7px 9px;
  border-radius: 9px;
  background: var(--surface-subtle);
  font-size: 0.78rem;
}

.dir-tag {
  padding: 2px 6px;
  border-radius: 6px;
  font-size: 0.68rem;
  font-weight: 700;
}

.dir-tag.tx {
  background: var(--ok-bg);
  color: var(--accent);
}

.dir-tag.rx {
  background: var(--violet-bg);
  color: var(--violet);
}

.traffic-body {
  min-width: 0;
  flex: 1;
}

.traffic-topic {
  font-size: 0.7rem;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hint-text {
  margin: 0;
  font-size: 0.78rem;
  color: var(--muted);
}

.error-inline {
  margin: 0;
  font-size: 0.78rem;
  color: var(--danger);
}
</style>
