import type { RoomSnapshot } from '@/types/campus'

export const TELEMETRY_STALE_MS = 12_000

export function hasReading(room: RoomSnapshot): boolean {
  return Object.keys(room.metrics).length > 0
}

export function readingTimestamp(room: RoomSnapshot): string | null {
  return room.last_reading_at ?? (hasReading(room) ? room.last_updated : null)
}

export function readingAgeMs(room: RoomSnapshot, nowMs: number): number | null {
  const timestamp = readingTimestamp(room)
  if (!timestamp) return null
  const parsed = Date.parse(timestamp)
  return Number.isFinite(parsed) ? Math.max(0, nowMs - parsed) : null
}

export function isReadingFresh(room: RoomSnapshot, nowMs: number): boolean {
  const age = readingAgeMs(room, nowMs)
  return age !== null && age <= TELEMETRY_STALE_MS
}

export function isMetricFresh(room: RoomSnapshot, metric: string, nowMs: number): boolean {
  if (room.metrics[metric] === undefined || room.sensor_enabled?.[metric] === false) return false
  const timestamp = room.metric_updated_at?.[metric] ?? readingTimestamp(room)
  if (!timestamp) return false
  const age = nowMs - Date.parse(timestamp)
  return Number.isFinite(age) && age <= TELEMETRY_STALE_MS
}

export function roomCondition(room: RoomSnapshot, nowMs: number): 'unknown' | 'stale' | 'disconnected' | 'warning' | 'normal' {
  if (!hasReading(room)) return 'unknown'
  if (['temperature', 'co2', 'occupancy', 'energy'].every((metric) => room.sensor_enabled?.[metric] === false)) return 'disconnected'
  if (!isReadingFresh(room, nowMs)) return 'stale'
  if ((isMetricFresh(room, 'temperature', nowMs) && (room.metrics.temperature ?? 0) > 28) || (isMetricFresh(room, 'co2', nowMs) && (room.metrics.co2 ?? 0) > 1000)) return 'warning'
  return 'normal'
}
