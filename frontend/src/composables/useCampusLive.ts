import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  fetchArchitecture,
  fetchCampus,
  fetchEvents,
  fetchHealth,
  fetchMetrics,
  getWebSocketUrl,
  sendActuatorCommand,
  sendRoomEnvironment,
  sendRoomMode,
  sendSensorState,
  sendSimulationState,
  sendProcessingMode,
} from '@/services/api'
import type {
  ArchitectureSnapshot,
  CampusEvent,
  CampusSnapshot,
  HealthStatus,
  MetricsSummary,
} from '@/types/campus'
import { TELEMETRY_STALE_MS } from '@/utils/telemetry'

const MAX_LIVE_EVENTS = 250
const MAX_HISTORY_POINTS = 240

export interface CampusHistoryPoint {
  ts: string
  atMs: number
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
  const pendingCommands = ref<Record<string, string>>({})
  const commandFeedback = ref<Record<string, string>>({})
  const pendingControls = ref<Record<string, string>>({})
  const controlFeedback = ref<Record<string, string>>({})
  const initialLoading = ref(true)
  const nowMs = ref(Date.now())
  const lastSuccessfulPollAt = ref<number | null>(null)
  const lastReadingAt = computed(() => Math.max(0, ...campus.value.buildings.flatMap((building) => building.rooms.map((room) => Date.parse(room.last_reading_at ?? (Object.keys(room.metrics).length ? room.last_updated ?? '' : '')) || 0))))
  const connectionState = computed<'loading' | 'offline' | 'paused' | 'waiting' | 'stale' | 'live'>(() => {
    if (initialLoading.value) return 'loading'
    if (lastSuccessfulPollAt.value === null || nowMs.value - lastSuccessfulPollAt.value > 8_000) return 'offline'
    if (!health.value?.mqtt_connected) return 'offline'
    if (health.value?.simulation_paused) return 'paused'
    if (!lastReadingAt.value) return 'waiting'
    return nowMs.value - lastReadingAt.value > TELEMETRY_STALE_MS ? 'stale' : 'live'
  })

  let ws: WebSocket | null = null
  let reconnectTimer: number | null = null
  let pollTimer: number | null = null
  let clockTimer: number | null = null
  let stopped = false
  let lastHistoryReadingAt = 0

  function pushRoomMetricHistory(roomId: string, metric: string, value: number): void {
    const existing = roomHistory.value[roomId] ?? {}
    const series = existing[metric] ?? []
    const nextSeries = [...series, value].slice(-MAX_HISTORY_POINTS)
    roomHistory.value[roomId] = { ...existing, [metric]: nextSeries }
  }

