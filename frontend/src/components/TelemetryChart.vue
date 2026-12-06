<script setup lang="ts">
import { computed } from 'vue'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { LineChart, BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent, DataZoomComponent } from 'echarts/components'

use([CanvasRenderer, LineChart, BarChart, GridComponent, TooltipComponent, LegendComponent, DataZoomComponent])
const props = defineProps<{
  title: string
  labels: string[]
  values: Array<number | null>
  color: string
  unit: string
  kind?: 'line' | 'bar'
}>()
const option = computed(() => ({
  backgroundColor: 'transparent',
  grid: { left: 45, right: 16, top: 22, bottom: 33 },
  tooltip: { trigger: 'axis', backgroundColor: '#1d2c3e', borderColor: '#456177', textStyle: { color: '#eaf1f9', fontFamily: 'Inter' }, valueFormatter: (value: number) => `${value} ${props.unit}` },
  xAxis: { type: 'category', data: props.labels, axisLine: { lineStyle: { color: '#506779' } }, axisLabel: { color: '#8fa2ba', hideOverlap: true, fontSize: 10 } },
  yAxis: { type: 'value', name: props.unit, nameTextStyle: { color: '#8fa2ba' }, splitLine: { lineStyle: { color: '#2b4054' } }, axisLabel: { color: '#8fa2ba', fontSize: 10 } },
  series: [{ name: props.title, type: props.kind ?? 'line', data: props.values, smooth: props.kind !== 'bar', symbol: 'none', lineStyle: { color: props.color, width: 2 }, itemStyle: { color: props.color }, areaStyle: props.kind === 'bar' ? undefined : { color: props.color, opacity: .1 }, barMaxWidth: 36 }],
}))
</script>

<template><VChart v-if="values.some((value) => value !== null)" class="telemetry-chart" :option="option" autoresize /><div v-else class="chart-empty">Sin muestras observadas</div></template>
