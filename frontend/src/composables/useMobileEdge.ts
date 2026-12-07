import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import mqtt, { type MqttClient } from 'mqtt'
import {
  applyIncomingActuatorCommand,
  applyIncomingRoomControl,
  collectEnabledReadings,
  createInitialMobileRoom,
  getDefaultMqttWsUrl,
  getRoomTopics,
  ROOM_ID_PATTERN,
  stepMobileRoom,
  type BuildingId,
  type EdgeActuator,
  type EdgeMetric,
  type MqttMessageEnvelope,
} from '@/utils/mobileEdgeSim'

export type MqttConnectionState = 'disconnected' | 'connecting' | 'connected' | 'reconnecting' | 'error'

export interface EdgeTrafficLog {
  id: string
  at: string
  direction: 'tx' | 'rx'
  topic: string
  summary: string
}

const MAX_LOGS = 40

export function useMobileEdge() {
  const brokerUrl = ref(getDefaultMqttWsUrl())
  const connectionState = ref<MqttConnectionState>('disconnected')
  const lastError = ref<string | null>(null)
  const intervalSeconds = ref(2)
  const simulating = ref(false)
  const room = reactive(createInitialMobileRoom('A', 'A-MOBILE-1'))

  const tickCount = ref(0)
  const publishedCount = ref(0)
  const commandsReceived = ref(0)
  const acksPublished = ref(0)
  const lastSentAt = ref<string | null>(null)
  const trafficLogs = ref<EdgeTrafficLog[]>([])

  let client: MqttClient | null = null
  let timerId: ReturnType<typeof setInterval> | null = null
  let subscribedRoom: { buildingId: BuildingId; roomId: string } | null = null

  const roomIdValid = computed(() => ROOM_ID_PATTERN.test(room.roomId.trim()))
  const fogTarget = computed(() => `fog-${room.buildingId.toLowerCase()}`)

  function appendLog(direction: 'tx' | 'rx', topic: string, summary: string) {
    const entry: EdgeTrafficLog = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      at: new Date().toLocaleTimeString(),
      direction,
      topic,
      summary,
    }
    trafficLogs.value = [entry, ...trafficLogs.value].slice(0, MAX_LOGS)
  }

  function publishEnvelope(envelope: MqttMessageEnvelope, summary: string): boolean {
    if (!client || !client.connected) return false
    client.publish(envelope.topic, JSON.stringify(envelope.payload), { qos: 1 }, (err) => {
      if (err) {
        lastError.value = err.message
      }
    })
    appendLog('tx', envelope.topic, summary)
    return true
  }

  function subscribeCurrentRoom() {
    if (!client || !client.connected || !roomIdValid.value) return
    const nextRoomId = room.roomId.trim()
    if (subscribedRoom) {
      const oldTopics = getRoomTopics(subscribedRoom.buildingId, subscribedRoom.roomId)
      client.unsubscribe([oldTopics.actuatorPattern, oldTopics.roomControl])
    }
    const topics = getRoomTopics(room.buildingId, nextRoomId)
    client.subscribe([topics.actuatorPattern, topics.roomControl, topics.systemControl], { qos: 1 })
    subscribedRoom = { buildingId: room.buildingId, roomId: nextRoomId }
  }

  function handleIncomingMessage(topic: string, rawPayload: Uint8Array) {
    let parsed: Record<string, unknown>
    try {
      const text = new TextDecoder().decode(rawPayload)
      parsed = JSON.parse(text) as Record<string, unknown>
    } catch {
      return
    }

    if (topic === getRoomTopics(room.buildingId, room.roomId).systemControl) {
      const paused = parsed.paused
      if (typeof paused === 'boolean') {
        commandsReceived.value += 1
        appendLog('rx', topic, `system_control paused=${paused}`)
        if (paused) stopSimulation()
        else startSimulation()

        const ackTopic = getRoomTopics(room.buildingId, room.roomId).systemAck
        const ackPayload = {
          schema_version: '1.0',
          event_id: crypto.randomUUID(),
          trace_id: typeof parsed.trace_id === 'string' ? parsed.trace_id : crypto.randomUUID(),
          event_type: 'system_control_ack',
          timestamp: new Date().toISOString(),
          mode: 'fog-cloud',
          command_id: typeof parsed.event_id === 'string' ? parsed.event_id : crypto.randomUUID(),
          paused,
          success: true,
        }
        if (publishEnvelope({ topic: ackTopic, payload: ackPayload }, `system_control_ack paused=${paused}`)) {
          acksPublished.value += 1
        }
      }
      return
    }

    const actuatorAck = applyIncomingActuatorCommand(room, topic, parsed)
    if (actuatorAck) {
      commandsReceived.value += 1
      const summary = `${String(parsed.actuator_type)} -> ${String(parsed.action)} (${String(parsed.fog_id ?? 'fog')})`
      appendLog('rx', topic, summary)
      if (publishEnvelope(actuatorAck, `ack ${String(parsed.actuator_type)} success=${String(actuatorAck.payload.success)}`)) {
        acksPublished.value += 1
      }
      return
    }

    const roomAck = applyIncomingRoomControl(room, topic, parsed)
    if (roomAck) {
      commandsReceived.value += 1
      appendLog('rx', topic, `room_control ${String(parsed.control)}`)
      if (publishEnvelope(roomAck, `room_control_ack ${String(parsed.control)}`)) {
        acksPublished.value += 1
      }
    }
  }

  function connect() {
    disconnect()
    const targetUrl = brokerUrl.value.trim()
    if (!targetUrl) {
      connectionState.value = 'error'
      lastError.value = 'Ingresa una URL WebSocket MQTT válida.'
      return
    }

    lastError.value = null
    connectionState.value = 'connecting'
    const clientId = `campuspulse-web-edge-${Math.random().toString(36).slice(2, 8)}`
    const nextClient = mqtt.connect(targetUrl, {
      clientId,
      clean: true,
      connectTimeout: 5000,
      reconnectPeriod: 2000,
    })

    nextClient.on('connect', () => {
      connectionState.value = 'connected'
      lastError.value = null
      subscribeCurrentRoom()
    })

    nextClient.on('reconnect', () => {
      connectionState.value = 'reconnecting'
    })

    nextClient.on('close', () => {
      if (client === nextClient && connectionState.value !== 'error') {
        connectionState.value = 'disconnected'
      }
    })

    nextClient.on('error', (err) => {
      connectionState.value = 'error'
      lastError.value = err.message || 'Error conectando por MQTT WebSocket'
    })

    nextClient.on('message', (topic, payload) => {
      handleIncomingMessage(topic, payload)
    })

    client = nextClient
  }

  function disconnect() {
    stopSimulation()
    subscribedRoom = null
    if (client) {
      client.end(true)
      client = null
    }
    connectionState.value = 'disconnected'
  }

  function sendTickNow(advancePhysics = true) {
    if (!roomIdValid.value) {
      lastError.value = 'El ID de aula solo puede tener letras, números, guion y guion bajo.'
      return 0
    }
    if (advancePhysics) {
      stepMobileRoom(room, intervalSeconds.value)
    }
    tickCount.value += 1
    if (!client || !client.connected) {
      return 0
    }

    const envelopes = collectEnabledReadings(room)
    let sent = 0
    for (const envelope of envelopes) {
      const metric = String(envelope.payload.metric)
      const val = String(envelope.payload.value)
      const unit = String(envelope.payload.unit)
      if (publishEnvelope(envelope, `${metric}=${val} ${unit}`)) {
        sent += 1
      }
    }
    publishedCount.value += sent
    if (sent > 0) {
      lastSentAt.value = new Date().toLocaleTimeString()
    }
    return sent
  }

  function startSimulation() {
    if (timerId !== null) clearInterval(timerId)
    simulating.value = true
    sendTickNow(false)
    timerId = setInterval(() => {
      sendTickNow(true)
    }, Math.max(1, intervalSeconds.value) * 1000)
  }

  function stopSimulation() {
    if (timerId !== null) {
      clearInterval(timerId)
      timerId = null
    }
    simulating.value = false
  }

  function toggleSimulation() {
    if (simulating.value) stopSimulation()
    else startSimulation()
  }

  function setBuilding(buildingId: BuildingId) {
    const previousDefault = `${room.buildingId}-MOBILE-1`
    room.buildingId = buildingId
    if (room.roomId === previousDefault || !room.roomId.trim()) {
      room.roomId = `${buildingId}-MOBILE-1`
    }
    subscribeCurrentRoom()
  }

  function applyPreset(preset: 'normal' | 'high_co2' | 'high_temp' | 'empty_energy') {
    if (preset === 'normal') {
      room.temperature = 23.0
      room.co2 = 520
      room.occupancy = 12
      room.energy = 250
    } else if (preset === 'high_co2') {
      room.occupancy = 34
      room.co2 = 1350
      room.actuators.ventilation = false
    } else if (preset === 'high_temp') {
      room.temperature = 31.5
      room.actuators.ac = false
    } else if (preset === 'empty_energy') {
      room.occupancy = 0
      room.actuators.lighting = true
      room.actuators.ac = false
      room.energy = 240
    }
    if (connectionState.value === 'connected') {
      sendTickNow(false)
    }
  }

  function toggleSensor(metric: EdgeMetric) {
    room.sensorEnabled[metric] = !room.sensorEnabled[metric]
  }

  function toggleActuatorLocal(actuator: EdgeActuator) {
    room.actuators[actuator] = !room.actuators[actuator]
  }

  watch(intervalSeconds, () => {
    if (simulating.value) {
      startSimulation()
    }
  })

  watch(
    () => room.roomId,
    () => {
      if (connectionState.value === 'connected' && roomIdValid.value) {
        subscribeCurrentRoom()
      }
    },
  )

  onBeforeUnmount(() => {
    disconnect()
  })

  return {
    brokerUrl,
    connectionState,
    lastError,
    intervalSeconds,
    simulating,
    room,
    roomIdValid,
    fogTarget,
    tickCount,
    publishedCount,
    commandsReceived,
    acksPublished,
    lastSentAt,
    trafficLogs,
    connect,
    disconnect,
    sendTickNow,
    startSimulation,
    stopSimulation,
    toggleSimulation,
    setBuilding,
    applyPreset,
    toggleSensor,
    toggleActuatorLocal,
  }
}
