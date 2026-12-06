import { onBeforeUnmount, onMounted, ref } from 'vue'
import {
  fetchArchitecture,
  fetchCampus,
  fetchEvents,
  fetchHealth,
  fetchMetrics,
  getWebSocketUrl,
  sendActuatorCommand,
} from '@/services/api'
import type {
  ArchitectureSnapshot,
  CampusEvent,
  CampusSnapshot,
  HealthStatus,
  MetricsSummary,
} from '@/types/campus'

const MAX_LIVE_EVENTS = 250
const MAX_HISTORY_POINTS = 24

export interface CampusHistoryPoint {
  ts: string
  energyW: number
  occupancy: number
  avgTemp: number | null
  avgCo2: number | null
}

export function useCampusLive() {
  const wsConnected = ref(false)
  const lastError = ref<string | null>(null)
  const health = ref<HealthStatus | null>(null)
  const campus = ref<CampusSnapshot>({
    timestamp: '',
    building_count: 0,
    room_count: 0,
    total_occupancy: 0,
    total_energy_w: 0,
    buildings: [],
    recent_anomalies: [],
  })
  const architecture = ref<ArchitectureSnapshot>({
    epoch: 0,
    failover_timeout_seconds: 6,
    cloud_mode: 'local-mock',
    nodes: [],
    recent_failovers: [],
  })
  const metrics = ref<MetricsSummary>({
    total_events_stored: 0,
    counts_by_type: {},
    known_sensors: 0,
    known_rooms: 0,
  })
  const events = ref<CampusEvent[]>([])
  const campusHistory = ref<CampusHistoryPoint[]>([])
  const roomHistory = ref<Record<string, Record<string, number[]>>>({})

  let ws: WebSocket | null = null
  let reconnectTimer: number | null = null
  let pollTimer: number | null = null
  let stopped = false

  function pushRoomMetricHistory(roomId: string, metric: string, value: number): void {
    const existing = roomHistory.value[roomId] ?? {}
    const series = existing[metric] ?? []
    const nextSeries = [...series, value].slice(-MAX_HISTORY_POINTS)
    roomHistory.value[roomId] = { ...existing, [metric]: nextSeries }
  }

  function pushCampusHistorySnapshot(): void {
    const snap = campus.value
    if (snap.building_count === 0) return
    const temps = snap.buildings
      .map((b) => b.avg_temperature)
      .filter((v): v is number => v !== null)
    const co2s = snap.buildings.map((b) => b.avg_co2).filter((v): v is number => v !== null)

    const point: CampusHistoryPoint = {
      ts: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
      energyW: snap.total_energy_w,
      occupancy: snap.total_occupancy,
      avgTemp: temps.length ? Number((temps.reduce((a, v) => a + v, 0) / temps.length).toFixed(2)) : null,
      avgCo2: co2s.length ? Number((co2s.reduce((a, v) => a + v, 0) / co2s.length).toFixed(1)) : null,
    }
    campusHistory.value = [...campusHistory.value, point].slice(-MAX_HISTORY_POINTS)
  }

  async function refreshAll(): Promise<void> {
    try {
      const [h, c, a, m] = await Promise.all([
        fetchHealth(),
        fetchCampus(),
        fetchArchitecture(),
        fetchMetrics(),
      ])
      health.value = h
      campus.value = c
      architecture.value = a
      metrics.value = m
      pushCampusHistorySnapshot()
      lastError.value = null
    } catch (err) {
      lastError.value = err instanceof Error ? err.message : 'Error conectando al Control Plane'
    }
  }

  async function loadInitialEvents(): Promise<void> {
    try {
      const res = await fetchEvents({ limit: 80 })
      events.value = res.items
    } catch {
      // Initial poll failure is surfaced by refreshAll
    }
  }

  function applyLiveEvent(ev: CampusEvent, isFailover: boolean): void {
    events.value = [ev, ...events.value.filter((item) => item.event_id !== ev.event_id)].slice(
      0,
      MAX_LIVE_EVENTS,
    )
    metrics.value.total_events_stored += 1
    metrics.value.counts_by_type[ev.event_type] =
      (metrics.value.counts_by_type[ev.event_type] ?? 0) + 1

    if (isFailover) {
      architecture.value.recent_failovers = [
        ev,
        ...architecture.value.recent_failovers.filter((item) => item.event_id !== ev.event_id),
      ].slice(0, 20)
      void refreshAll()
      return
    }

    if (ev.event_type === 'anomaly_detected') {
      campus.value.recent_anomalies = [
        ev,
        ...campus.value.recent_anomalies.filter((item) => item.event_id !== ev.event_id),
      ].slice(0, 10)
    }

    if (
      ev.event_type === 'sensor_reading' &&
      ev.building_id &&
      ev.room_id &&
      ev.metric &&
      ev.value !== undefined
    ) {
      updateRoomMetric(ev.building_id, ev.room_id, ev.metric, ev.value, ev.unit ?? '', ev.timestamp)
      pushRoomMetricHistory(ev.room_id, ev.metric, ev.value)
    } else if (
      ev.event_type === 'actuator_command' &&
      ev.building_id &&
      ev.room_id &&
      ev.actuator_type &&
      ev.action
    ) {
      updateRoomActuator(ev.building_id, ev.room_id, ev.actuator_type, ev.action === 'on')
    } else if (
      ev.event_type === 'actuator_ack' &&
      ev.building_id &&
      ev.room_id &&
      ev.actuator_id &&
      ev.action &&
      ev.success
    ) {
      const actuatorType = ev.actuator_id.replace(`${ev.room_id}-`, '')
      updateRoomActuator(ev.building_id, ev.room_id, actuatorType, ev.action === 'on')
    } else if (ev.event_type === 'fog_heartbeat' && ev.fog_id) {
      const node = architecture.value.nodes.find((n) => n.fog_id === ev.fog_id)
      if (node) {
        node.status = 'online'
        node.epoch = Math.max(node.epoch, ev.epoch ?? 0)
        node.active_sensors = ev.active_sensors ?? node.active_sensors
        node.last_heartbeat_iso = ev.timestamp
      }
    }
  }

  function ensureRoom(buildingId: string, roomId: string) {
    let building = campus.value.buildings.find((b) => b.building_id === buildingId)
    if (!building) {
      building = {
        building_id: buildingId,
        room_count: 0,
        avg_temperature: null,
        avg_co2: null,
        total_occupancy: 0,
        total_energy_w: 0,
        rooms: [],
      }
      campus.value.buildings.push(building)
      campus.value.buildings.sort((a, b) => a.building_id.localeCompare(b.building_id))
      campus.value.building_count = campus.value.buildings.length
    }

    let room = building.rooms.find((r) => r.room_id === roomId)
    if (!room) {
      room = {
        building_id: buildingId,
        room_id: roomId,
        metrics: {},
        units: {},
        actuators: { ventilation: false, ac: false, lighting: true },
        last_updated: null,
      }
      building.rooms.push(room)
      building.rooms.sort((a, b) => a.room_id.localeCompare(b.room_id))
      building.room_count = building.rooms.length
      campus.value.room_count = campus.value.buildings.reduce((acc, b) => acc + b.rooms.length, 0)
    }

    return { building, room }
  }

  function recomputeBuildingTotals(): void {
    let totalOcc = 0
    let totalEnergy = 0
    for (const b of campus.value.buildings) {
      const temps: number[] = []
      const co2s: number[] = []
      let bOcc = 0
      let bEnergy = 0
      for (const r of b.rooms) {
        if (typeof r.metrics.temperature === 'number') temps.push(r.metrics.temperature)
        if (typeof r.metrics.co2 === 'number') co2s.push(r.metrics.co2)
        if (typeof r.metrics.occupancy === 'number') bOcc += r.metrics.occupancy
        if (typeof r.metrics.energy === 'number') bEnergy += r.metrics.energy
      }
      b.avg_temperature = temps.length
        ? Number((temps.reduce((a, v) => a + v, 0) / temps.length).toFixed(2))
        : null
      b.avg_co2 = co2s.length
        ? Number((co2s.reduce((a, v) => a + v, 0) / co2s.length).toFixed(2))
        : null
      b.total_occupancy = Math.round(bOcc)
      b.total_energy_w = Number(bEnergy.toFixed(2))
      totalOcc += b.total_occupancy
      totalEnergy += b.total_energy_w
    }
    campus.value.total_occupancy = totalOcc
    campus.value.total_energy_w = Number(totalEnergy.toFixed(2))
  }

  function updateRoomMetric(
    buildingId: string,
    roomId: string,
    metric: string,
    value: number,
    unit: string,
    timestamp: string,
  ): void {
    const { room } = ensureRoom(buildingId, roomId)
    room.metrics[metric] = value
    if (unit) room.units[metric] = unit
    room.last_updated = timestamp
    recomputeBuildingTotals()
  }

  function updateRoomActuator(
    buildingId: string,
    roomId: string,
    actuatorType: string,
    state: boolean,
  ): void {
    const { room } = ensureRoom(buildingId, roomId)
    room.actuators[actuatorType] = state
  }

  function connectWs(): void {
    if (stopped) return
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
      return
    }

    ws = new WebSocket(getWebSocketUrl())
    ws.onopen = () => {
      wsConnected.value = true
      lastError.value = null
    }
    ws.onmessage = (msg) => {
      try {
        const parsed = JSON.parse(String(msg.data)) as {
          type?: string
          campus?: CampusSnapshot
          architecture?: ArchitectureSnapshot
          event?: CampusEvent
        }
        if (parsed.type === 'snapshot') {
          if (parsed.campus) {
            campus.value = parsed.campus
            for (const b of parsed.campus.buildings) {
              for (const r of b.rooms) {
                for (const [m, val] of Object.entries(r.metrics)) {
                  pushRoomMetricHistory(r.room_id, m, val)
                }
              }
            }
            pushCampusHistorySnapshot()
          }
          if (parsed.architecture) architecture.value = parsed.architecture
        } else if (parsed.type === 'event' && parsed.event) {
          applyLiveEvent(parsed.event, false)
        } else if (parsed.type === 'failover' && parsed.event) {
          applyLiveEvent(parsed.event, true)
        }
      } catch {
        // Ignore malformed frame
      }
    }
    ws.onclose = () => {
      wsConnected.value = false
      if (!stopped) {
        reconnectTimer = window.setTimeout(connectWs, 2000)
      }
    }
    ws.onerror = () => {
      wsConnected.value = false
    }
  }

  async function toggleActuator(
    buildingId: string,
    roomId: string,
    actuatorType: string,
    currentState: boolean,
  ): Promise<void> {
    const action = currentState ? 'off' : 'on'
    await sendActuatorCommand({
      building_id: buildingId,
      room_id: roomId,
      actuator_type: actuatorType,
      action,
    })
  }

  onMounted(() => {
    stopped = false
    void refreshAll()
    void loadInitialEvents()
    connectWs()
    pollTimer = window.setInterval(() => {
      void refreshAll()
    }, 2500)
  })

  onBeforeUnmount(() => {
    stopped = true
    if (reconnectTimer !== null) window.clearTimeout(reconnectTimer)
    if (pollTimer !== null) window.clearInterval(pollTimer)
    ws?.close()
  })

  return {
    wsConnected,
    lastError,
    health,
    campus,
    architecture,
    metrics,
    events,
    campusHistory,
    roomHistory,
    refreshAll,
    toggleActuator,
  }
}
