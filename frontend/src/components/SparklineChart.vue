<script setup lang="ts">
import { computed, useId } from 'vue'

const props = withDefaults(
  defineProps<{
    values: number[]
    color?: string
    height?: number
    width?: number
    unit?: string
  }>(),
  {
    color: '#38bdf8',
    height: 46,
    width: 220,
    unit: '',
  },
)

const gradientId = useId()

const points = computed(() => {
  const vals = props.values
  if (vals.length === 0) return []
  const min = Math.min(...vals)
  const max = Math.max(...vals)
  const span = max - min || 1
  const padY = 5
  const usableH = props.height - padY * 2
  const stepX = vals.length > 1 ? props.width / (vals.length - 1) : props.width

  return vals.map((v, i) => ({
    x: Number((i * stepX).toFixed(2)),
    y: Number((props.height - padY - ((v - min) / span) * usableH).toFixed(2)),
    value: v,
  }))
})

const linePath = computed(() => {
  if (points.value.length === 0) return ''
  if (points.value.length === 1) {
    const p = points.value[0]!
    return `M 0 ${p.y} L ${props.width} ${p.y}`
  }
  return points.value.map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${p.x} ${p.y}`).join(' ')
})

const areaPath = computed(() => {
  if (points.value.length === 0) return ''
  const last = points.value[points.value.length - 1]!
  const first = points.value[0]!
  return `${linePath.value} L ${last.x} ${props.height} L ${first.x} ${props.height} Z`
})

const lastPoint = computed(() => points.value[points.value.length - 1] ?? null)
</script>

<template>
  <svg
    :viewBox="`0 0 ${width} ${height}`"
    class="sparkline-svg"
    preserveAspectRatio="none"
    aria-hidden="true"
  >
    <defs>
      <linearGradient :id="gradientId" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" :stop-color="color" stop-opacity="0.35" />
        <stop offset="100%" :stop-color="color" stop-opacity="0.02" />
      </linearGradient>
    </defs>

    <path v-if="areaPath" :d="areaPath" :fill="`url(#${gradientId})`" />
    <path
      v-if="linePath"
      :d="linePath"
      fill="none"
      :stroke="color"
      stroke-width="2"
      stroke-linecap="round"
      stroke-linejoin="round"
    />
    <circle
      v-if="lastPoint"
      :cx="lastPoint.x"
      :cy="lastPoint.y"
      r="3.2"
      :fill="color"
      stroke="#ffffff"
      stroke-width="1.5"
    />
  </svg>
</template>
