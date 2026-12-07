export type EdgeMetric = 'temperature' | 'co2' | 'occupancy' | 'energy'
export type EdgeActuator = 'ventilation' | 'ac' | 'lighting'
export type BuildingId = 'A' | 'B' | 'C'

export interface MobileRoomState {
  buildingId: BuildingId
  roomId: string
  temperature: number
  co2: number
  occupancy: number
  energy: number
  actuators: Record<EdgeActuator, boolean>
  sensorEnabled: Record<EdgeMetric, boolean>
  manualControl: boolean
}

export interface SensorReadingPayload {
  schema_version: string
  event_id: string
  trace_id: string
  event_type: 'sensor_reading'
  timestamp: string
  mode: 'fog-cloud'
  building_id: string
  room_id: string
  sensor_id: string
  metric: EdgeMetric
  value: number
  unit: string
  fog_id: string
}

export interface MqttMessageEnvelope {
  topic: string
  payload: Record<string, unknown>
}

export const EDGE_METRICS: readonly EdgeMetric[] = ['temperature', 'co2', 'occupancy', 'energy']

export const METRIC_UNITS: Record<EdgeMetric, string> = {
  temperature: 'C',
  co2: 'ppm',
  occupancy: 'people',
  energy: 'W',
}

export const ROOM_ID_PATTERN = /^[A-Za-z0-9_-]+$/

function makeUuid(): string {
  if (typeof globalThis.crypto !== 'undefined' && typeof globalThis.crypto.randomUUID === 'function') {
    return globalThis.crypto.randomUUID()
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = Math.floor(Math.random() * 16)
    const v = c === 'x' ? r : (r & 0x3) | 0x8
    return v.toString(16)
  })
}

export function createInitialMobileRoom(buildingId: BuildingId = 'A', roomId = 'A-MOBILE-1'): MobileRoomState {
  return {
    buildingId,
    roomId,
    temperature: 23.2,
    co2: 520,
    occupancy: 12,
    energy: 255,
    actuators: {
      ventilation: false,
      ac: false,
      lighting: true,
    },
    sensorEnabled: {
      temperature: true,
      co2: true,
      occupancy: true,
      energy: true,
    },
    manualControl: false,
  }
}

export function getDefaultMqttWsUrl(): string {
  const configured = import.meta.env.VITE_MQTT_WS_URL?.trim()
  if (configured) return configured
  if (typeof window === 'undefined') return 'ws://localhost:5173/mqtt'
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${protocol}//${window.location.host}/mqtt`
}

export function getRoomTopics(buildingId: string, roomId: string) {
  return {
    sensor: (metric: EdgeMetric) => `campus/building/${buildingId}/room/${roomId}/sensor/${metric}`,
    actuatorPattern: `campus/building/${buildingId}/room/${roomId}/actuator/+`,
    actuatorAck: (actuatorType: string) =>
      `campus/building/${buildingId}/room/${roomId}/actuator/${actuatorType}/ack`,
    roomControl: `campus/building/${buildingId}/room/${roomId}/control`,
    roomControlAck: `campus/building/${buildingId}/room/${roomId}/control/ack`,
    systemControl: 'campus/edge/system/control',
    systemAck: 'campus/edge/system/ack',
  }
}

/**
 * Advances classroom environmental state using the same dynamics as edge/models/classroom.py.
 */
export function stepMobileRoom(state: MobileRoomState, dtSeconds = 2.0): void {
  if (Math.random() < 0.1) {
    const delta = [-2, -1, 0, 1, 2][Math.floor(Math.random() * 5)] ?? 0
    state.occupancy = Math.max(0, Math.min(40, Math.round(state.occupancy + delta)))
  }

  const { ventilation, ac, lighting } = state.actuators
  let targetTemp = 22 + state.occupancy * 0.18
  if (ac) targetTemp -= 4.0
  if (ventilation) targetTemp -= 0.8
  const alphaTemp = Math.min(dtSeconds / 40.0, 1.0)
  state.temperature = Number((state.temperature + (targetTemp - state.temperature) * alphaTemp).toFixed(2))

  const targetCo2 = ventilation ? 420 + state.occupancy * 8 : 420 + state.occupancy * 30
  const alphaCo2 = Math.min(dtSeconds / 30.0, 1.0)
  state.co2 = Number((state.co2 + (targetCo2 - state.co2) * alphaCo2).toFixed(2))

  const baseEnergy =
    35 +
    state.occupancy * 3 +
    (lighting ? 180 : 0) +
    (ac ? 650 : 0) +
    (ventilation ? 80 : 0) +
    (Math.random() * 10 - 5)
  state.energy = Number(Math.max(0, baseEnergy).toFixed(2))
}

export function buildSensorReading(state: MobileRoomState, metric: EdgeMetric): MqttMessageEnvelope {
  const value =
    metric === 'occupancy' ? Math.round(state.occupancy) : Number(state[metric].toFixed(2))

  const payload: SensorReadingPayload = {
    schema_version: '1.0',
    event_id: makeUuid(),
    trace_id: makeUuid(),
    event_type: 'sensor_reading',
    timestamp: new Date().toISOString(),
    mode: 'fog-cloud',
    building_id: state.buildingId,
    room_id: state.roomId,
    sensor_id: `${state.roomId}-${metric}`,
    metric,
    value,
    unit: METRIC_UNITS[metric],
    fog_id: `fog-${state.buildingId.toLowerCase()}`,
  }

  return {
    topic: getRoomTopics(state.buildingId, state.roomId).sensor(metric),
    payload: payload as unknown as Record<string, unknown>,
  }
}

