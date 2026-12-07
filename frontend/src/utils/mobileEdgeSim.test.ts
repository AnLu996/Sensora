import { describe, expect, test } from 'bun:test'
import {
  applyIncomingActuatorCommand,
  applyIncomingRoomControl,
  buildSensorReading,
  collectEnabledReadings,
  createInitialMobileRoom,
  stepMobileRoom,
} from './mobileEdgeSim'

describe('mobileEdgeSim', () => {
  test('builds valid SensorReading envelopes matching shared schema', () => {
    const room = createInitialMobileRoom('B', 'B-MOBILE-2')
    const envelope = buildSensorReading(room, 'temperature')

    expect(envelope.topic).toBe('campus/building/B/room/B-MOBILE-2/sensor/temperature')
    expect(envelope.payload.event_type).toBe('sensor_reading')
    expect(envelope.payload.building_id).toBe('B')
    expect(envelope.payload.room_id).toBe('B-MOBILE-2')
    expect(envelope.payload.sensor_id).toBe('B-MOBILE-2-temperature')
    expect(envelope.payload.metric).toBe('temperature')
    expect(envelope.payload.unit).toBe('C')
    expect(envelope.payload.fog_id).toBe('fog-b')
    expect(typeof envelope.payload.event_id).toBe('string')
  })

  test('respects sensorEnabled when collecting readings', () => {
    const room = createInitialMobileRoom('A', 'A-MOBILE-1')
    room.sensorEnabled.co2 = false
    const readings = collectEnabledReadings(room)
    const metrics = readings.map((r) => r.payload.metric)

    expect(metrics).toEqual(['temperature', 'occupancy', 'energy'])
  })

  test('advances room physics and executes actuator commands with ack', () => {
    const room = createInitialMobileRoom('A', 'A-MOBILE-1')
    room.co2 = 1200
    stepMobileRoom(room, 2)
    expect(room.energy).toBeGreaterThan(0)

    const ack = applyIncomingActuatorCommand(
      room,
      'campus/building/A/room/A-MOBILE-1/actuator/ventilation',
      {
        building_id: 'A',
        room_id: 'A-MOBILE-1',
        actuator_type: 'ventilation',
        action: 'on',
        fog_id: 'fog-a',
        trace_id: 'trace-123',
      },
    )

    expect(ack).not.toBeNull()
    expect(room.actuators.ventilation).toBe(true)
    expect(ack?.topic).toBe('campus/building/A/room/A-MOBILE-1/actuator/ventilation/ack')
    expect(ack?.payload.success).toBe(true)
    expect(ack?.payload.trace_id).toBe('trace-123')
  })

  test('blocks fog actuator commands in manual mode but allows control-plane', () => {
    const room = createInitialMobileRoom('A', 'A-MOBILE-1')
    const modeAck = applyIncomingRoomControl(room, 'campus/building/A/room/A-MOBILE-1/control', {
      event_id: 'cmd-1',
      control: 'mode',
      manual: true,
    })
    expect(modeAck?.payload.success).toBe(true)
    expect(room.manualControl).toBe(true)

    const fogRejected = applyIncomingActuatorCommand(
      room,
      'campus/building/A/room/A-MOBILE-1/actuator/ac',
      {
        building_id: 'A',
        room_id: 'A-MOBILE-1',
        actuator_type: 'ac',
        action: 'on',
        fog_id: 'fog-a',
      },
    )
    expect(fogRejected?.payload.success).toBe(false)
    expect(room.actuators.ac).toBe(false)

    const cpAllowed = applyIncomingActuatorCommand(
      room,
      'campus/building/A/room/A-MOBILE-1/actuator/ac',
      {
        building_id: 'A',
        room_id: 'A-MOBILE-1',
        actuator_type: 'ac',
        action: 'on',
        fog_id: 'control-plane',
      },
    )
    expect(cpAllowed?.payload.success).toBe(true)
    expect(room.actuators.ac).toBe(true)
  })
})
