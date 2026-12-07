import type {
  ArchitectureSnapshot,
  CampusSnapshot,
  EventsQueryResponse,
  HealthStatus,
  MetricsSummary,
  PredictionResponse,
} from '@/types/campus'

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, '') ?? ''

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...init?.headers },
    ...init,
  })
  if (!res.ok) {
    throw new Error(`HTTP ${res.status} en ${path}`)
  }
  return (await res.json()) as T
}

export function getWebSocketUrl(): string {
  if (API_BASE) {
    return `${API_BASE.replace(/^http/, 'ws')}/ws/events`
  }
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${window.location.host}/ws/events`
}

export function fetchHealth(): Promise<HealthStatus> {
  return requestJson<HealthStatus>('/api/health')
}

export function fetchCampus(): Promise<CampusSnapshot> {
  return requestJson<CampusSnapshot>('/api/campus')
}

export function fetchArchitecture(): Promise<ArchitectureSnapshot> {
  return requestJson<ArchitectureSnapshot>('/api/architecture')
}

export function fetchMetrics(): Promise<MetricsSummary> {
  return requestJson<MetricsSummary>('/api/metrics')
}

export function fetchEvents(params: {
  building_id?: string
  event_type?: string
  trace_id?: string
  limit?: number
}): Promise<EventsQueryResponse> {
  const query = new URLSearchParams()
  if (params.building_id) query.set('building_id', params.building_id)
  if (params.event_type) query.set('event_type', params.event_type)
  if (params.trace_id) query.set('trace_id', params.trace_id)
  if (params.limit) query.set('limit', String(params.limit))
  const qs = query.toString()
  return requestJson<EventsQueryResponse>(`/api/events${qs ? `?${qs}` : ''}`)
}

export function requestPrediction(
  buildingId: string,
  features: Record<string, number> = {},
): Promise<PredictionResponse> {
  return requestJson<PredictionResponse>('/api/predictions', {
    method: 'POST',
    body: JSON.stringify({ building_id: buildingId, features }),
  })
}

export function sendActuatorCommand(payload: {
  building_id: string
  room_id: string
  actuator_type: string
  action: 'on' | 'off'
}): Promise<{ published_mqtt: boolean }> {
  return requestJson<{ published_mqtt: boolean }>('/api/actuators/command', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export interface RoomInputs {
  building_id: string
  room_id: string
  occupancy: number
  temperature: number
  co2: number
}

export function sendRoomEnvironment(payload: RoomInputs): Promise<{ command_id: string }> {
  return requestJson('/api/rooms/environment', { method: 'POST', body: JSON.stringify(payload) })
}

export function sendSensorState(payload: {
  building_id: string
  room_id: string
  metric: string
  enabled: boolean
}): Promise<{ command_id: string }> {
  return requestJson('/api/rooms/sensor', { method: 'POST', body: JSON.stringify(payload) })
}

export function sendSimulationState(paused: boolean): Promise<{ command_id: string }> {
  return requestJson('/api/system/simulation', { method: 'POST', body: JSON.stringify({ paused }) })
}

export function sendProcessingMode(mode: 'fog-cloud' | 'cloud-only'): Promise<{ command_id: string }> {
  return requestJson('/api/system/mode', { method: 'POST', body: JSON.stringify({ mode }) })
}

export function sendFogFailure(fogId: string, enabled: boolean): Promise<unknown> {
  return requestJson(`/api/fog/${fogId}/failure`, { method: 'POST', body: JSON.stringify({ enabled }) })
}

export function sendCloudLink(enabled: boolean): Promise<unknown> {
  return requestJson('/api/system/cloud-link', { method: 'POST', body: JSON.stringify({ enabled }) })
}

export function sendRoomMode(building_id: string, room_id: string, manual: boolean): Promise<{ command_id: string }> {
  return requestJson('/api/rooms/mode', { method: 'POST', body: JSON.stringify({ building_id, room_id, manual }) })
}
