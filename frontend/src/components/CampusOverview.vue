<script setup lang="ts">
import { computed, ref } from 'vue'
import SparklineChart from '@/components/SparklineChart.vue'
import type { CampusHistoryPoint } from '@/composables/useCampusLive'
import type { CampusSnapshot, RoomSnapshot } from '@/types/campus'

const props = defineProps<{
  campus: CampusSnapshot
  campusHistory: CampusHistoryPoint[]
  roomHistory: Record<string, Record<string, number[]>>
  onToggleActuator: (
    buildingId: string,
    roomId: string,
    actuatorType: string,
    currentState: boolean,
  ) => Promise<void>
}>()

const selectedBuilding = ref<string>('ALL')
const busyKey = ref<string | null>(null)

const energySeries = computed(() => props.campusHistory.map((p) => p.energyW))
const latestPoint = computed(() => props.campusHistory[props.campusHistory.length - 1] ?? null)
const maxCapacity = computed(() => Math.max(1, props.campus.room_count * 40))

const visibleBuildings = computed(() => {
  if (selectedBuilding.value === 'ALL') return props.campus.buildings
  return props.campus.buildings.filter((b) => b.building_id === selectedBuilding.value)
})

function isRoomAlert(room: RoomSnapshot): boolean {
  return (room.metrics.temperature ?? 0) > 28 || (room.metrics.co2 ?? 0) > 1000
}

function actuatorClass(act: string, isOn: boolean): string {
  if (!isOn) return ''
  if (act === 'ac') return 'on ac-on'
  if (act === 'ventilation') return 'on vent-on'
  if (act === 'lighting') return 'on light-on'
  return 'on'
}

function actuatorLabel(act: string): string {
  if (act === 'ac') return 'AC'
  if (act === 'ventilation') return 'Ventilación'
  if (act === 'lighting') return 'Luz'
  return act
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
  } finally {
    busyKey.value = null
  }
}
</script>

<template>
  <div>
    <!-- Top Summary KPIs + Live Energy Curve -->
    <div class="summary-row">
      <div class="kpi-card">
        <div class="kpi-label">Demanda total</div>
        <div class="kpi-value">{{ campus.total_energy_w.toFixed(0) }} W</div>
        <div class="kpi-sub">{{ campus.building_count }} edificios · {{ campus.room_count }} aulas</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">Ocupación</div>
        <div class="kpi-value">{{ campus.total_occupancy }}</div>
        <div class="kpi-sub">de {{ maxCapacity }} plazas</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">Temp media</div>
        <div class="kpi-value">{{ latestPoint?.avgTemp ?? '—' }} °C</div>
        <div class="kpi-sub">Umbral Fog: 28 °C</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">CO₂ medio</div>
        <div class="kpi-value">{{ latestPoint?.avgCo2 ?? '—' }}</div>
        <div class="kpi-sub">ppm · Umbral 1000 ppm</div>
      </div>

      <div class="chart-card">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px">
          <span class="kpi-label">Tendencia energética</span>
          <span class="pill info">{{ campusHistory.length }} muestras</span>
        </div>
        <SparklineChart
          :values="energySeries.length ? energySeries : [campus.total_energy_w]"
          color="#2563eb"
          :height="54"
          :width="280"
        />
      </div>
    </div>

    <!-- Segmented Building Filter -->
    <div v-if="campus.buildings.length > 0" class="toolbar-row">
      <div class="segmented">
        <button
          type="button"
          class="seg-btn"
          :class="{ active: selectedBuilding === 'ALL' }"
          @click="selectedBuilding = 'ALL'"
        >
          Todos ({{ campus.building_count }})
        </button>
        <button
          v-for="b in campus.buildings"
          :key="`seg-${b.building_id}`"
          type="button"
          class="seg-btn"
          :class="{ active: selectedBuilding === b.building_id }"
          @click="selectedBuilding = b.building_id"
        >
          Edificio {{ b.building_id }} · {{ b.total_energy_w.toFixed(0) }} W
        </button>
      </div>

      <span
        v-if="campus.recent_anomalies.length > 0"
        class="pill warn"
      >
        {{ campus.recent_anomalies.length }} alertas recientes
      </span>
    </div>

    <div v-if="campus.buildings.length === 0" class="card empty-state">
      Esperando lecturas del simulador Edge por MQTT (`python -m edge.simulator --buildings 3 --rooms 4`)...
    </div>

    <!-- Clean Apple Home-style Building Sections & Classroom Tiles -->
    <div v-else class="building-stack">
      <section v-for="building in visibleBuildings" :key="building.building_id">
        <div class="building-section-head">
          <h2>Edificio {{ building.building_id }}</h2>
          <div class="building-meta">
            <span>{{ building.room_count }} aulas</span>
            <span>Temp prom: <strong>{{ building.avg_temperature ?? '—' }} °C</strong></span>
            <span>CO₂ prom: <strong>{{ building.avg_co2 ?? '—' }} ppm</strong></span>
            <span>Ocupación: <strong>{{ building.total_occupancy }}</strong></span>
            <span>Consumo: <strong>{{ building.total_energy_w.toFixed(1) }} W</strong></span>
          </div>
        </div>

        <div class="rooms-grid">
          <div
            v-for="room in building.rooms"
            :key="room.room_id"
            class="room-tile"
            :class="{ alert: isRoomAlert(room) }"
          >
            <div class="room-tile-head">
              <span class="room-name">{{ room.room_id }}</span>
              <span class="pill" :class="isRoomAlert(room) ? 'warn' : 'ok'">
                <span class="dot"></span>
                {{ isRoomAlert(room) ? 'Alerta' : 'Normal' }}
              </span>
            </div>

            <div class="room-readings">
              <div class="reading-item">
                <span class="reading-label">Temperatura</span>
                <span class="reading-val" :class="{ hot: (room.metrics.temperature ?? 0) > 28 }">
                  {{ room.metrics.temperature ?? '—' }} °C
                </span>
              </div>
              <div class="reading-item">
                <span class="reading-label">CO₂</span>
                <span class="reading-val" :class="{ hot: (room.metrics.co2 ?? 0) > 1000 }">
                  {{ room.metrics.co2 ?? '—' }} ppm
                </span>
              </div>
              <div class="reading-item">
                <span class="reading-label">Ocupación</span>
                <span class="reading-val">{{ room.metrics.occupancy ?? '—' }} / 40</span>
              </div>
              <div class="reading-item">
                <span class="reading-label">Consumo</span>
                <span class="reading-val">{{ room.metrics.energy ?? '—' }} W</span>
              </div>
            </div>

            <div class="actuator-row">
              <button
                v-for="act in ['ac', 'ventilation', 'lighting']"
                :key="act"
                type="button"
                class="switch-pill"
                :class="actuatorClass(act, Boolean(room.actuators[act]))"
                :disabled="busyKey === `${room.room_id}-${act}`"
                @click="
                  handleToggle(
                    building.building_id,
                    room.room_id,
                    act,
                    Boolean(room.actuators[act]),
                  )
                "
              >
                {{ actuatorLabel(act) }} · {{ room.actuators[act] ? 'ON' : 'OFF' }}
              </button>
            </div>
          </div>
        </div>
      </section>
    </div>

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
