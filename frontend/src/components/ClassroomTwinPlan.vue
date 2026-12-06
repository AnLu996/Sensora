<script setup lang="ts">
import { computed, ref } from 'vue'
import type { RoomSnapshot } from '@/types/campus'
import { isReadingFresh } from '@/utils/telemetry'

const props = defineProps<{
  room: RoomSnapshot
  draft: { occupancy: number; temperature: number; co2: number }
  preview: boolean
  activeDevice: string
  pendingCommands: Record<string, string>
  controlEnabled: boolean
  nowMs: number
}>()
const emit = defineEmits<{ select: [metric: string]; toggle: [actuator: string] }>()
const showAirLayer = ref(true)
const fresh = computed(() => isReadingFresh(props.room, props.nowMs))
const validPreview = computed(() => props.preview && Number.isInteger(props.draft.occupancy) && props.draft.occupancy >= 0 && props.draft.occupancy <= 40 && Number.isFinite(props.draft.temperature) && props.draft.temperature >= 10 && props.draft.temperature <= 45 && Number.isFinite(props.draft.co2) && props.draft.co2 >= 350 && props.draft.co2 <= 5000)

const pins = [
  { metric: 'temperature', label: 'Temperatura', symbol: '°', x: 126, y: 96 },
  { metric: 'co2', label: 'CO₂', symbol: 'CO₂', x: 629, y: 111 },
  { metric: 'occupancy', label: 'Ocupación', symbol: '◎', x: 628, y: 359 },
  { metric: 'energy', label: 'Potencia', symbol: 'ϟ', x: 126, y: 351 },
]
const scene = computed(() => ({
  occupancy: validPreview.value ? props.draft.occupancy : props.room.metrics.occupancy,
  temperature: validPreview.value ? props.draft.temperature : props.room.metrics.temperature,
  co2: validPreview.value ? props.draft.co2 : props.room.metrics.co2,
}))
const desks = Array.from({ length: 40 }, (_, index) => ({
  index,
  x: 195 + (index % 8) * 48,
  y: 150 + Math.floor(index / 8) * 48,
}))
const air = computed(() => (scene.value.co2 ?? 0) > 1000 ? 'poor' : (scene.value.co2 ?? 0) > 800 ? 'elevated' : 'normal')
const heat = computed(() => (scene.value.temperature ?? 0) > 28 ? 'hot' : (scene.value.temperature ?? 0) < 19 && scene.value.temperature !== undefined ? 'cold' : 'normal')
const activePin = computed(() => pins.find((pin) => pin.metric === props.activeDevice) ?? pins[0]!)
const deviceValue = computed(() => {
  if (props.activeDevice === 'temperature') return scene.value.temperature === undefined ? '—' : `${scene.value.temperature.toFixed(1)} °C`
  if (props.activeDevice === 'co2') return scene.value.co2 === undefined ? '—' : `${scene.value.co2.toFixed(0)} ppm`
  if (props.activeDevice === 'occupancy') return scene.value.occupancy === undefined ? '—' : `${scene.value.occupancy} / 40`
  return props.room.metrics.energy === undefined ? '—' : `${props.room.metrics.energy.toFixed(0)} W`
})
function select(metric: string) { emit('select', metric) }
function toggle(actuator: string) { if (props.controlEnabled && !props.pendingCommands[`${props.room.room_id}-${actuator}`]) emit('toggle', actuator) }
</script>

