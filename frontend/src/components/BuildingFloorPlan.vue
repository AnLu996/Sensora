<script setup lang="ts">
import { computed } from 'vue'
import type { BuildingSummary, RoomSnapshot } from '@/types/campus'
import { roomCondition } from '@/utils/telemetry'

const props = defineProps<{ building: BuildingSummary; selectedRoom: string | null; nowMs: number }>()
const emit = defineEmits<{ select: [roomId: string] }>()
const firstFour = computed(() => props.building.rooms.slice(0, 4))
const extraRooms = computed(() => props.building.rooms.slice(4))
const positions = [
  { x: 27, y: 35 }, { x: 509, y: 35 }, { x: 27, y: 265 }, { x: 509, y: 265 },
]
function status(room: RoomSnapshot) {
  return { unknown: 'Sin lecturas', stale: 'Desactualizada', disconnected: 'Desconectada', warning: 'Advertencia', normal: 'Operativa' }[roomCondition(room, props.nowMs)]
}
function roomColor(room: RoomSnapshot) {
  return roomCondition(room, props.nowMs)
}
function metrics(room: RoomSnapshot) {
  return `${room.metrics.temperature === undefined ? '—' : `${room.metrics.temperature.toFixed(1)} °C`}  ·  ${room.metrics.co2 === undefined ? '—' : `${room.metrics.co2.toFixed(0)} ppm`}  ·  ${room.metrics.occupancy === undefined ? '—' : `${room.metrics.occupancy}/40`}  ·  ${room.metrics.energy === undefined ? '—' : `${room.metrics.energy.toFixed(0)} W`}`
}
</script>

<template>
  <div class="building-plan">
    <div class="building-plan-head"><div><p class="eyebrow">PLANTA INTERACTIVA · EDIFICIO {{ building.building_id }}</p><h3>Selecciona un aula</h3></div><span class="pill info">{{ building.room_count }} aulas</span></div>
    <svg viewBox="0 0 1000 488" role="group" :aria-label="`Plano del edificio ${building.building_id} con cuatro aulas seleccionables`" preserveAspectRatio="xMidYMid meet">
      <defs>
        <pattern id="floorGrid" width="18" height="18" patternUnits="userSpaceOnUse"><path d="M18 0 H0 V18" fill="none" stroke="#355064" stroke-width=".5" /></pattern>
      </defs>
      <rect x="11" y="15" width="978" height="461" rx="7" fill="#142537" stroke="#638199" stroke-width="4" />
      <rect x="11" y="15" width="978" height="461" rx="7" fill="url(#floorGrid)" opacity=".42" />
      <rect x="24" y="227" width="952" height="35" fill="#263e50" stroke="#668296" stroke-width="2" />
      <path d="M45 244 H955" stroke="#5d8192" stroke-width="1" stroke-dasharray="13 12" />
      <text x="500" y="249" text-anchor="middle" fill="#aec6d3" font-size="11" font-weight="700" letter-spacing="3">CIRCULACIÓN</text>
      <g v-for="(room, index) in firstFour" :key="room.room_id" class="building-room" :class="[roomColor(room), { selected: selectedRoom === room.room_id }]" role="button" tabindex="0" :aria-label="`${room.room_id}: ${status(room)}. ${metrics(room)}`" @click="emit('select', room.room_id)" @keydown.enter.prevent="emit('select', room.room_id)" @keydown.space.prevent="emit('select', room.room_id)">
        <rect :x="positions[index]!.x" :y="positions[index]!.y" width="464" height="179" rx="3" class="building-room-fill" />
        <path :d="`M${positions[index]!.x} ${positions[index]!.y + 179} V${positions[index]!.y} H${positions[index]!.x + 464} V${positions[index]!.y + 179}`" fill="none" class="building-room-wall" />
        <path :d="`M${positions[index]!.x + 183} ${index < 2 ? positions[index]!.y + 179 : positions[index]!.y} H${positions[index]!.x + 282}`" stroke="#a1bdca" stroke-width="4" />
        <path v-for="windowIndex in 3" :key="windowIndex" :d="`M${positions[index]!.x + 300 + windowIndex * 42} ${index < 2 ? positions[index]!.y : positions[index]!.y + 179} h24`" stroke="#75bed1" stroke-width="5" />
        <rect :x="positions[index]!.x + 18" :y="positions[index]!.y + 14" width="85" height="21" rx="3" fill="#174342" stroke="#5cbaad" />
        <text :x="positions[index]!.x + 60" :y="positions[index]!.y + 29" text-anchor="middle" fill="#d5f6eb" font-size="12" font-weight="700">PIZARRA</text>
        <g v-for="desk in 20" :key="desk" class="building-mini-desk" :class="{ occupied: room.metrics.occupancy !== undefined && desk <= room.metrics.occupancy / 2 }">
          <rect :x="positions[index]!.x + 145 + ((desk - 1) % 5) * 48" :y="positions[index]!.y + 35 + Math.floor((desk - 1) / 5) * 30" width="25" height="15" rx="2" />
        </g>
        <circle :cx="positions[index]!.x + 412" :cy="positions[index]!.y + 32" r="11" class="building-room-node" />
        <text :x="positions[index]!.x + 32" :y="positions[index]!.y + 158" fill="#f3fbff" font-size="24" font-weight="800">{{ room.room_id }}</text>
        <text :x="positions[index]!.x + 140" :y="positions[index]!.y + 154" fill="#bad3de" font-size="13">{{ metrics(room) }}</text>
        <text :x="positions[index]!.x + 408" :y="positions[index]!.y + 157" text-anchor="middle" fill="#b4d4db" font-size="11">{{ status(room) }}</text>
      </g>
    </svg>
    <div class="building-plan-legend"><span><i class="normal"></i> Operativa</span><span><i class="warning"></i> Advertencia</span><span><i class="stale"></i> Desactualizada</span><span><i class="unknown"></i> Sin lecturas</span><span>Plano ilustrativo; el estado procede de Edge.</span></div>
    <div v-if="extraRooms.length" class="building-extra-rooms"><button v-for="room in extraRooms" :key="room.room_id" type="button" @click="emit('select', room.room_id)">{{ room.room_id }} · {{ status(room) }}</button></div>
  </div>
</template>
