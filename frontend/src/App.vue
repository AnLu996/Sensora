<script setup lang="ts">
import { ref } from 'vue'
import ArchitectureLive from '@/components/ArchitectureLive.vue'
import CampusOverview from '@/components/CampusOverview.vue'
import EventExplorer from '@/components/EventExplorer.vue'
import ExperimentLab from '@/components/ExperimentLab.vue'
import { useCampusLive } from '@/composables/useCampusLive'

type TabId = 'campus' | 'architecture' | 'events' | 'experiments'

const activeTab = ref<TabId>('campus')
const {
  wsConnected,
  lastError,
  health,
  campus,
  architecture,
  metrics,
  events,
  campusHistory,
  roomHistory,
  toggleActuator,
} = useCampusLive()
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="brand-row">
        <div class="brand-logo">CP</div>
        <div class="brand">
          <h1>CampusPulse</h1>
          <p>Telemetría en vivo · Edge → Mosquitto → Fog → Control Plane</p>
        </div>
      </div>

      <div class="status-pills">
        <span class="pill" :class="wsConnected ? 'ok' : 'warn'">
          <span class="dot"></span>
          WS: {{ wsConnected ? 'conectado' : 'reconectando' }}
        </span>
        <span class="pill" :class="health?.mqtt_connected ? 'ok' : 'danger'">
          <span class="dot"></span>
          MQTT: {{ health?.mqtt_connected ? 'activo' : 'desconectado' }}
        </span>
        <span class="pill">
          Eventos: {{ metrics.total_events_stored }}
        </span>
        <span class="pill violet">
          Cloud: {{ health?.cloud_mode ?? architecture.cloud_mode ?? 'local-mock' }}
        </span>
      </div>
    </header>

    <nav class="tabs">
      <button
        type="button"
        class="tab-btn"
        :class="{ active: activeTab === 'campus' }"
        @click="activeTab = 'campus'"
      >
        Campus Overview
        <span class="tab-badge">{{ campus.room_count }} aulas</span>
      </button>
      <button
        type="button"
        class="tab-btn"
        :class="{ active: activeTab === 'architecture' }"
        @click="activeTab = 'architecture'"
      >
        Architecture Live
        <span class="tab-badge">{{ architecture.nodes.filter((n) => n.status === 'online').length }}/{{ architecture.nodes.length }}</span>
      </button>
      <button
        type="button"
        class="tab-btn"
        :class="{ active: activeTab === 'events' }"
        @click="activeTab = 'events'"
      >
        Event Explorer
        <span class="tab-badge">{{ events.length }}</span>
      </button>
      <button
        type="button"
        class="tab-btn"
        :class="{ active: activeTab === 'experiments' }"
        @click="activeTab = 'experiments'"
      >
        Experiment Lab
      </button>
    </nav>

    <div v-if="lastError" class="banner-error">
      No se pudo consultar el Control Plane ({{ lastError }}). Asegúrate de tener OrbStack / Control Plane corriendo en :8000.
    </div>

    <CampusOverview
      v-if="activeTab === 'campus'"
      :campus="campus"
      :campus-history="campusHistory"
      :room-history="roomHistory"
      :on-toggle-actuator="toggleActuator"
    />
    <ArchitectureLive
      v-else-if="activeTab === 'architecture'"
      :architecture="architecture"
      :health="health"
    />
    <EventExplorer
      v-else-if="activeTab === 'events'"
      :live-events="events"
    />
    <ExperimentLab
      v-else
      :metrics="metrics"
      :campus="campus"
    />
  </div>
</template>
