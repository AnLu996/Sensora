<script setup lang="ts">
import { computed } from 'vue'
import SparklineChart from '@/components/SparklineChart.vue'
import type { CampusEvent, RoomSnapshot } from '@/types/campus'
import { isMetricFresh, readingTimestamp } from '@/utils/telemetry'

const props = defineProps<{
  room: RoomSnapshot
  metric: string
  history: number[]
  events: CampusEvent[]
  pending: boolean
  feedback: string
  mqttConnected: boolean
  nowMs: number
}>()
const emit = defineEmits<{ toggle: [metric: string, enabled: boolean] }>()
const labels: Record<string, string> = { temperature: 'Temperatura', co2: 'CO₂', occupancy: 'Ocupación', energy: 'Potencia' }
const units: Record<string, string> = { temperature: '°C', co2: 'ppm', occupancy: 'personas', energy: 'W' }
const readings = computed(() => props.events.filter((event) => event.event_type === 'sensor_reading' && event.room_id === props.room.room_id && event.metric === props.metric).slice(0, 4))
const last = computed(() => readings.value[0])
const enabled = computed(() => props.room.sensor_enabled?.[props.metric] !== false)
const fresh = computed(() => isMetricFresh(props.room, props.metric, props.nowMs))
const lastReadLabel = computed(() => {
  const timestamp = last.value?.timestamp ?? props.room.metric_updated_at?.[props.metric] ?? readingTimestamp(props.room)
  return timestamp ? new Date(timestamp).toLocaleString() : 'Sin recibir'
})
const topic = computed(() => `campus/building/${props.room.building_id}/room/${props.room.room_id}/sensor/${props.metric}`)
</script>

<template>
  <section class="sensor-inspector" aria-label="Inspector del sensor seleccionado">
    <div class="sensor-inspector-head"><div><p class="eyebrow">SENSOR SELECCIONADO</p><h3>{{ labels[metric] ?? metric }}</h3><code>{{ room.room_id }}-{{ metric }}</code></div><span class="pill" :class="!enabled ? 'warn' : fresh ? 'ok' : 'info'">{{ !enabled ? 'Desconectado' : fresh ? 'Lectura vigente' : 'Sin lectura vigente' }}</span></div>
    <div class="sensor-inspector-value"><strong>{{ room.metrics[metric] === undefined ? '—' : room.metrics[metric] }}</strong><span>{{ units[metric] }}</span><small v-if="!enabled || !fresh">Última lectura conocida; sin muestras recientes</small></div>
    <SparklineChart v-if="history.length" :values="history" color="#43d7b2" :height="80" :width="350" /><p v-else class="helper-text">Sin historial observado todavía.</p>
    <dl class="sensor-inspector-meta"><div><dt>Última lectura</dt><dd>{{ lastReadLabel }}</dd></div><div><dt>Muestreo</dt><dd>Edge: 2 s por defecto, configurable</dd></div><div><dt>Fog responsable</dt><dd>{{ last?.fog_id ?? `fog-${room.building_id.toLowerCase()} (previsto)` }}</dd></div><div><dt>Topic MQTT</dt><dd><code>{{ topic }}</code></dd></div></dl>
    <div class="sensor-inspector-events"><strong>Eventos recientes</strong><p v-if="!readings.length">Aún no hay eventos de este sensor.</p><div v-for="event in readings" :key="event.event_id"><time>{{ new Date(event.timestamp).toLocaleTimeString() }}</time><span>{{ event.value }} {{ event.unit }}</span><code>{{ event.event_id.slice(0, 8) }}</code></div></div>
    <button type="button" class="btn-secondary" :disabled="!mqttConnected || pending" @click="emit('toggle', metric, !enabled)">{{ pending ? 'Esperando Edge…' : enabled ? 'Desconectar sensor' : 'Reconectar sensor' }}</button><p v-if="feedback" class="helper-text" role="status">{{ feedback }}</p>
  </section>
</template>
