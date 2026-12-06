<script setup lang="ts">
import ArchitectureGraph from '@/components/ArchitectureGraph.vue'
import type { ArchitectureSnapshot, CampusEvent, HealthStatus } from '@/types/campus'

defineProps<{
  architecture: ArchitectureSnapshot
  health: HealthStatus | null
  events: CampusEvent[]
}>()

function statusClass(status: string): string {
  if (status === 'online') return 'ok'
  if (status === 'failed') return 'danger'
  return 'warn'
}
</script>

<template>
  <div>
    <div class="page-heading"><div><p class="eyebrow">TOPOLOGÍA OBSERVADA</p><h2>Architecture Live</h2><p>Flujo de telemetría y estado disponible por capa.</p></div></div>
    <ArchitectureGraph :architecture="architecture" :health="health" :events="events" />
    <div class="card"><h3 class="section-title">Modo de procesamiento</h3><p class="helper-text">Fog-Cloud es el flujo local disponible. Cambiar a Cloud-only requiere `/api/system/mode` y el circuito de decisión síncrona; todavía no se puede seleccionar desde el panel.</p></div>
    <div class="card">
      <div class="building-section-head" style="margin-bottom: 14px">
        <h2 class="section-title" style="margin: 0">Flujo del sistema en tiempo real</h2>
        <span class="pill info">Epoch {{ architecture.epoch }} · Timeout {{ architecture.failover_timeout_seconds }}s</span>
      </div>

      <div class="pipeline-row">
        <div class="pipe-step">
          <strong>1. Edge</strong>
          <small>Sensores y actuadores por aula</small>
        </div>
        <div class="pipe-step">
          <strong>2. Mosquitto MQTT</strong>
          <small>Puerto local :18830 · {{ health?.mqtt_connected ? 'Conectado' : 'Desconectado' }}</small>
        </div>
        <div class="pipe-step">
          <strong>3. Fog Layer</strong>
          <small>Reglas locales · Ventana 30s · SQLite</small>
        </div>
        <div class="pipe-step">
          <strong>4. Control Plane</strong>
          <small>FastAPI + WebSocket · objetivo de failover &lt; 15s</small>
        </div>
        <div class="pipe-step">
          <strong>5. Cloud</strong>
          <small>Modo: {{ architecture.cloud_mode ?? 'local-mock' }}</small>
        </div>
      </div>
    </div>

    <div class="nodes-grid">
      <div v-if="!architecture.nodes.length" class="card empty-state">Sin heartbeats Fog observados todavía.</div>
      <div v-for="node in architecture.nodes" :key="node.fog_id" class="card">
        <div class="room-tile-head" style="margin-bottom: 8px">
          <span class="room-name">{{ node.fog_id }}</span>
          <span class="pill" :class="statusClass(node.status)">
            <span class="dot"></span>
            {{ node.status }}
          </span>
        </div>

        <div style="display: flex; gap: 6px; flex-wrap: wrap">
          <span class="pill info" v-for="b in node.buildings" :key="b">Edificio {{ b }}</span>
          <span v-if="node.buildings.length === 0" class="pill danger">Sin edificios</span>
        </div>

        <div class="kv-list">
          <div><span>Epoch:</span> <strong>{{ node.epoch }}</strong></div>
          <div><span>Sensores:</span> <strong>{{ node.active_sensors }}</strong></div>
          <div><span>Lecturas:</span> <strong>{{ node.remote_metrics.readings_processed ?? '—' }}</strong></div>
          <div><span>Comandos:</span> <strong>{{ node.remote_metrics.commands_emitted ?? '—' }}</strong></div>
          <div><span>Agregados:</span> <strong>{{ node.remote_metrics.aggregates_emitted ?? '—' }}</strong></div>
          <div><span>Outbox:</span> <strong>{{ node.remote_metrics.outbox_pending ?? '—' }}</strong></div>
        </div>
        <div style="margin-top: 12px; font-size: 0.78rem; color: var(--muted)">
          Último heartbeat:
          {{ node.last_heartbeat_iso ? new Date(node.last_heartbeat_iso).toLocaleTimeString() : 'sin recibir' }}
        </div>
      </div>
    </div>

    <div class="card">
      <h2 class="section-title">Historial de Failover Fog</h2>
      <div v-if="architecture.recent_failovers.length === 0" class="empty-state">
        Sin eventos de failover registrados. (Para probarlo en vivo: <code class="mono">docker compose stop fog-c</code>).
      </div>
      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Hora</th>
              <th>Nodo caído</th>
              <th>Nodo respaldo</th>
              <th>Edificio reasignado</th>
              <th>Epoch</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="fo in architecture.recent_failovers" :key="fo.event_id">
              <td>{{ new Date(fo.timestamp).toLocaleTimeString() }}</td>
              <td><span class="pill danger">{{ fo.failed_fog_id }}</span></td>
              <td><span class="pill ok">{{ fo.backup_fog_id }}</span></td>
              <td><strong>{{ fo.affected_building_id }}</strong></td>
              <td>{{ fo.epoch }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