<template>
  <div class="classroom-twin">
    <div class="classroom-twin-top"><span class="twin-live-dot" :class="{ stale: !fresh }"></span><strong>PLANO AMBIENTAL · {{ room.room_id }}</strong><button type="button" class="air-layer-toggle" :aria-pressed="showAirLayer" @click="showAirLayer = !showAirLayer">Capa CO₂ {{ showAirLayer ? 'ON' : 'OFF' }}</button><span class="pill" :class="validPreview ? 'warn' : fresh ? 'ok' : 'info'">{{ validPreview ? 'Vista previa' : fresh ? 'Telemetría Edge vigente' : room.last_reading_at || room.last_updated ? 'Lectura desactualizada' : 'Sin lecturas' }}</span></div>
    <svg viewBox="0 0 760 470" role="group" :aria-label="`Plano ilustrativo de ${room.room_id} con ${scene.occupancy ?? 'ocupación desconocida'} puestos ocupados`" preserveAspectRatio="xMidYMid meet" :class="['classroom-svg', `air-${air}`, `heat-${heat}`, { 'lights-off': room.actuators.lighting === false }]">
      <defs>
        <pattern id="classGrid" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M24 0 H0 V24" fill="none" stroke="#26475a" stroke-width=".7" /></pattern>
        <radialGradient id="airWash"><stop stop-color="#dba56a" stop-opacity=".22"/><stop offset="1" stop-color="#dba56a" stop-opacity="0"/></radialGradient>
        <radialGradient id="heatWash"><stop stop-color="#ee775e" stop-opacity=".18"/><stop offset="1" stop-color="#ee775e" stop-opacity="0"/></radialGradient>
        <radialGradient id="coolWash"><stop stop-color="#55aee1" stop-opacity=".18"/><stop offset="1" stop-color="#55aee1" stop-opacity="0"/></radialGradient>
        <radialGradient id="lightWash"><stop stop-color="#f5d994" stop-opacity=".33"/><stop offset="1" stop-color="#f5d994" stop-opacity="0"/></radialGradient>
      </defs>
      <rect x="38" y="34" width="684" height="400" rx="6" class="classroom-shell" />
      <rect x="48" y="44" width="664" height="380" fill="url(#classGrid)" />
      <ellipse v-if="showAirLayer && air !== 'normal'" cx="410" cy="240" rx="320" ry="185" fill="url(#airWash)" />
      <g v-if="showAirLayer && air !== 'normal'" class="co2-particles"><circle v-for="index in 18" :key="index" :cx="140 + ((index * 83) % 510)" :cy="95 + ((index * 47) % 280)" :r="air === 'poor' ? 3 : 2" /></g>
      <ellipse v-if="heat === 'hot'" cx="410" cy="240" rx="320" ry="185" fill="url(#heatWash)" />
      <ellipse v-if="heat === 'cold'" cx="410" cy="240" rx="320" ry="185" fill="url(#coolWash)" />
      <g v-if="room.actuators.lighting !== false" class="twin-light-glow"><ellipse cx="270" cy="185" rx="165" ry="115" fill="url(#lightWash)"/><ellipse cx="525" cy="300" rx="165" ry="115" fill="url(#lightWash)"/></g>
      <path d="M39 34 H722 V434 H39 V34 M42 416 H111" fill="none" class="classroom-wall" />
      <g class="classroom-windows"><rect x="112" y="29" width="95" height="9" rx="2"/><rect x="552" y="29" width="95" height="9" rx="2"/></g>
      <path d="M111 434 A52 52 0 0 1 163 382" fill="none" stroke="#86b7be" stroke-width="2" stroke-dasharray="5 5" />
      <text x="91" y="404" fill="#8fb9bf" font-size="10">ENTRADA</text>
      <rect x="265" y="54" width="232" height="31" rx="4" class="classroom-board" /><text x="381" y="74" text-anchor="middle" fill="#c7eee7" font-size="12" letter-spacing="3">PIZARRA</text>
      <rect x="342" y="99" width="77" height="28" rx="4" class="teacher-desk" /><text x="380" y="118" text-anchor="middle" fill="#b6cbd3" font-size="10">DOCENTE</text>
      <g v-for="desk in desks" :key="desk.index" :class="['twin-desk', { occupied: scene.occupancy !== undefined && desk.index < scene.occupancy, unknown: scene.occupancy === undefined }]">
        <rect :x="desk.x" :y="desk.y" width="34" height="22" rx="3" />
        <circle :cx="desk.x + 17" :cy="desk.y + 30" r="5" />
        <circle v-if="scene.occupancy !== undefined && desk.index < scene.occupancy" :cx="desk.x + 17" :cy="desk.y + 28" r="3" class="student-avatar" />
      </g>
      <g class="twin-actuator clickable" :class="{ on: room.actuators.lighting, pending: pendingCommands[`${room.room_id}-lighting`], disabled: !controlEnabled }" role="button" tabindex="0" :aria-label="`Iluminación: ${room.actuators.lighting ? 'encendida' : 'apagada'}. Activar o desactivar`" @click="toggle('lighting')" @keydown.enter.prevent="toggle('lighting')" @keydown.space.prevent="toggle('lighting')"><title>Iluminación · {{ room.actuators.lighting ? 'ON' : 'OFF' }}</title><rect x="223" y="97" width="48" height="9" rx="4"/><rect x="491" y="97" width="48" height="9" rx="4"/><text x="550" y="107" font-size="10">LUZ</text></g>
      <g class="twin-actuator clickable" :class="{ on: room.actuators.ventilation, pending: pendingCommands[`${room.room_id}-ventilation`], disabled: !controlEnabled }" role="button" tabindex="0" :aria-label="`Ventilación: ${room.actuators.ventilation ? 'encendida' : 'apagada'}. Activar o desactivar`" @click="toggle('ventilation')" @keydown.enter.prevent="toggle('ventilation')" @keydown.space.prevent="toggle('ventilation')"><title>Ventilación · {{ room.actuators.ventilation ? 'ON' : 'OFF' }}</title><rect x="670" y="173" width="27" height="52" rx="5"/><g class="fan-blades"><path d="M683 184 v-10 M683 184 l9 6 M683 184 l-9 6" /></g><text x="620" y="242" font-size="10">VENT.</text></g>
      <g class="twin-actuator clickable" :class="{ on: room.actuators.ac, pending: pendingCommands[`${room.room_id}-ac`], disabled: !controlEnabled }" role="button" tabindex="0" :aria-label="`Climatización: ${room.actuators.ac ? 'encendida' : 'apagada'}. Activar o desactivar`" @click="toggle('ac')" @keydown.enter.prevent="toggle('ac')" @keydown.space.prevent="toggle('ac')"><title>Aire acondicionado · {{ room.actuators.ac ? 'ON' : 'OFF' }}</title><rect x="62" y="181" width="27" height="51" rx="5"/><path d="M97 191 H118 M97 206 H123 M97 221 H118"/><text x="60" y="250" font-size="10">A/C</text></g>
      <path v-if="room.actuators.ventilation" class="twin-airflow" d="M640 186 C610 161 570 177 545 165 M640 204 C600 229 568 198 540 220 M640 219 C595 255 567 249 542 269" fill="none" />
      <path v-if="room.actuators.ac" class="twin-coldflow" d="M99 193 C132 175 150 185 173 170 M99 210 C135 208 153 200 171 217 M99 226 C135 239 151 235 176 252" fill="none" />
      <g v-for="pin in pins" :key="pin.metric" class="twin-pin" :class="{ active: activeDevice === pin.metric, disconnected: room.sensor_enabled?.[pin.metric] === false }" role="button" tabindex="0" :aria-label="`Seleccionar sensor de ${pin.label}`" @click="select(pin.metric)" @keydown.enter.prevent="select(pin.metric)" @keydown.space.prevent="select(pin.metric)">
        <circle :cx="pin.x" :cy="pin.y" r="23" class="pin-halo"/><circle :cx="pin.x" :cy="pin.y" r="16" class="pin-disc"/><text :x="pin.x" :y="pin.y + 4" text-anchor="middle" class="pin-text" :font-size="pin.metric === 'co2' ? 9 : 16">{{ pin.symbol }}</text>
      </g>
    </svg>
    <div class="classroom-twin-readout"><div><span>DISPOSITIVO SELECCIONADO</span><strong>{{ activePin.label }} <small>{{ room.sensor_enabled?.[activePin.metric] === false ? '· desconectado' : '' }}</small></strong></div><b>{{ deviceValue }}</b></div>
    <div class="classroom-twin-key"><span><i class="seat-key occupied"></i> Puesto ocupado</span><span><i class="seat-key"></i> Libre</span><span><i class="seat-key unknown"></i> Sin dato</span></div>
    <p>Los puestos representan una distribución ilustrativa del conteo. {{ validPreview ? 'La vista previa muestra los valores editados; aplícalos para enviarlos a Edge.' : preview ? 'Los valores editados están fuera de rango; se muestra la última lectura.' : 'El ambiente y los actuadores reflejan las últimas lecturas y confirmaciones recibidas.' }}</p>
  </div>
</template>
