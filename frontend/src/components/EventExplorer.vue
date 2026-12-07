<script setup lang="ts">
import { computed, ref } from 'vue'
import { fetchEvents } from '@/services/api'
import JsonInspector from '@/components/JsonInspector.vue'
import TraceWaterfall from '@/components/TraceWaterfall.vue'
import type { CampusEvent, CloudMode } from '@/types/campus'

const props = defineProps<{
  liveEvents: CampusEvent[]
  wsConnected: boolean
}>()

const buildingFilter = ref('')
const typeFilter = ref('')
const traceFilter = ref('')
const searchFilter = ref('')
const paused = ref(false)
const frozenSnapshot = ref<CampusEvent[] | null>(null)
const queriedEvents = ref<CampusEvent[] | null>(null)
const querySource = ref<CloudMode | null>(null)
const selectedEvent = ref<CampusEvent | null>(null)
const loading = ref(false)
const queryError = ref('')
const copyStatus = ref('')
const buildings = computed(() => [...new Set(props.liveEvents.map((event) => event.building_id).filter((id): id is string => Boolean(id)))].sort())

const displayedEvents = computed(() => {
  const base = queriedEvents.value ?? (paused.value ? (frozenSnapshot.value ?? []) : props.liveEvents)
  return base.filter((ev) => {
    if (buildingFilter.value && ev.building_id !== buildingFilter.value) return false
    if (typeFilter.value && ev.event_type !== typeFilter.value) return false
    if (traceFilter.value && !ev.trace_id.includes(traceFilter.value.trim())) return false
    if (searchFilter.value && !`${ev.event_id} ${ev.room_id ?? ''} ${ev.sensor_id ?? ''} ${ev.fog_id ?? ''}`.toLowerCase().includes(searchFilter.value.trim().toLowerCase())) return false
    return true
  })
})
const selectedTrace = computed(() => selectedEvent.value ? displayedEvents.value.filter((event) => event.trace_id === selectedEvent.value?.trace_id).sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp)) : [])
const rawStage = computed(() => selectedTrace.value.find((event) => event.event_type === 'sensor_reading') ?? null)
const fogStage = computed(() => selectedTrace.value.find((event) => ['sensor_aggregate', 'anomaly_detected', 'actuator_command'].includes(event.event_type)) ?? null)
const cloudStage = computed(() => querySource.value === 'cloud' && selectedEvent.value && queriedEvents.value?.some((event) => event.event_id === selectedEvent.value?.event_id) ? selectedEvent.value : null)
const bytes = (event: CampusEvent) => new TextEncoder().encode(JSON.stringify(event)).length
function source(event: CampusEvent): string {
  if (event.event_type === 'sensor_reading' || event.event_type.endsWith('_ack')) return 'Edge'
  if (event.event_type === 'fog_heartbeat' || event.event_type === 'sensor_aggregate' || event.event_type === 'anomaly_detected') return event.fog_id ?? 'Fog'
  return 'Control Plane'
}
function destination(event: CampusEvent): string {
  if (event.event_type === 'sensor_reading') return 'MQTT / Fog'
  if (event.event_type.endsWith('_command')) return 'MQTT / Edge'
  if (event.event_type.endsWith('_ack')) return 'Control Plane'
  return 'Control Plane / Outbox'
}
function state(event: CampusEvent): string { return event.success === false ? 'Rechazado' : event.event_type.endsWith('_ack') && event.success ? 'Confirmado Edge' : 'Observado' }

function badgeClass(eventType: string): string {
  if (eventType === 'anomaly_detected' || eventType === 'failover_event') return 'warn'
  if (eventType === 'actuator_command' || eventType === 'actuator_ack') return 'ok'
  if (eventType === 'sensor_aggregate') return 'violet'
  return 'info'
}

function togglePause() {
  if (!paused.value) {
    frozenSnapshot.value = [...props.liveEvents]
    paused.value = true
  } else {
    frozenSnapshot.value = null
    paused.value = false
  }
}

