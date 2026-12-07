<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import type { ArchitectureSnapshot, BuildingSummary, CampusEvent } from '@/types/campus'
import { hasReading, isMetricFresh, isReadingFresh, roomCondition } from '@/utils/telemetry'

const props = defineProps<{
  buildings: BuildingSummary[]
  selectedBuilding: string
  observedBuildings: string[]
  architecture: ArchitectureSnapshot
  anomalies: CampusEvent[]
  nowMs: number
}>()
const emit = defineEmits<{ select: [buildingId: string] }>()

const blocks = [
  { id: 'A', name: 'Ciencias', x: 120, y: 237, w: 210, h: 114, rise: 40, floors: 3 },
  { id: 'B', name: 'Ingeniería', x: 387, y: 191, w: 215, h: 153, rise: 42, floors: 4 },
  { id: 'C', name: 'Administración', x: 655, y: 250, w: 205, h: 105, rise: 38, floors: 2 },
]
const hovered = ref<string | null>(null)
const viewBox = ref('0 0 980 470')
let animationFrame: number | null = null
const fullView = [0, 0, 980, 470]
function targetView(id: string) {
  const block = blocks.find((item) => item.id === id)
  return block ? [block.x - 65, block.y - 125, block.w + 160, block.h + 230] : fullView
}
watch(() => props.selectedBuilding, (id) => {
  if (animationFrame !== null) cancelAnimationFrame(animationFrame)
  const start = viewBox.value.split(' ').map(Number)
  const target = targetView(id)
  const began = performance.now()
  const animate = (time: number) => {
    const fraction = Math.min(1, (time - began) / 480)
    const eased = 1 - Math.pow(1 - fraction, 3)
    viewBox.value = start.map((value, index) => value + (target[index]! - value) * eased).join(' ')
    animationFrame = fraction < 1 ? requestAnimationFrame(animate) : null
  }
  animationFrame = requestAnimationFrame(animate)
})
onUnmounted(() => { if (animationFrame !== null) cancelAnimationFrame(animationFrame) })
const active = computed(() => props.buildings.find((b) => b.building_id === props.selectedBuilding) ?? props.buildings[0])
const observed = (id: string) => props.observedBuildings.includes(id)
const fresh = (id: string) => props.buildings.find((b) => b.building_id === id)?.rooms.some((room) => isReadingFresh(room, props.nowMs)) ?? false
const alert = (id: string) => {
  const building = props.buildings.find((b) => b.building_id === id)
  return building?.rooms.some((room) => roomCondition(room, props.nowMs) === 'warning') ?? false
}
const roomCount = (id: string) => props.buildings.find((b) => b.building_id === id)?.rooms.filter(hasReading).length ?? 0
const sensorsActive = (id: string) => props.buildings.find((b) => b.building_id === id)?.rooms.reduce((sum, room) => sum + ['temperature', 'co2', 'occupancy', 'energy'].filter((metric) => isMetricFresh(room, metric, props.nowMs)).length, 0) ?? 0
const metricValues = (id: string, metric: string) => props.buildings.find((building) => building.building_id === id)?.rooms.filter((room) => isMetricFresh(room, metric, props.nowMs)).map((room) => room.metrics[metric]!) ?? []
const metricTotal = (id: string, metric: string) => {
  const values = metricValues(id, metric)
  return values.length ? values.reduce((total, value) => total + value, 0) : null
}
const metricAverage = (id: string, metric: string) => {
  const values = metricValues(id, metric)
  return values.length ? values.reduce((total, value) => total + value, 0) / values.length : null
}
const alertCount = (id: string) => props.anomalies.filter((event) => event.building_id === id).length
const fogNode = (id: string) => props.architecture.nodes.find((node) => node.buildings.includes(id))
const connectionLabel = (id: string) => {
  const node = fogNode(id)
  if (!observed(id)) return 'Sin telemetría'
  if (!fresh(id)) return 'Lecturas desactualizadas'
  if (node?.status === 'online') return 'Fog conectado'
  return node?.status === 'failed' ? 'Fog caído' : 'Fog sin confirmar'
}
const tooltip = (id: string) => {
  return [`Edificio ${id} · ${blocks.find((item) => item.id === id)?.name}`, `${metricTotal(id, 'occupancy') ?? '—'} personas · ${sensorsActive(id)} sensores con lectura vigente`, `${metricTotal(id, 'energy')?.toFixed(0) ?? '—'} W · ${alertCount(id)} alertas`, `${fogNode(id)?.fog_id ?? 'Fog sin asignar'} · ${connectionLabel(id)}`].join('\n')
}
function select(id: string) { emit('select', id) }
</script>

