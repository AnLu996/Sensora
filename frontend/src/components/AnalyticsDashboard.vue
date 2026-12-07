<script setup lang="ts">
import { computed, ref } from 'vue'
import TelemetryChart from '@/components/TelemetryChart.vue'
import type { CampusHistoryPoint } from '@/composables/useCampusLive'
import type { ArchitectureSnapshot, CampusSnapshot, MetricsSummary, CampusEvent } from '@/types/campus'
import { isReadingFresh } from '@/utils/telemetry'

const props = defineProps<{ architecture: ArchitectureSnapshot; campus: CampusSnapshot; history: CampusHistoryPoint[]; metrics: MetricsSummary; events: CampusEvent[]; nowMs: number }>()
const windowMinutes = ref(5)
const fogTotal = (key: 'cloud_requests' | 'cloud_bytes' | 'outbox_pending' | 'commands_emitted') =>
  props.architecture.nodes.reduce((total, node) => total + Number(node.remote_metrics?.[key] ?? 0), 0)
const filtered = computed(() => windowMinutes.value === 0 ? props.history : props.history.filter((point) => point.atMs >= props.nowMs - windowMinutes.value * 60000))
const readings = computed(() => props.events.filter((event) => event.event_type === 'sensor_reading'))
const recentReadings = computed(() => readings.value.filter((event) => props.nowMs - Date.parse(event.timestamp) < 60_000))
const freshRooms = computed(() => props.campus.buildings.flatMap((building) => building.rooms).filter((room) => isReadingFresh(room, props.nowMs)).length)
const anomalies = computed(() => props.events.filter((event) => event.event_type === 'anomaly_detected'))
const aggregates = computed(() => props.events.filter((event) => event.event_type === 'sensor_aggregate'))
const energyKwh = computed(() => filtered.value.reduce((total, point, index) => {
  if (index === 0) return total
  const elapsed = (point.atMs - filtered.value[index - 1]!.atMs) / 3600000
  return total + point.energyW * Math.max(0, Math.min(elapsed, 10 / 3600)) / 1000
}, 0))
const rate = computed(() => {
  if (recentReadings.value.length < 2) return null
  const ms = Date.parse(recentReadings.value[0]!.timestamp) - Date.parse(recentReadings.value[recentReadings.value.length - 1]!.timestamp)
  return ms > 0 ? Math.round(recentReadings.value.length * 60000 / ms) : null
})
const buildings = computed(() => props.campus.buildings.map((building) => building.building_id))
const occupied = computed(() => props.campus.buildings.map((building) => building.total_occupancy))
const eventTypes = computed(() => Object.keys(props.metrics.counts_by_type))
const eventCounts = computed(() => eventTypes.value.map((type) => props.metrics.counts_by_type[type] ?? 0))
const chartLabels = computed(() => filtered.value.map((point) => point.ts))
function exportCsv() {
  const lines = ['timestamp,power_w,occupancy,avg_temp_c,avg_co2_ppm', ...filtered.value.map((point) => [point.ts, point.energyW, point.occupancy, point.avgTemp ?? '', point.avgCo2 ?? ''].join(','))]
  const url = URL.createObjectURL(new Blob([lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = 'campuspulse-telemetria.csv'
  anchor.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div class="view-stack">
    <div class="page-heading"><div><p class="eyebrow">TELEMETRÍA OBSERVADA</p><h2>Analytics</h2><p>Series ambientales e infraestructura disponible en el Control Plane.</p></div><div class="controls-row"><select v-model.number="windowMinutes" class="select" aria-label="Ventana temporal"><option :value="1">Último minuto</option><option :value="5">Últimos 5 minutos</option><option :value="0">Toda la sesión</option></select><button type="button" class="btn-secondary" :disabled="!filtered.length" @click="exportCsv">Exportar CSV</button></div></div>
    <div class="analytics-provenance"><span class="pill ok">Observado: {{ readings.length }} lecturas</span><span class="pill info">Derivado: {{ filtered.length }} muestras de pantalla</span><span class="pill info">AWS: métricas en CloudWatch</span></div>
    <div class="summary-row analytics-summary"><div class="kpi-card"><span class="kpi-label">Potencia instantánea</span><strong class="kpi-value">{{ freshRooms ? `${campus.total_energy_w.toFixed(0)} W` : '—' }}</strong><span class="kpi-sub">{{ freshRooms }} aulas con lecturas vigentes</span></div><div class="kpi-card"><span class="kpi-label">Energía integrada</span><strong class="kpi-value">{{ filtered.length > 1 ? `${energyKwh.toFixed(4)} kWh` : '—' }}</strong><span class="kpi-sub">Aproximación de muestras del navegador</span></div><div class="kpi-card"><span class="kpi-label">Ritmo observado</span><strong class="kpi-value">{{ rate === null ? '—' : `${rate}/min` }}</strong><span class="kpi-sub">Eventos del último minuto</span></div><div class="kpi-card"><span class="kpi-label">Anomalías Fog</span><strong class="kpi-value">{{ anomalies.length }}</strong><span class="kpi-sub">{{ aggregates.length }} agregados observados</span></div></div>
    <div class="analytics-grid"><section class="card"><h3 class="section-title">Potencia del campus</h3><TelemetryChart title="Potencia" :labels="chartLabels" :values="filtered.map((point) => point.energyW)" color="#43d7b2" unit="W" /></section><section class="card"><h3 class="section-title">Temperatura media</h3><TelemetryChart title="Temperatura" :labels="chartLabels" :values="filtered.map((point) => point.avgTemp)" color="#eab665" unit="°C" /><p class="helper-text">Umbral Fog por aula: 28 °C.</p></section><section class="card"><h3 class="section-title">CO₂ medio</h3><TelemetryChart title="CO₂" :labels="chartLabels" :values="filtered.map((point) => point.avgCo2)" color="#82abef" unit="ppm" /><p class="helper-text">Umbral Fog por aula: 1000 ppm.</p></section><section class="card"><h3 class="section-title">Ocupación por edificio</h3><TelemetryChart title="Ocupación" :labels="buildings" :values="occupied" color="#43d7b2" unit="personas" kind="bar" /></section><section class="card"><h3 class="section-title">Ocupación total</h3><TelemetryChart title="Ocupación" :labels="chartLabels" :values="filtered.map((point) => point.occupancy)" color="#b3a6ef" unit="personas" /></section><section class="card"><h3 class="section-title">Eventos por tipo</h3><TelemetryChart title="Eventos" :labels="eventTypes" :values="eventCounts" color="#82abef" unit="eventos" kind="bar" /></section></div>
    <section class="card"><h3 class="section-title">Métricas de infraestructura</h3><div class="infra-metrics"><div><span>Throughput de lecturas</span><strong>{{ rate === null ? 'Sin datos' : `${rate}/min` }}</strong><small>Derivado de eventos visibles</small></div><div><span>Eventos conservados</span><strong>{{ metrics.total_events_stored }}</strong><small>Contador del Control Plane</small></div><div><span>Peticiones del Fog a AWS</span><strong>{{ fogTotal('cloud_requests') }}</strong><small>{{ (fogTotal('cloud_bytes') / 1024).toFixed(1) }} KiB desde que arrancaron</small></div><div><span>Cola local pendiente</span><strong>{{ fogTotal('outbox_pending') }}</strong><small>Órdenes emitidas: {{ fogTotal('commands_emitted') }}</small></div></div></section>
    <section class="card"><h3 class="section-title">Fog-Cloud frente a Cloud-only</h3><p class="helper-text">Corrida del 7 de diciembre de 2026: mediana de actuación 44.0 ms (Fog-Cloud) frente a 226.3 ms (Cloud-only), con 97.5 % menos bytes hacia AWS. Detalle en Experiment Lab.</p></section>
    <p class="helper-text">Los gráficos se construyen con muestras observadas en esta sesión. La integración en kWh es aproximada y se reinicia al recargar.</p>
  </div>
</template>
