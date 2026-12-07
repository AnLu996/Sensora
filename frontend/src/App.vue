<script setup lang="ts">
import { computed, defineAsyncComponent } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { Map, Network, ListFilter, ChartNoAxesCombined, FlaskConical, TrendingUp, PanelLeftClose, PanelLeftOpen, Bell, Pause, Play, Smartphone } from '@lucide/vue'
import CampusOverview from '@/components/CampusOverview.vue'
import { useCampusLive } from '@/composables/useCampusLive'
import { useConsoleStore } from '@/stores/console'

const ArchitectureLive = defineAsyncComponent(() => import('@/components/ArchitectureLive.vue'))
const EventExplorer = defineAsyncComponent(() => import('@/components/EventExplorer.vue'))
const AnalyticsView = defineAsyncComponent(() => import('@/components/AnalyticsDashboard.vue'))
const ExperimentLab = defineAsyncComponent(() => import('@/components/ExperimentLab.vue'))
const PredictionsView = defineAsyncComponent(() => import('@/components/PredictionsView.vue'))
const MobileEdgeView = defineAsyncComponent(() => import('@/components/MobileEdgeView.vue'))

type TabId = 'campus' | 'architecture' | 'events' | 'analytics' | 'experiments' | 'predictions' | 'mobile-edge'
const route = useRoute()
const router = useRouter()
const activeTab = computed(() => (route.name ?? 'campus') as TabId)
const consoleStore = useConsoleStore()
const { sidebarCollapsed, notificationsOpen } = storeToRefs(consoleStore)
const tabs = [
  { id: 'campus', icon: Map, label: 'Campus Overview' },
  { id: 'architecture', icon: Network, label: 'Architecture Live' },
  { id: 'events', icon: ListFilter, label: 'Data Explorer' },
  { id: 'analytics', icon: ChartNoAxesCombined, label: 'Analytics' },
  { id: 'experiments', icon: FlaskConical, label: 'Experiment Lab' },
  { id: 'predictions', icon: TrendingUp, label: 'Predictions' },
]
const {
  wsConnected, lastError, health, campus, architecture, metrics, events,
  campusHistory, roomHistory, pendingCommands, commandFeedback, toggleActuator,
  pendingControls, controlFeedback, setRoomEnvironment, setSensorState,
  setSimulationPaused,
  setProcessingMode,
  setRoomMode,
  initialLoading, nowMs, connectionState,
} = useCampusLive()
const activeFog = computed(() => architecture.value.nodes.filter((node) => node.status === 'online').length)
</script>