export function collectEnabledReadings(state: MobileRoomState): MqttMessageEnvelope[] {
  return EDGE_METRICS.filter((metric) => state.sensorEnabled[metric]).map((metric) =>
    buildSensorReading(state, metric),
  )
}

export function applyIncomingActuatorCommand(
  state: MobileRoomState,
  topic: string,
  payload: Record<string, unknown>,
): MqttMessageEnvelope | null {
  if (!topic.includes('/actuator/') || topic.endsWith('/ack')) return null

  const buildingId = String(payload.building_id ?? '')
  const roomId = String(payload.room_id ?? '')
  const actuatorType = String(payload.actuator_type ?? '')
  const action = String(payload.action ?? '')

  if (!buildingId || !roomId || !actuatorType || (action !== 'on' && action !== 'off')) {
    return null
  }
  if (buildingId !== state.buildingId || roomId !== state.roomId) {
    return null
  }

  let success = false
  const fogId = String(payload.fog_id ?? `fog-${buildingId.toLowerCase()}`)
  const isValidActuator = actuatorType === 'ventilation' || actuatorType === 'ac' || actuatorType === 'lighting'

  if (isValidActuator && !(state.manualControl && fogId !== 'control-plane')) {
    state.actuators[actuatorType] = action === 'on'
    success = true
  }

  return {
    topic: getRoomTopics(buildingId, roomId).actuatorAck(actuatorType),
    payload: {
      schema_version: '1.0',
      event_id: makeUuid(),
      trace_id: typeof payload.trace_id === 'string' && payload.trace_id ? payload.trace_id : makeUuid(),
      event_type: 'actuator_ack',
      timestamp: new Date().toISOString(),
      mode: typeof payload.mode === 'string' ? payload.mode : 'fog-cloud',
      building_id: buildingId,
      room_id: roomId,
      actuator_id:
        typeof payload.actuator_id === 'string' ? payload.actuator_id : `${roomId}-${actuatorType}`,
      action,
      success,
      fog_id: fogId,
    },
  }
}

export function applyIncomingRoomControl(
  state: MobileRoomState,
  topic: string,
  payload: Record<string, unknown>,
): MqttMessageEnvelope | null {
  const expectedTopic = getRoomTopics(state.buildingId, state.roomId).roomControl
  if (topic !== expectedTopic) return null

  const control = payload.control
  if (control !== 'environment' && control !== 'sensor' && control !== 'mode') return null

  const applied: Record<string, number | boolean> = {}
  let success = true
  let error: string | null = null

  if (control === 'environment') {
    if (typeof payload.occupancy === 'number') {
      state.occupancy = Math.max(0, Math.min(40, Math.round(payload.occupancy)))
      applied.occupancy = state.occupancy
    }
    if (typeof payload.temperature === 'number') {
      state.temperature = Number(Math.max(10, Math.min(45, payload.temperature)).toFixed(2))
      applied.temperature = state.temperature
    }
    if (typeof payload.co2 === 'number') {
      state.co2 = Number(Math.max(350, Math.min(5000, payload.co2)).toFixed(2))
      applied.co2 = state.co2
    }
    if (Object.keys(applied).length === 0) {
      success = false
      error = 'No environment values provided'
    }
  } else if (control === 'sensor') {
    const metric = payload.sensor_metric
    const enabled = payload.enabled
    if (
      (metric === 'temperature' || metric === 'co2' || metric === 'occupancy' || metric === 'energy') &&
      typeof enabled === 'boolean'
    ) {
      state.sensorEnabled[metric] = enabled
      applied[metric] = enabled
    } else {
      success = false
      error = 'Invalid sensor control payload'
    }
  } else if (control === 'mode') {
    if (typeof payload.manual === 'boolean') {
      state.manualControl = payload.manual
      applied.manual = payload.manual
    } else {
      success = false
      error = 'Invalid manual mode payload'
    }
  }

  return {
    topic: getRoomTopics(state.buildingId, state.roomId).roomControlAck,
    payload: {
      schema_version: '1.0',
      event_id: makeUuid(),
      trace_id: typeof payload.trace_id === 'string' && payload.trace_id ? payload.trace_id : makeUuid(),
      event_type: 'room_control_ack',
      timestamp: new Date().toISOString(),
      mode: typeof payload.mode === 'string' ? payload.mode : 'fog-cloud',
      command_id: typeof payload.event_id === 'string' ? payload.event_id : makeUuid(),
      building_id: state.buildingId,
      room_id: state.roomId,
      control,
      success,
      applied,
      sensor_metric: typeof payload.sensor_metric === 'string' ? payload.sensor_metric : null,
      enabled: typeof payload.enabled === 'boolean' ? payload.enabled : null,
      manual: typeof payload.manual === 'boolean' ? payload.manual : null,
      error,
    },
  }
}
