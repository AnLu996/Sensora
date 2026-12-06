<script setup lang="ts">
import { computed, ref } from 'vue'
import { requestPrediction } from '@/services/api'
import TelemetryChart from '@/components/TelemetryChart.vue'
import type { CampusSnapshot, PredictionResponse } from '@/types/campus'

const props = defineProps<{ campus: CampusSnapshot }>()
const buildingId = ref('A')
const occupancy = ref(18)
const prediction = ref<PredictionResponse | null>(null)
const pending = ref(false)
const error = ref('')
const currentPower = computed(() => props.campus.buildings.find((b) => b.building_id === buildingId.value)?.total_energy_w ?? null)

async function predict() {
  pending.value = true
  error.value = ''
  prediction.value = null
  try {
    prediction.value = await requestPrediction(buildingId.value, { occupancy: occupancy.value })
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
        <div class="form-stack"><label>Edificio<select v-model="buildingId" class="select"><option v-for="id in ['A', 'B', 'C']" :key="id" :value="id">Edificio {{ id }}</option></select></label><label>Ocupación prevista<input v-model.number="occupancy" class="input" type="number" min="0" max="200" /></label><button class="btn" type="button" :disabled="pending || occupancy < 0 || occupancy > 200" @click="predict">{{ pending ? 'Consultando…' : 'Calcular predicción' }}</button></div>
        <p class="helper-text">Potencia observada en {{ buildingId }}: {{ currentPower === null ? 'sin lecturas' : `${currentPower.toFixed(1)} W` }}.</p>
      </section>
      <section class="card"><h3 class="section-title">Resultado</h3><p v-if="error" class="inline-error" role="alert">{{ error }}</p><div v-else-if="prediction" class="prediction-result"><span class="kpi-label">Potencia prevista</span><strong class="kpi-value">{{ prediction.predicted_energy_w.toFixed(1) }} W</strong><TelemetryChart v-if="currentPower !== null" title="Potencia" :labels="['Observada', 'Predicha']" :values="[currentPower, prediction.predicted_energy_w]" color="#eab665" unit="W" kind="bar" /><p v-else class="helper-text">Sin potencia observada para comparar.</p><div class="kv-list"><div><span>Fuente</span><strong>{{ prediction.source }}</strong></div><div><span>Modelo</span><strong>{{ prediction.model_version }}</strong></div><div><span>Horizonte</span><strong>{{ prediction.horizon_minutes ?? 5 }} min</strong></div></div><p class="helper-text" v-if="prediction.source === 'local-mock'">Estimación local de respaldo. No es un modelo ML entrenado ni una predicción validada.</p></div><p v-else class="empty-state">Configura los parámetros y solicita una predicción.</p></section>
    </div>
    <section class="card"><h3 class="section-title">Validación del modelo</h3><div class="infra-metrics"><div><span>MAE</span><strong>Sin medición</strong></div><div><span>RMSE</span><strong>Sin medición</strong></div><div><span>R²</span><strong>Sin medición</strong></div><div><span>Lambda Predict</span><strong>Sin verificación</strong></div></div><p class="helper-text">El proyecto utiliza datos sintéticos; no representa una predicción validada de edificios reales. El baseline independiente y el tiempo de inferencia requieren métricas del servicio ML.</p></section>
  </div>
</template>
