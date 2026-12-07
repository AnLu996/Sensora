<script setup lang="ts">
import { computed } from 'vue'
import type { CampusEvent } from '@/types/campus'

const props = defineProps<{ events: CampusEvent[] }>()
const ordered = computed(() => [...props.events].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp)))
const firstMs = computed(() => ordered.value.length ? Date.parse(ordered.value[0]!.timestamp) : 0)
const spanMs = computed(() => ordered.value.length > 1 ? Math.max(1, Date.parse(ordered.value[ordered.value.length - 1]!.timestamp) - firstMs.value) : 1)
const position = (event: CampusEvent) => Math.min(94, Math.max(0, (Date.parse(event.timestamp) - firstMs.value) / spanMs.value * 90))
function stage(event: CampusEvent) {
  if (event.event_type === 'sensor_reading' || event.event_type === 'actuator_ack' || event.event_type === 'room_control_ack') return 'Edge'
  if (event.event_type === 'sensor_aggregate' || event.event_type === 'anomaly_detected') return 'Fog'
  if (event.event_type === 'actuator_command' || event.event_type === 'room_control_command') return 'Control'
  return event.fog_id ?? 'Sistema'
}
</script>

<template><div class="trace-waterfall"><p v-if="!ordered.length" class="helper-text">No hay eventos correlacionados.</p><div v-for="event in ordered" :key="event.event_id" class="trace-waterfall-row"><span>{{ stage(event) }}</span><div class="trace-waterfall-track"><i :style="{ left: `${position(event)}%` }"></i></div><small>{{ event.event_type }} · +{{ Date.parse(event.timestamp) - firstMs }} ms</small></div><p v-if="ordered.length" class="helper-text">Cada punto representa un timestamp observado. No se inventan etapas de persistencia ni duración entre servicios.</p></div></template>