<template>
  <div class="twin-campus" aria-label="Campus virtual interactivo">
    <div class="twin-campus-stage">
      <div class="twin-stage-title"><span class="twin-live-dot"></span><span>GEMELO DIGITAL · CAMPUS VIRTUAL</span><small>Selecciona un edificio para explorar sus aulas</small><button v-if="selectedBuilding !== 'ALL'" type="button" class="twin-reset-view" @click="select('ALL')">← Campus completo</button></div>
      <svg :viewBox="viewBox" role="group" aria-label="Mapa isométrico interactivo de tres edificios" preserveAspectRatio="xMidYMid meet">
        <defs>
          <pattern id="campusGrid" width="28" height="28" patternUnits="userSpaceOnUse"><path d="M 28 0 L 0 0 0 28" fill="none" stroke="#1b5268" stroke-width=".7" /></pattern>
          <linearGradient id="campusFront" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#285875"/><stop offset="1" stop-color="#142b43"/></linearGradient>
          <linearGradient id="campusSide" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#1b455f"/><stop offset="1" stop-color="#102435"/></linearGradient>
          <filter id="campusGlow"><feGaussianBlur stdDeviation="7"/></filter>
        </defs>
        <path d="M48 339 L507 124 L943 326 L480 459 Z" fill="#0c2535" stroke="#2b7287" stroke-width="2" />
        <path d="M48 339 L507 124 L943 326 L480 459 Z" fill="url(#campusGrid)" opacity=".48" />
        <path d="M175 372 L440 254 L743 387 M366 425 L633 285" fill="none" stroke="#326e82" stroke-width="17" opacity=".32" />
        <path d="M175 372 L440 254 L743 387 M366 425 L633 285" fill="none" stroke="#47c9ce" stroke-width="2" stroke-dasharray="5 10" opacity=".72" />
        <path d="M110 385 L315 390 L450 450 M617 422 L835 410" fill="none" stroke="#315b54" stroke-width="25" opacity=".5" />
        <g fill="#27654f" stroke="#4baa87" stroke-width="1.5" opacity=".85"><circle cx="123" cy="313" r="16"/><circle cx="186" cy="414" r="13"/><circle cx="352" cy="371" r="14"/><circle cx="580" cy="401" r="15"/><circle cx="803" cy="386" r="14"/><circle cx="864" cy="332" r="12"/></g>
        <g stroke="#62a883" stroke-width="1.5" fill="#1d5442"><path d="M116 320 v20 M181 420 v17 M348 376 v19 M579 407 v20 M802 392 v18 M861 336 v17"/><circle cx="116" cy="316" r="11"/><circle cx="181" cy="416" r="9"/><circle cx="348" cy="371" r="10"/><circle cx="579" cy="402" r="11"/><circle cx="802" cy="387" r="10"/><circle cx="861" cy="331" r="8"/></g>
        <g v-for="block in blocks" :key="block.id" class="twin-block" :class="{ selected: selectedBuilding === block.id, unobserved: !observed(block.id), stale: observed(block.id) && !fresh(block.id), alert: alert(block.id) }" role="button" tabindex="0" :aria-label="`Edificio ${block.id} ${block.name}, ${roomCount(block.id)} aulas con lecturas. ${connectionLabel(block.id)}`" @mouseenter="hovered = block.id" @mouseleave="hovered = null" @focus="hovered = block.id" @blur="hovered = null" @click="select(block.id)" @keydown.enter.prevent="select(block.id)" @keydown.space.prevent="select(block.id)">
          <title>{{ tooltip(block.id) }}</title>
          <ellipse :cx="block.x + block.w / 2 + block.rise / 2" :cy="block.y + block.h + 15" :rx="block.w * .6" ry="23" fill="#25bfc2" opacity=".22" filter="url(#campusGlow)" />
          <path :d="`M${block.x} ${block.y} L${block.x + block.rise} ${block.y - block.rise * .5} L${block.x + block.w + block.rise} ${block.y - block.rise * .5} L${block.x + block.w} ${block.y} Z`" fill="#32718a" stroke="#77e4e6" stroke-width="2" />
          <g v-if="block.id === 'A'"><path :d="`M${block.x + 54} ${block.y - 8} l28 -13 h83 l-28 13 Z`" fill="#88a9b0" opacity=".55" stroke="#a8d0d3"/><text :x="block.x + 116" :y="block.y - 13" text-anchor="middle" fill="#d7e9df" font-size="9">LABORATORIOS</text></g>
          <g v-else-if="block.id === 'B'" fill="#315a70" stroke="#a3cddd" stroke-width="1"><path v-for="panel in 4" :key="panel" :d="`M${block.x + panel * 40} ${block.y - 7} l21 -11 h31 l-21 11 Z`" /></g>
          <g v-else><path :d="`M${block.x + 58} ${block.y - 8} l25 -11 h75 l-25 11 Z`" fill="#abc9bd" opacity=".7" stroke="#d9eadf"/></g>
          <path :d="`M${block.x + block.w} ${block.y} L${block.x + block.w + block.rise} ${block.y - block.rise * .5} L${block.x + block.w + block.rise} ${block.y + block.h - block.rise * .5} L${block.x + block.w} ${block.y + block.h} Z`" fill="url(#campusSide)" stroke="#56a9bb" stroke-width="1.5" />
          <rect :x="block.x" :y="block.y" :width="block.w" :height="block.h" fill="url(#campusFront)" stroke="#6ad5d8" stroke-width="1.5" />
          <g v-for="row in block.floors" :key="row">
            <rect v-for="col in 6" :key="col" :x="block.x + 13 + (col - 1) * (block.w - 20) / 6" :y="block.y + 11 + (row - 1) * (block.h - 20) / block.floors" :width="(block.w - 40) / 7" :height="(block.h - 26) / (block.floors * 1.6)" fill="#46bad0" opacity=".33" stroke="#7be5e6" stroke-width=".8" />
          </g>
          <rect :x="block.x + block.w / 2 - 13" :y="block.y + block.h - 31" width="26" height="31" fill="#0a1e2d" stroke="#7db3c0" stroke-width="1.5" />
          <circle :cx="block.x + block.w / 2 + 8" :cy="block.y + block.h - 14" r="1.5" fill="#eab665" />
          <path :d="`M${block.x + block.w / 2 - 18} ${block.y + block.h + 2} l-24 11 h84 l-24 -11`" fill="#426474" stroke="#7697a4" />
          <path :d="`M${block.x + 12} ${block.y + block.h - 9} H${block.x + block.w - 12}`" stroke="#55e2dc" stroke-width="2" opacity=".65" />
          <circle :cx="block.x + block.w / 2" :cy="block.y + 15" r="14" :fill="alert(block.id) ? '#ef936f' : '#5fe6dd'" opacity=".45" filter="url(#campusGlow)" />
          <circle :cx="block.x + block.w / 2" :cy="block.y + 15" r="6" :fill="alert(block.id) ? '#ffae85' : '#73f6e6'" stroke="#e7ffff" stroke-width="2" />
          <path :d="`M${block.x + block.w / 2} ${block.y + 9} V${block.y - 34}`" stroke="#7edbdc" stroke-width="1.5" stroke-dasharray="3 4" />
          <rect :x="block.x + block.w / 2 - 49" :y="block.y - 58" width="98" height="25" rx="5" fill="#122c3c" stroke="#59c9ca" />
          <text :x="block.x + block.w / 2" :y="block.y - 41" text-anchor="middle" fill="#e6feff" font-size="13" font-weight="700">{{ block.id }} · {{ block.name }}</text>
          <text :x="block.x + block.w / 2" :y="block.y + block.h - 19" text-anchor="middle" fill="#eaffff" font-size="16" font-weight="800">{{ block.id }}</text>
        </g>
        <g fill="#75c7d1" opacity=".75"><circle cx="148" cy="379" r="4"/><circle cx="425" cy="388" r="4"/><circle cx="684" cy="406" r="4"/></g>
      </svg>
      <div v-if="hovered && selectedBuilding === 'ALL'" class="twin-hover-tooltip" role="status">{{ tooltip(hovered) }}</div>
      <div class="twin-campus-legend"><span><i></i> Telemetría recibida</span><span><i class="warning"></i> Umbral excedido</span><span><i class="empty"></i> Sin lecturas</span></div>
    </div>
    <aside class="twin-campus-inspector" v-if="active">
      <p class="eyebrow">EDIFICIO SELECCIONADO</p><h3>{{ active.building_id }} · {{ blocks.find((b) => b.id === active?.building_id)?.name ?? 'Edificio' }}</h3>
      <p class="twin-inspector-sub">{{ roomCount(active.building_id) }} / {{ active.room_count }} aulas con lecturas</p>
      <div class="twin-inspector-stat"><span>Temperatura media vigente</span><strong>{{ metricAverage(active.building_id, 'temperature')?.toFixed(1) ?? '—' }} °C</strong></div>
      <div class="twin-inspector-stat"><span>CO₂ medio vigente</span><strong>{{ metricAverage(active.building_id, 'co2')?.toFixed(0) ?? '—' }} ppm</strong></div>
      <div class="twin-inspector-stat"><span>Ocupación vigente</span><strong>{{ metricTotal(active.building_id, 'occupancy') ?? '—' }}</strong></div>
      <div class="twin-inspector-stat"><span>Potencia vigente</span><strong>{{ metricTotal(active.building_id, 'energy')?.toFixed(0) ?? '—' }} W</strong></div>
      <div class="twin-inspector-stat"><span>Sensores activos</span><strong>{{ sensorsActive(active.building_id) }} / {{ active.room_count * 4 }}</strong></div>
      <div class="twin-inspector-stat"><span>Alertas recientes</span><strong>{{ alertCount(active.building_id) }}</strong></div>
      <div class="twin-inspector-stat"><span>Nodo responsable</span><strong>{{ fogNode(active.building_id)?.fog_id ?? '—' }}</strong></div>
      <div class="twin-inspector-stat"><span>Conectividad</span><strong>{{ connectionLabel(active.building_id) }}</strong></div>
      <div class="twin-inspector-rooms"><span>AULAS</span><div><span v-for="room in active.rooms" :key="room.room_id" :class="{ live: roomCondition(room, nowMs) === 'normal', warning: roomCondition(room, nowMs) === 'warning', stale: roomCondition(room, nowMs) === 'stale' }">{{ room.room_id }}</span></div></div>
      <small>La geometría es ilustrativa; los indicadores provienen de Edge.</small>
    </aside>
  </div>
</template>
