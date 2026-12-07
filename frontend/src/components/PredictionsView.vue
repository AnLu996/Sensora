<script setup lang="ts">
import { computed, ref } from 'vue'
import { requestPrediction } from '@/services/api'
import TelemetryChart from '@/components/TelemetryChart.vue'
import type { CampusSnapshot, PredictionResponse } from '@/types/campus'

const props = defineProps<{ campus: CampusSnapshot }>()
const buildingId = ref('A')
const occupancy = ref<number | ''>('')
const prediction = ref<PredictionResponse | null>(null)
const pending = ref(false)
const error = ref('')
const currentPower = computed(() => props.campus.buildings.find((b) => b.building_id === buildingId.value)?.total_energy_w ?? null)

async function predict() {
  pending.value = true
  error.value = ''
  prediction.value = null
  try {
    prediction.value = await requestPrediction(buildingId.value, occupancy.value === '' ? {} : { occupancy: occupancy.value })
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'No se pudo consultar la predicción'
  } finally {
    pending.value = false
  }
}
</script>

<template>
  <div class="view-stack">
    <div class="page-heading"><div><p class="eyebrow">PRONÓSTICO DE POTENCIA</p><h2>Predictions</h2><p>Consulta al Control Plane con identificación explícita de la fuente del resultado.</p></div></div>
    <div class="two-col">
      <section class="card">
        <h3 class="section-title">Parámetros</h3>
        <div class="form-stack"><label>Edificio<select v-model="buildingId" class="select"><option v-for="id in ['A', 'B', 'C']" :key="id" :value="id">Edificio {{ id }}</option></select></label><label>Ocupación (vacío = la actual)<input v-model.number="occupancy" class="input" type="number" min="0" max="160" /></label><button class="btn" type="button" :disabled="pending || (occupancy !== '' && (occupancy < 0 || occupancy > 160))" @click="predict">{{ pending ? 'Consultando…' : 'Calcular predicción' }}</button></div>
        <p class="helper-text">Potencia observada en {{ buildingId }}: {{ currentPower === null ? 'sin lecturas' : `${currentPower.toFixed(1)} W` }}.</p>
      </section>
      <section class="card"><h3 class="section-title">Resultado</h3><p v-if="error" class="inline-error" role="alert">{{ error }}</p><div v-else-if="prediction" class="prediction-result"><span class="kpi-label">Potencia prevista</span><strong class="kpi-value">{{ prediction.predicted_energy_w.toFixed(1) }} W</strong><TelemetryChart v-if="currentPower !== null" title="Potencia" :labels="['Observada', 'Predicha']" :values="[currentPower, prediction.predicted_energy_w]" color="#eab665" unit="W" kind="bar" /><p v-else class="helper-text">Sin potencia observada para comparar.</p><div class="kv-list"><div><span>Fuente</span><strong>{{ prediction.source }}</strong></div><div><span>Modelo</span><strong>{{ prediction.model_version }}</strong></div><div><span>Horizonte</span><strong>{{ prediction.horizon_minutes ?? 5 }} min</strong></div></div><p class="helper-text" v-if="prediction.source === 'local-mock'">Estimación local de respaldo. No es un modelo ML entrenado ni una predicción validada.</p></div><p v-else class="empty-state">Configura los parámetros y solicita una predicción.</p></section>
    </div>
    <section class="card"><h3 class="section-title">Validación del modelo</h3><div class="infra-metrics"><div><span>MAE</span><strong>{{ prediction?.metrics ? `${prediction.metrics.mae} W` : 'Sin medición' }}</strong></div><div><span>RMSE</span><strong>{{ prediction?.metrics ? `${prediction.metrics.rmse} W` : 'Sin medición' }}</strong></div><div><span>R²</span><strong>{{ prediction?.metrics?.r2 ?? 'Sin medición' }}</strong></div><div><span>MAE baseline</span><strong>{{ prediction?.baseline_metrics ? `${prediction.baseline_metrics.mae} W` : 'Sin medición' }}</strong></div></div><p class="helper-text">El proyecto utiliza datos sintéticos; no representa una predicción validada de edificios reales. El baseline de persistencia supone que la potencia no cambia en 5 minutos.</p></section>
  </div>
</template>