async function runApiQuery() {
  loading.value = true
  queryError.value = ''
  try {
    const res = await fetchEvents({
      building_id: buildingFilter.value || undefined,
      event_type: typeFilter.value || undefined,
      trace_id: traceFilter.value.trim() || undefined,
      limit: 100,
    })
    queriedEvents.value = res.items
    querySource.value = res.source
    selectedEvent.value = res.items[0] ?? null
  } catch (error) {
    queryError.value = error instanceof Error ? error.message : 'Consulta no disponible'
  } finally {
    loading.value = false
  }
}

function download(format: 'json' | 'csv') {
  const items = displayedEvents.value
  const headers = ['timestamp', 'event_type', 'event_id', 'trace_id', 'building_id', 'room_id', 'sensor_id', 'metric', 'value', 'unit', 'fog_id'] as const
  const csvCell = (value: unknown) => `"${String(value ?? '').replaceAll('"', '""')}"`
  const content = format === 'json' ? JSON.stringify(items, null, 2) : [headers.join(','), ...items.map((event) => headers.map((header) => csvCell(event[header])).join(','))].join('\r\n')
  const url = URL.createObjectURL(new Blob([content], { type: format === 'json' ? 'application/json' : 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `campuspulse-events-${new Date().toISOString().slice(0, 10)}.${format}`
  link.click()
  URL.revokeObjectURL(url)
}

async function copySelected() {
  if (!selectedEvent.value) return
  try {
    await navigator.clipboard.writeText(JSON.stringify(selectedEvent.value, null, 2))
    copyStatus.value = 'JSON copiado'
  } catch {
    copyStatus.value = 'El navegador no permitió copiar'
  }
}

function backToLive() {
  queriedEvents.value = null
  querySource.value = null
}
</script>

<template>
  <div class="split-grid">
    <div class="card">
      <div class="building-section-head">
        <h2 class="section-title" style="margin: 0">Data Explorer</h2>
        <span class="pill" :class="querySource ? 'info' : wsConnected && !paused ? 'ok' : 'warn'">
          {{ querySource ?? (paused ? 'Pausado' : wsConnected ? 'WebSocket en vivo' : 'WebSocket sin conexión') }} · {{ displayedEvents.length }}
        </span>
      </div>

      <div class="controls-row">
        <select v-model="buildingFilter" class="select">
          <option value="">Todos los edificios</option>
          <option v-for="id in buildings" :key="id" :value="id">Edificio {{ id }}</option>
        </select>

        <select v-model="typeFilter" class="select">
          <option value="">Todos los tipos</option>
          <option value="sensor_reading">sensor_reading</option>
          <option value="sensor_aggregate">sensor_aggregate</option>
          <option value="anomaly_detected">anomaly_detected</option>
          <option value="actuator_command">actuator_command</option>
          <option value="actuator_ack">actuator_ack</option>
          <option value="room_control_command">room_control_command</option>
          <option value="room_control_ack">room_control_ack</option>
          <option value="fog_heartbeat">fog_heartbeat</option>
          <option value="failover_event">failover_event</option>
        </select>

        <input
          v-model="traceFilter"
          class="input"
          placeholder="Filtrar por trace_id..."
          style="min-width: 190px; flex: 1"
        />
        <input v-model="searchFilter" class="input" placeholder="Buscar ID, aula, sensor o Fog" aria-label="Buscar eventos" />

        <button type="button" class="btn-secondary" @click="togglePause">
          {{ paused ? 'Reanudar' : 'Pausar stream' }}
        </button>

        <button type="button" class="btn" :disabled="loading" @click="runApiQuery">
          {{ loading ? 'Consultando...' : 'Consultar /api/events' }}
        </button>

        <button v-if="queriedEvents !== null" type="button" class="btn-secondary" @click="backToLive">
          Volver a vivo
        </button>
        <button type="button" class="btn-secondary" :disabled="!displayedEvents.length" @click="download('csv')">Descargar CSV</button>
        <button type="button" class="btn-secondary" :disabled="!displayedEvents.length" @click="download('json')">Descargar JSON</button>
      </div>
      <p v-if="queryError" class="inline-error" role="alert">{{ queryError }}</p>
      <p class="helper-text">Fuente: {{ querySource ?? 'WebSocket / memoria local' }}. Bytes indica el JSON serializado en el navegador; no incluye cabeceras MQTT o HTTP. La descarga incluye los eventos visibles.</p>

      <div v-if="displayedEvents.length === 0" class="empty-state">
        No hay eventos que coincidan con el filtro actual.
      </div>

      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Hora</th>
              <th>Event ID</th>
              <th>Trace ID</th>
              <th>Tipo</th>
              <th>Edif.</th>
              <th>Aula</th>
              <th>Origen</th>
              <th>Destino</th>
              <th>Bytes</th>
              <th>Estado</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="ev in displayedEvents.slice(0, 60)"
              :key="ev.event_id"
              class="clickable"
              :class="{ selected: selectedEvent?.event_id === ev.event_id }"
              @click="selectedEvent = ev"
              @keydown.enter="selectedEvent = ev"
              tabindex="0"
            >
              <td>{{ new Date(ev.timestamp).toLocaleTimeString() }}</td>
              <td class="mono">{{ ev.event_id.slice(0, 8) }}</td>
              <td class="mono">{{ ev.trace_id.slice(0, 8) }}</td>
              <td>
                <span class="pill" :class="badgeClass(ev.event_type)">{{ ev.event_type }}</span>
              </td>
              <td>{{ ev.building_id ?? ev.affected_building_id ?? '—' }}</td>
              <td>{{ ev.room_id ?? '—' }}</td>
              <td>{{ source(ev) }}</td>
              <td>{{ destination(ev) }}</td>
              <td>{{ bytes(ev) }}</td>
              <td>{{ state(ev) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h2 class="section-title">Inspector de payload JSON</h2>
      <div v-if="!selectedEvent" class="empty-state">
        Haz clic en cualquier fila de la tabla para inspeccionar su evento Pydantic completo y su `trace_id`.
      </div>
      <div v-else>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px">
          <span class="pill" :class="badgeClass(selectedEvent.event_type)">
            {{ selectedEvent.event_type }}
          </span>
          <span class="pill info mono">trace: {{ selectedEvent.trace_id.slice(0, 12) }}</span>
        </div>
        <div class="controls-row"><button type="button" class="btn-secondary" @click="copySelected">Copiar JSON</button><span class="helper-text" role="status">{{ copyStatus }}</span></div>
        <h3 class="section-title">Etapas de la traza</h3><TraceWaterfall :events="selectedTrace" />
        <div class="event-stage-grid"><div><strong>Edge RAW</strong><span>{{ rawStage ? `${bytes(rawStage)} bytes` : 'No observado' }}</span><JsonInspector v-if="rawStage" :value="rawStage" /><p v-else>Sin lectura original asociada.</p></div><div><strong>Fog Processed</strong><span>{{ fogStage ? `${bytes(fogStage)} bytes` : 'No observado' }}</span><JsonInspector v-if="fogStage" :value="fogStage" /><p v-else>Sin evento Fog con este trace_id.</p></div><div><strong>Cloud Stored</strong><span>{{ cloudStage ? `${bytes(cloudStage)} bytes` : 'Sin confirmación' }}</span><JsonInspector v-if="cloudStage" :value="cloudStage" /><p v-else>No hay consulta Cloud que confirme persistencia de este evento.</p></div></div>
        <h3 class="section-title">Payload seleccionado</h3><JsonInspector :value="selectedEvent" />
      </div>
    </div>
  </div>
</template>
