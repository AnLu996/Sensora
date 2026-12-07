export type CloudMode = 'cloud' | 'local-mock'

export interface RoomActuators {
  ventilation: boolean
  ac: boolean
  lighting: boolean
  [key: string]: boolean
}

export interface RoomSnapshot {
  building_id: string
  room_id: string
  metrics: Record<string, number>
  units: Record<string, string>
  metric_updated_at?: Record<string, string>
  actuators: RoomActuators
  sensor_enabled?: Record<string, boolean>
  manual_control?: boolean
  last_updated: string | null
  last_reading_at?: string | null
}

export interface BuildingSummary {
  building_id: string
  room_count: number
  avg_temperature: number | null
  avg_co2: number | null
  total_occupancy: number
  total_energy_w: number
  rooms: RoomSnapshot[]
}

export interface CampusEvent {
  event_id: string
  trace_id: string
  event_type: string
  timestamp: string
  mode?: string
  building_id?: string
  room_id?: string
  sensor_id?: string
  metric?: string
  value?: number
  unit?: string
  threshold?: number
  rule_name?: string
  fog_id?: string
  actuator_id?: string
  actuator_type?: string
  action?: 'on' | 'off'
  success?: boolean
  command_id?: string
  control?: 'environment' | 'sensor' | 'mode'
  sensor_metric?: string
  enabled?: boolean
  manual?: boolean
  paused?: boolean
  applied?: Record<string, number | boolean>
  error?: string | null
  active_sensors?: number
  epoch?: number
  status?: string
  failed_fog_id?: string
  backup_fog_id?: string
  affected_building_id?: string
  window_seconds?: number
  sensor_count?: number
  aggregates?: Record<
    string,
    {
      avg: number
      max: number
      min: number
      count: number
    }
  >
}

export interface CampusSnapshot {
  timestamp: string
  building_count: number
  room_count: number
  total_occupancy: number
  total_energy_w: number
  buildings: BuildingSummary[]
  recent_anomalies: CampusEvent[]
}

export interface FogRemoteMetrics {
  fog_id?: string
  buildings?: string[]
  epoch?: number
  mqtt_connected?: boolean
  active_sensors?: number
  readings_processed?: number
  commands_emitted?: number
  aggregates_emitted?: number
  anomalies_emitted?: number
  outbox_pending?: number
  cloud_requests?: number
  cloud_bytes?: number
  failure_simulated?: boolean
  cloud_link_up?: boolean
}

export interface FogNodeState {
  fog_id: string
  buildings: string[]
  status: 'online' | 'failed' | 'unknown'
  epoch: number
  active_sensors: number
  last_heartbeat_iso: string | null
  remote_metrics: FogRemoteMetrics
}

export interface ArchitectureSnapshot {
  epoch: number
  failover_timeout_seconds: number
  cloud_mode?: CloudMode
  nodes: FogNodeState[]
  recent_failovers: CampusEvent[]
}

export interface HealthStatus {
  status: string
  mqtt_connected: boolean
  cloud_mode: CloudMode
  cloud_verified?: boolean
  ws_clients: number
  simulation_paused?: boolean | null
  processing_mode?: 'fog-cloud' | 'cloud-only'
}

export interface MetricsSummary {
  total_events_stored: number
  counts_by_type: Record<string, number>
  known_sensors: number
  known_rooms: number
  ws_clients?: number
  cloud_mode?: CloudMode
}

export interface EventsQueryResponse {
  source: CloudMode
  items: CampusEvent[]
}

export interface ModelMetrics {
  mae: number
  rmse: number
  r2: number
}

export interface PredictionResponse {
  source: CloudMode
  building_id: string
  horizon_minutes?: number
  predicted_energy_w: number
  model_version: string
  features_used: string[]
  metrics?: ModelMetrics
  baseline_metrics?: ModelMetrics
}
