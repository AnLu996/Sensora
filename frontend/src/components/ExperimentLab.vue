<script setup lang="ts">
import { computed, ref } from 'vue'
import { requestPrediction } from '@/services/api'
import type { CampusSnapshot, MetricsSummary, PredictionResponse } from '@/types/campus'

const props = defineProps<{
  metrics: MetricsSummary
  campus: CampusSnapshot
}>()

const selectedBuilding = ref('A')
const occupancyInput = ref(18)
const prediction = ref<PredictionResponse | null>(null)
const loadingPred = ref(false)

const eventDistribution = computed(() => {
  const entries = Object.entries(props.metrics.counts_by_type).sort((a, b) => b[1] - a[1])
  const maxVal = entries[0]?.[1] ?? 1
  return entries.map(([type, count]) => ({
    type,
    count,
    pct: Math.max(4, Math.round((count / maxVal) * 100)),
  }))
})

const currentBuildingEnergy = computed(() => {
  const found = props.campus.buildings.find((b) => b.building_id === selectedBuilding.value)
  return found?.total_energy_w ?? 0
})

const plannedExperiments = [
  { id: 'E1', name: 'Latencia Cloud-only vs Fog-Cloud', status: 'Pendiente k6/Cloud', cls: 'warn' },
  { id: 'E2', name: 'Reducción de tráfico hacia Cloud (~93%)', status: 'Fog listo en local', cls: 'ok' },
  { id: 'E3', name: 'Desconexión 60s + recovery Outbox SQLite', status: 'Verificado en Fog', cls: 'ok' },
  { id: 'E4', name: 'Failover Fog (< 15s)', status: 'Verificado en Control Plane', cls: 'ok' },
  { id: 'E5', name: 'Escalabilidad 48 / 100 / 500 / 1000 sensores', status: 'Pendiente k6', cls: 'warn' },
  { id: 'E6', name: 'Predicción ML Ridge vs baseline', status: 'Fallback local-mock activo', cls: 'violet' },
  { id: 'E7', name: 'Spike 0 → 1000 sensores en 10s', status: 'Pendiente k6', cls: 'warn' },
  { id: 'E8', name: 'Soak 200 sensores 10 min', status: 'Pendiente k6', cls: 'warn' },
]

async function runPrediction() {
  loadingPred.value = true
  try {
    prediction.value = await requestPrediction(selectedBuilding.value, {
      occupancy: occupancyInput.value,
    })
  } finally {
    loadingPred.value = false
  }
}
</script>

<template>
  <div class="building-stack">
    <div class="two-col">
      <div class="card">
        <h2 class="section-title">Distribución proporcional de eventos</h2>
        <div style="display: flex; gap: 24px; margin-bottom: 14px">
          <div>
            <div class="kpi-label">Buffer Control Plane</div>
            <div style="font-size: 1.35rem; font-weight: 700; margin-top: 2px">
              {{ metrics.total_events_stored }}
            </div>
          </div>
          <div>
            <div class="kpi-label">Sensores observados</div>
            <div style="font-size: 1.35rem; font-weight: 700; margin-top: 2px">
              {{ metrics.known_sensors }}
            </div>
          </div>
        </div>

        <div v-if="eventDistribution.length === 0" class="empty-state">
          Aún no hay eventos acumulados.
        </div>
        <div v-else class="dist-list">
          <div v-for="item in eventDistribution" :key="item.type" class="dist-row">
            <span class="mono" style="font-size: 0.78rem">{{ item.type }}</span>
            <div class="bar-track">
              <div class="bar-fill" :style="{ width: `${item.pct}%` }"></div>
            </div>
            <strong style="text-align: right">{{ item.count }}</strong>
          </div>
        </div>
      </div>

      <div class="card">
        <h2 class="section-title">Predicción de consumo energético (Cloud / local-mock)</h2>
        <div class="controls-row">
          <select v-model="selectedBuilding" class="select">
            <option value="A">Edificio A</option>
            <option value="B">Edificio B</option>
            <option value="C">Edificio C</option>
          </select>

          <input
            v-model.number="occupancyInput"
            type="number"
            min="0"
            max="200"
            class="input"
            placeholder="Ocupación"
          />

          <button type="button" class="btn" :disabled="loadingPred" @click="runPrediction">
            {{ loadingPred ? 'Calculando...' : 'Predecir (+5 min)' }}
          </button>
        </div>

        <div class="kv-list">
          <div><span>Consumo actual Edificio {{ selectedBuilding }}:</span> <strong>{{ currentBuildingEnergy.toFixed(1) }} W</strong></div>
          <div><span>Fuente:</span> <strong>{{ prediction?.source ?? 'local-mock' }}</strong></div>
          <div><span>Consumo predicho:</span> <strong>{{ prediction ? `${prediction.predicted_energy_w} W` : '—' }}</strong></div>
          <div><span>Modelo:</span> <strong class="mono">{{ prediction?.model_version ?? 'local-baseline-v0' }}</strong></div>
        </div>
      </div>
    </div>

    <div class="card">
      <h2 class="section-title">Matriz de Experimentos Planificados (E1–E8)</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Experimento</th>
              <th>Estado actual</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="exp in plannedExperiments" :key="exp.id">
              <td><strong>{{ exp.id }}</strong></td>
              <td>{{ exp.name }}</td>
              <td>
                <span class="pill" :class="exp.cls">{{ exp.status }}</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
