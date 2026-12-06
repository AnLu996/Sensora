<script setup lang="ts">
import { computed, ref } from 'vue'
import { fetchEvents } from '@/services/api'
import type { CampusEvent, CloudMode } from '@/types/campus'

const props = defineProps<{
  liveEvents: CampusEvent[]
}>()

const buildingFilter = ref('')
const typeFilter = ref('')
const traceFilter = ref('')
const paused = ref(false)
const frozenSnapshot = ref<CampusEvent[] | null>(null)
const queriedEvents = ref<CampusEvent[] | null>(null)
const querySource = ref<CloudMode | null>(null)
const selectedEvent = ref<CampusEvent | null>(null)
const loading = ref(false)

const displayedEvents = computed(() => {
  const base = queriedEvents.value ?? (paused.value ? (frozenSnapshot.value ?? []) : props.liveEvents)
  return base.filter((ev) => {
    if (buildingFilter.value && ev.building_id !== buildingFilter.value) return false
    if (typeFilter.value && ev.event_type !== typeFilter.value) return false
    if (traceFilter.value && !ev.trace_id.includes(traceFilter.value.trim())) return false
    return true
  })
})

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
  } finally {
    loading.value = false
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
        <h2 class="section-title" style="margin: 0">Event Explorer</h2>
        <span class="pill ok">
          {{ querySource ?? (paused ? 'Pausado' : 'WebSocket en vivo') }} · {{ displayedEvents.length }}
        </span>
      </div>

      <div class="controls-row">
        <select v-model="buildingFilter" class="select">
          <option value="">Todos los edificios</option>
          <option value="A">Edificio A</option>
          <option value="B">Edificio B</option>
          <option value="C">Edificio C</option>
        </select>

        <select v-model="typeFilter" class="select">
          <option value="">Todos los tipos</option>
          <option value="sensor_reading">sensor_reading</option>
          <option value="sensor_aggregate">sensor_aggregate</option>
          <option value="anomaly_detected">anomaly_detected</option>
          <option value="actuator_command">actuator_command</option>
          <option value="actuator_ack">actuator_ack</option>
          <option value="fog_heartbeat">fog_heartbeat</option>
          <option value="failover_event">failover_event</option>
        </select>

        <input
          v-model="traceFilter"
          class="input"
          placeholder="Filtrar por trace_id..."
          style="min-width: 190px; flex: 1"
        />

        <button type="button" class="btn-secondary" @click="togglePause">
          {{ paused ? 'Reanudar' : 'Pausar stream' }}
        </button>

        <button type="button" class="btn" :disabled="loading" @click="runApiQuery">
          {{ loading ? 'Consultando...' : 'Consultar /api/events' }}
        </button>

        <button v-if="queriedEvents !== null" type="button" class="btn-secondary" @click="backToLive">
          Volver a vivo
        </button>
      </div>

      <div v-if="displayedEvents.length === 0" class="empty-state">
        No hay eventos que coincidan con el filtro actual.
      </div>

      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Hora</th>
              <th>Tipo</th>
              <th>Edif.</th>
              <th>Origen</th>
              <th>Detalle</th>
              <th>Trace</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="ev in displayedEvents.slice(0, 60)"
              :key="ev.event_id"
              class="clickable"
              :class="{ selected: selectedEvent?.event_id === ev.event_id }"
              @click="selectedEvent = ev"
            >
              <td>{{ new Date(ev.timestamp).toLocaleTimeString() }}</td>
              <td>
                <span class="pill" :class="badgeClass(ev.event_type)">{{ ev.event_type }}</span>
              </td>
              <td>{{ ev.building_id ?? ev.affected_building_id ?? '—' }}</td>
              <td>{{ ev.room_id ?? ev.fog_id ?? '—' }}</td>
              <td>
                <template v-if="ev.metric !== undefined && ev.value !== undefined">
                  {{ ev.metric }} = {{ ev.value }} {{ ev.unit ?? '' }}
                </template>
                <template v-else-if="ev.actuator_type">
                  {{ ev.actuator_type }} → {{ ev.action }}
                </template>
                <template v-else-if="ev.event_type === 'fog_heartbeat'">
                  epoch={{ ev.epoch }} · {{ ev.active_sensors }} sens.
                </template>
                <template v-else>
                  {{ ev.rule_name ?? ev.failed_fog_id ?? ev.event_id.slice(0, 8) }}
                </template>
              </td>
              <td class="mono">{{ ev.trace_id.slice(0, 8) }}</td>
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
        <pre class="json-box mono">{{ JSON.stringify(selectedEvent, null, 2) }}</pre>
      </div>
    </div>
  </div>
</template>