  function pushCampusHistorySnapshot(): void {
    const snap = campus.value
    const sourceReadingAt = lastReadingAt.value
    if (snap.building_count === 0 || !sourceReadingAt || sourceReadingAt === lastHistoryReadingAt) return
    lastHistoryReadingAt = sourceReadingAt
    const temps = snap.buildings
      .map((b) => b.avg_temperature)
      .filter((v): v is number => v !== null)
    const co2s = snap.buildings.map((b) => b.avg_co2).filter((v): v is number => v !== null)

    const point: CampusHistoryPoint = {
      ts: new Date(sourceReadingAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
      atMs: sourceReadingAt,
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
      lastSuccessfulPollAt.value = Date.now()
      lastError.value = null
    } catch (err) {
      lastError.value = err instanceof Error ? err.message : 'Error conectando al Control Plane'
    } finally {
      initialLoading.value = false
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
    } else if (ev.event_type === 'system_control_ack' && ev.paused !== undefined) {
      if (pendingControls.value['system-simulation'] === ev.command_id || pendingControls.value['system-simulation'] === 'sending') {
        delete pendingControls.value['system-simulation']
        controlFeedback.value['system-simulation'] = ev.success ? (ev.paused ? 'Edge pausado' : 'Edge reanudado') : 'Edge rechazó el cambio'
      }
      if (ev.success && health.value) {
        health.value.simulation_paused = ev.paused
        if (ev.mode === 'fog-cloud' || ev.mode === 'cloud-only') health.value.processing_mode = ev.mode
      }
    } else if (
      ev.event_type === 'room_control_ack' && ev.room_id && ev.control
    ) {
      const key = ev.control === 'sensor' ? `${ev.room_id}-sensor-${ev.sensor_metric}` : ev.control === 'mode' ? `${ev.room_id}-mode` : `${ev.room_id}-environment`
      if (pendingControls.value[key] === ev.command_id || pendingControls.value[key] === 'sending') {
        delete pendingControls.value[key]
        controlFeedback.value[key] = ev.success ? 'Aplicado por Edge' : (ev.error ?? 'Edge rechazó el cambio')
      }
      if (ev.success && ev.control === 'sensor' && ev.building_id && ev.sensor_metric) {
        const room = ensureRoom(ev.building_id, ev.room_id).room
        room.sensor_enabled ??= {}
        room.sensor_enabled[ev.sensor_metric] = Boolean(ev.enabled)
      }
      if (ev.success && ev.control === 'mode' && ev.building_id && ev.manual !== undefined) {
        ensureRoom(ev.building_id, ev.room_id).room.manual_control = ev.manual
      }
    } else if (
      ev.event_type === 'actuator_command' &&
      ev.room_id && ev.actuator_type
    ) {
      const key = `${ev.room_id}-${ev.actuator_type}`
      if (commandFeedback.value[key] !== 'Confirmado por Edge') {
        pendingCommands.value[key] = ev.action ?? 'pendiente'
      }
    } else if (
      ev.event_type === 'actuator_ack' &&
      ev.building_id &&
      ev.room_id &&
      ev.actuator_id &&
      ev.action
    ) {
      const actuatorType = ev.actuator_id.replace(`${ev.room_id}-`, '')
      const key = `${ev.room_id}-${actuatorType}`
      delete pendingCommands.value[key]
      commandFeedback.value[key] = ev.success ? 'Confirmado por Edge' : 'Edge rechazó la orden'
      if (ev.success) updateRoomActuator(ev.building_id, ev.room_id, actuatorType, ev.action === 'on')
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
        sensor_enabled: { temperature: true, co2: true, occupancy: true, energy: true },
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
    room.metric_updated_at ??= {}
    room.metric_updated_at[metric] = timestamp
    if (unit) room.units[metric] = unit
    room.last_updated = timestamp
    room.last_reading_at = timestamp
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
    const key = `${roomId}-${actuatorType}`
    commandFeedback.value[key] = ''
    pendingCommands.value[key] = action
    try {
      const result = await sendActuatorCommand({
        building_id: buildingId,
        room_id: roomId,
        actuator_type: actuatorType,
        action,
      })
      if (!result.published_mqtt) {
        delete pendingCommands.value[key]
        commandFeedback.value[key] = 'MQTT desconectado: orden no entregada'
        return
      }
      window.setTimeout(() => {
        if (pendingCommands.value[key] === action) {
          delete pendingCommands.value[key]
          commandFeedback.value[key] = 'Sin confirmación de Edge'
        }
      }, 6000)
    } catch (error) {
      delete pendingCommands.value[key]
      commandFeedback.value[key] = error instanceof Error ? error.message : 'No se pudo enviar la orden'
    }
  }

  async function sendControl(key: string, request: () => Promise<{ command_id: string }>): Promise<void> {
    pendingControls.value[key] = 'sending'
    controlFeedback.value[key] = 'Enviando orden…'
    try {
      const result = await request()
      if (pendingControls.value[key] === 'sending') pendingControls.value[key] = result.command_id
      if (pendingControls.value[key]) controlFeedback.value[key] = 'Esperando confirmación de Edge…'
      window.setTimeout(() => {
        if (pendingControls.value[key] === result.command_id) {
          delete pendingControls.value[key]
          controlFeedback.value[key] = 'Sin confirmación de Edge'
        }
      }, 8000)
    } catch (error) {
      delete pendingControls.value[key]
      controlFeedback.value[key] = error instanceof Error ? error.message : 'No se pudo enviar el cambio'
    }
  }

  function setRoomEnvironment(buildingId: string, roomId: string, occupancy: number, temperature: number, co2: number) {
    return sendControl(`${roomId}-environment`, () => sendRoomEnvironment({
      building_id: buildingId, room_id: roomId, occupancy, temperature, co2,
    }))
  }

  function setSensorState(buildingId: string, roomId: string, metric: string, enabled: boolean) {
    return sendControl(`${roomId}-sensor-${metric}`, () => sendSensorState({
      building_id: buildingId, room_id: roomId, metric, enabled,
    }))
  }

  function setProcessingMode(mode: 'fog-cloud' | 'cloud-only') {
    return sendControl('system-simulation', () => sendProcessingMode(mode))
  }

  function setSimulationPaused(paused: boolean) {
    return sendControl('system-simulation', () => sendSimulationState(paused))
  }

  function setRoomMode(buildingId: string, roomId: string, manual: boolean) {
    return sendControl(`${roomId}-mode`, () => sendRoomMode(buildingId, roomId, manual))
  }

  onMounted(() => {
    stopped = false
    clockTimer = window.setInterval(() => { nowMs.value = Date.now() }, 1000)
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
    if (clockTimer !== null) window.clearInterval(clockTimer)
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
    pendingCommands,
    commandFeedback,
    pendingControls,
    controlFeedback,
    initialLoading,
    nowMs,
    connectionState,
    lastSuccessfulPollAt,
    refreshAll,
    toggleActuator,
    setRoomEnvironment,
    setSensorState,
    setSimulationPaused,
    setProcessingMode,
    setRoomMode,
  }
}