<template>
  <MobileEdgeView v-if="activeTab === 'mobile-edge'" />
  <div v-else class="shell" :class="{ 'sidebar-is-collapsed': sidebarCollapsed }">
    <aside class="sidebar" aria-label="Navegación principal">
      <div class="sidebar-brand"><div class="brand-logo">CP</div><div class="brand-copy"><strong>CampusPulse</strong><small>OPERATIONS CONSOLE</small></div><button class="sidebar-collapse" type="button" :aria-label="sidebarCollapsed ? 'Expandir barra lateral' : 'Plegar barra lateral'" @click="consoleStore.toggleSidebar()"><PanelLeftOpen v-if="sidebarCollapsed" :size="18" /><PanelLeftClose v-else :size="18" /></button></div>
      <div class="sidebar-caption">OBSERVAR</div>
      <nav class="sidebar-nav">
        <button v-for="tab in tabs" :key="tab.id" type="button" class="sidebar-link" :class="{ active: activeTab === tab.id }" :aria-current="activeTab === tab.id ? 'page' : undefined" :title="tab.label" @click="router.push({ name: tab.id })">
          <component :is="tab.icon" class="nav-icon" :size="18" aria-hidden="true" /><span>{{ tab.label }}</span>
          <span v-if="tab.id === 'events' && events.length" class="nav-count">{{ events.length }}</span>
        </button>
        <button type="button" class="sidebar-link" title="Edge Web Móvil (MQTT WS)" @click="router.push({ name: 'mobile-edge' })">
          <Smartphone class="nav-icon" :size="18" aria-hidden="true" /><span>Edge Web Móvil</span>
        </button>
      </nav>
      <div class="sidebar-footer"><span class="status-light" :class="health?.mqtt_connected ? 'live' : ''"></span><div><strong>{{ health?.mqtt_connected ? 'Red local activa' : 'Red local sin conexión' }}</strong><small>Edge → MQTT → Fog</small></div></div>
    </aside>

    <div class="main-column">
      <header class="topbar">
        <div><p class="eyebrow">CAMPUS VIRTUAL · MONITOREO EDGE / FOG / CLOUD</p><h1>{{ tabs.find((tab) => tab.id === activeTab)?.label }}</h1></div>
        <div class="status-pills" aria-label="Estado del sistema">
          <span class="pill" :class="connectionState === 'live' ? 'ok' : connectionState === 'offline' ? 'danger' : 'warn'"><span class="dot"></span>{{ { loading: 'Iniciando', offline: 'Sistema sin conexión', paused: 'Simulación pausada', waiting: 'Esperando lecturas', stale: 'Datos desactualizados', live: 'Sistema en vivo' }[connectionState] }}</span>
          <span class="pill" :class="wsConnected ? 'ok' : 'warn'"><span class="dot"></span>WebSocket {{ wsConnected ? 'en vivo' : 'sin conexión' }}</span>
          <span class="pill" :class="health?.mqtt_connected ? 'ok' : 'danger'"><span class="dot"></span>MQTT {{ health?.mqtt_connected ? 'activo' : 'desconectado' }}</span>
          <span class="pill info">Fog {{ activeFog }}/{{ architecture.nodes.length }}</span>
          <span class="pill" :class="!health || health.cloud_mode !== 'cloud' ? 'violet' : health.cloud_verified ? 'ok' : 'warn'"><span v-if="health?.cloud_mode === 'cloud'" class="dot"></span>{{ !health ? 'Cloud sin verificar' : health.cloud_mode !== 'cloud' ? 'Cloud local · sin AWS' : health.cloud_verified ? 'AWS Cloud verificado' : 'AWS Cloud sin respuesta' }}</span>
          <label class="topbar-mode">Modo<select class="select" aria-label="Modo de procesamiento" :value="health?.processing_mode ?? 'fog-cloud'" :disabled="!health?.mqtt_connected || health.cloud_mode !== 'cloud' || Boolean(pendingControls['system-simulation'])" title="Cloud-only: el Fog solo reenvía y AWS decide" @change="setProcessingMode(($event.target as HTMLSelectElement).value as 'fog-cloud' | 'cloud-only')"><option value="fog-cloud">Fog-Cloud</option><option value="cloud-only">Cloud-only</option></select></label>
          <button type="button" class="topbar-pause" :disabled="!health?.mqtt_connected || Boolean(pendingControls['system-simulation'])" :title="controlFeedback['system-simulation'] || 'Pausa el simulador Edge; requiere confirmación MQTT'" @click="setSimulationPaused(health?.simulation_paused !== true)"><Play v-if="health?.simulation_paused" :size="15" /><Pause v-else :size="15" />{{ pendingControls['system-simulation'] ? 'Esperando Edge' : health?.simulation_paused ? 'Reanudar Edge' : 'Pausar Edge' }}</button>
          <button class="alert-button" type="button" :aria-label="`Alertas: ${campus.recent_anomalies.length}`" :aria-expanded="notificationsOpen" @click="notificationsOpen = !notificationsOpen"><Bell :size="17" /><span v-if="campus.recent_anomalies.length">{{ campus.recent_anomalies.length }}</span></button>
        </div>
      </header>

      <div v-if="notificationsOpen" class="notification-panel"><strong>Alertas recientes</strong><p v-if="!campus.recent_anomalies.length">No hay alertas observadas.</p><div v-for="event in campus.recent_anomalies.slice(0, 5)" :key="event.event_id">{{ event.room_id }} · {{ event.metric }}: {{ event.value }}</div></div>

      <main class="content">
        <div v-if="initialLoading" class="status-banner loading" role="status"><strong>Conectando con Control Plane…</strong><span>Consultando el estado del campus y la red local.</span></div>
        <div v-else-if="lastError" class="banner-error" role="alert"><strong>No se pudieron actualizar los datos.</strong> {{ lastError }}. Las últimas lecturas visibles pueden estar desactualizadas.</div>
        <div v-else-if="connectionState === 'offline'" class="status-banner stale" role="status"><strong>Red local sin conexión.</strong><span>Control Plane responde, pero MQTT no está disponible. Los valores conservados son históricos.</span></div>
        <div v-else-if="connectionState === 'stale'" class="status-banner stale" role="status"><strong>Telemetría desactualizada.</strong><span>La última lectura de Edge supera los 12 s. Comprueba Edge, MQTT y Fog antes de interpretar los valores.</span></div>
        <div v-else-if="connectionState === 'waiting'" class="status-banner" role="status"><strong>Esperando telemetría.</strong><span>El Control Plane responde, pero todavía no se han observado lecturas de Edge.</span></div>
        <KeepAlive>
          <CampusOverview v-if="activeTab === 'campus'" :campus="campus" :architecture="architecture" :now-ms="nowMs" :connection-state="connectionState" :campus-history="campusHistory" :room-history="roomHistory" :events="events" :pending-commands="pendingCommands" :command-feedback="commandFeedback" :pending-controls="pendingControls" :control-feedback="controlFeedback" :mqtt-connected="health?.mqtt_connected ?? false" :on-toggle-actuator="toggleActuator" :on-set-environment="setRoomEnvironment" :on-set-sensor="setSensorState" :on-set-mode="setRoomMode" />
          <ArchitectureLive v-else-if="activeTab === 'architecture'" :campus="campus" :now-ms="nowMs" :architecture="architecture" :health="health" :events="events" />
          <EventExplorer v-else-if="activeTab === 'events'" :live-events="events" :ws-connected="wsConnected" />
          <AnalyticsView v-else-if="activeTab === 'analytics'" :architecture="architecture" :campus="campus" :history="campusHistory" :metrics="metrics" :events="events" :now-ms="nowMs" />
          <ExperimentLab v-else-if="activeTab === 'experiments'" :metrics="metrics" :campus="campus" :mqtt-connected="health?.mqtt_connected ?? false" :pending-controls="pendingControls" :control-feedback="controlFeedback" :on-set-environment="setRoomEnvironment" :on-set-sensor="setSensorState" />
          <PredictionsView v-else-if="activeTab === 'predictions'" :campus="campus" />
        </KeepAlive>
      </main>
    </div>
  </div>
</template>
