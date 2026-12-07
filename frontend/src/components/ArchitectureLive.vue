<script setup lang="ts">
import { computed, ref } from 'vue'
import ArchitectureGraph from '@/components/ArchitectureGraph.vue'
import { sendCloudLink, sendFogFailure } from '@/services/api'
import type { ArchitectureSnapshot, CampusEvent, CampusSnapshot, HealthStatus } from '@/types/campus'
import { isReadingFresh } from '@/utils/telemetry'

const props = defineProps<{
  campus: CampusSnapshot
  nowMs: number
  architecture: ArchitectureSnapshot
  health: HealthStatus | null
  events: CampusEvent[]
}>()

const rooms = computed(() => props.campus.buildings.flatMap((building) => building.rooms))
const liveRooms = computed(() => rooms.value.filter((room) => isReadingFresh(room, props.nowMs)).length)
const online = computed(() => props.architecture.nodes.filter((node) => node.status === 'online').length)
const total = (key: 'commands_emitted' | 'outbox_pending' | 'cloud_requests' | 'cloud_bytes') =>
  props.architecture.nodes.reduce((sum, node) => sum + Number(node.remote_metrics?.[key] ?? 0), 0)
const linkUp = computed(() => !props.architecture.nodes.some((node) => node.remote_metrics?.cloud_link_up === false))
const controlError = ref('')
async function control(action: () => Promise<unknown>) {
  controlError.value = ''
  try { await action() } catch { controlError.value = 'No se pudo enviar la orden. Revisa MQTT y el Control Plane.' }
}

function statusClass(status: string): string {
  if (status === 'online') return 'ok'
  if (status === 'failed') return 'danger'
  return 'warn'
}
</script>

<template>
  <div>
    <div class="page-heading"><div><p class="eyebrow">TOPOLOGÍA OBSERVADA</p><h2>Architecture Live</h2><p>Flujo de telemetría y estado disponible por capa.</p></div></div>
    <div class="layer-cards">
      <section class="card layer-card edge">
        <h3>Edge</h3><p class="layer-sub">Sensores y actuadores virtuales</p>
        <p class="layer-state" :class="liveRooms ? 'ok' : 'warn'">{{ liveRooms ? 'Transmitiendo lecturas' : 'Sin lecturas recientes' }}</p>
        <dl><dt>Aulas en línea</dt><dd>{{ liveRooms }} de {{ rooms.length }}</dd><dt>Sensores</dt><dd>{{ rooms.length * 4 }}</dd></dl>
      </section>
      <div class="layer-link">→<small>MQTT cada 2 s</small></div>
      <section class="card layer-card fog">
        <h3>Fog</h3><p class="layer-sub">3 nodos que deciden en la red local</p>
        <p class="layer-state" :class="online === architecture.nodes.length ? 'ok' : 'warn'">{{ online }} de {{ architecture.nodes.length }} nodos en línea</p>
        <dl><dt>Órdenes a actuadores</dt><dd>{{ total('commands_emitted') }}</dd><dt>Cola pendiente</dt><dd>{{ total('outbox_pending') }}</dd></dl>
      </section>
      <div class="layer-link">→<small>HTTPS: alertas y resúmenes</small></div>
      <section class="card layer-card cloud">
        <h3>Cloud</h3><p class="layer-sub">AWS serverless</p>
        <p class="layer-state" :class="linkUp && health?.cloud_verified ? 'ok' : 'warn'">{{ health?.cloud_mode !== 'cloud' ? 'Sin AWS (modo local)' : !linkUp ? 'Internet cortado (simulado)' : health?.cloud_verified ? 'La API responde' : 'La API no responde' }}</p>
        <dl><dt>Envíos del Fog</dt><dd>{{ total('cloud_requests') }}</dd><dt>Datos enviados</dt><dd>{{ (total('cloud_bytes') / 1024).toFixed(1) }} KiB</dd></dl>
        <button type="button" class="btn-secondary" :disabled="!health?.mqtt_connected" @click="control(() => sendCloudLink(!linkUp))">{{ linkUp ? 'Cortar internet' : 'Restaurar internet' }}</button>
      </section>
    </div>
    <p v-if="controlError" class="helper-text" role="alert">{{ controlError }}</p>
    <ArchitectureGraph :architecture="architecture" :health="health" :events="events" :campus="campus" />
    <div class="card"><h3 class="section-title">Modo de procesamiento</h3><p class="helper-text">Se elige en el selector «Modo» de la barra superior. En Fog-Cloud el nodo local decide; en Cloud-only solo reenvía cada lectura y la decisión vuelve desde AWS.</p></div>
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
        <button type="button" class="btn-secondary" style="margin-top: 10px" :disabled="!health?.mqtt_connected" @click="control(() => sendFogFailure(node.fog_id, !node.remote_metrics.failure_simulated))">
          {{ node.remote_metrics.failure_simulated ? 'Encender nodo' : 'Apagar nodo (simular falla)' }}
        </button>
      </div>
    </div>

    <div class="card">
      <h2 class="section-title">Historial de Failover Fog</h2>
      <div v-if="architecture.recent_failovers.length === 0" class="empty-state">
        Sin eventos de failover registrados. Para probarlo, usa «Apagar nodo» en una de las tarjetas.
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

<style scoped>
.layer-cards { display: flex; gap: 12px; align-items: stretch; margin-bottom: 16px; flex-wrap: wrap; }
.layer-card { flex: 1 1 220px; border-top: 4px solid var(--layer); }
.layer-card.edge { --layer: #319c86; }
.layer-card.fog { --layer: #648dcc; }
.layer-card.cloud { --layer: #cf983e; }
.layer-card h3 { margin: 0; font-size: 1.7rem; color: var(--layer); }
.layer-sub { margin: 2px 0 12px; color: var(--muted); }
.layer-state { font-weight: 700; }
.layer-state.ok { color: #43d7b2; }
.layer-state.warn { color: #eab665; }
.layer-card dl { display: grid; grid-template-columns: 1fr auto; gap: 6px; margin: 0 0 12px; }
.layer-card dd { margin: 0; font-weight: 700; font-size: 1.15rem; }
.layer-link { display: flex; flex-direction: column; justify-content: center; align-items: center; max-width: 90px; text-align: center; font-size: 1.6rem; }
.layer-link small { font-size: 0.72rem; color: var(--muted); }
</style>
