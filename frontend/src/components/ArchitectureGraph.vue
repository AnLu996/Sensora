<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { VueFlow, useVueFlow, type Node, type Edge, type NodeMouseEvent } from '@vue-flow/core'
import { Maximize2, ZoomIn, ZoomOut } from '@lucide/vue'
import type { ArchitectureSnapshot, CampusEvent, CampusSnapshot, HealthStatus } from '@/types/campus'
import { isReadingFresh } from '@/utils/telemetry'
import '@vue-flow/core/dist/style.css'

const props = defineProps<{
  architecture: ArchitectureSnapshot
  health: HealthStatus | null
  events: CampusEvent[]
  campus: CampusSnapshot
}>()
const selectedId = ref('edge-a')
const now = ref(Date.now())
let clock: number | null = null
onMounted(() => { clock = window.setInterval(() => { now.value = Date.now() }, 1000) })
onUnmounted(() => { if (clock !== null) window.clearInterval(clock) })
const buildingFilter = ref('')
const eventFilter = ref('')
const { fitView, zoomIn, zoomOut } = useVueFlow({ id: 'campuspulse-architecture' })

type Layer = 'edge' | 'fog' | 'cloud'
type Service = { id: string; label: string; layer: Layer; x: number; y: number; input: string; processing: string; output: string; protocol: string; building?: string }
const services: Service[] = [
  { id: 'edge-a', label: 'Edge · Ciencias', layer: 'edge', x: 20, y: 75, input: 'Ocupación y condiciones iniciales', processing: 'Simula aulas A101–A104', output: 'Lecturas y ACK de actuadores', protocol: 'MQTT QoS 1', building: 'A' },
  { id: 'edge-b', label: 'Edge · Ingeniería', layer: 'edge', x: 20, y: 205, input: 'Ocupación y condiciones iniciales', processing: 'Simula aulas B101–B104', output: 'Lecturas y ACK de actuadores', protocol: 'MQTT QoS 1', building: 'B' },
  { id: 'edge-c', label: 'Edge · Administración', layer: 'edge', x: 20, y: 335, input: 'Ocupación y condiciones iniciales', processing: 'Simula aulas C101–C104', output: 'Lecturas y ACK de actuadores', protocol: 'MQTT QoS 1', building: 'C' },
  { id: 'actuators', label: 'Actuadores virtuales', layer: 'edge', x: 20, y: 510, input: 'Comandos on/off', processing: 'Cambia estado en Edge', output: 'actuator_ack', protocol: 'MQTT QoS 1' },
  { id: 'mqtt', label: 'Broker MQTT', layer: 'fog', x: 288, y: 130, input: 'Lecturas, comandos y ACK', processing: 'Enruta topics', output: 'Mensajes suscritos', protocol: 'MQTT :18830' },
  { id: 'fog-a', label: 'Fog A', layer: 'fog', x: 515, y: 30, input: 'Lecturas del edificio A', processing: 'Reglas y agregación', output: 'Alertas, comandos, agregados', protocol: 'MQTT / HTTPS', building: 'A' },
  { id: 'fog-b', label: 'Fog B', layer: 'fog', x: 515, y: 160, input: 'Lecturas del edificio B', processing: 'Reglas y agregación', output: 'Alertas, comandos, agregados', protocol: 'MQTT / HTTPS', building: 'B' },
  { id: 'fog-c', label: 'Fog C', layer: 'fog', x: 515, y: 290, input: 'Lecturas del edificio C', processing: 'Reglas y agregación', output: 'Alertas, comandos, agregados', protocol: 'MQTT / HTTPS', building: 'C' },
  { id: 'rules', label: 'Motor de reglas', layer: 'fog', x: 515, y: 420, input: 'Temperatura y CO₂', processing: 'Evalúa umbrales locales', output: 'Anomalías y decisiones', protocol: 'Proceso Fog' },
  { id: 'outbox', label: 'SQLite Outbox', layer: 'fog', x: 515, y: 550, input: 'Eventos para Cloud', processing: 'Persiste y reintenta', output: 'Lotes confirmados', protocol: 'SQLite / HTTPS' },
  { id: 'coordinator', label: 'Coordinador Fog', layer: 'fog', x: 288, y: 425, input: 'Heartbeats', processing: 'Detecta fallos y reasigna', output: 'failover_event', protocol: 'MQTT / HTTP' },
  { id: 'api', label: 'API Gateway', layer: 'cloud', x: 790, y: 35, input: 'Eventos HTTPS', processing: 'Autentica y enruta', output: 'Solicitudes Lambda', protocol: 'HTTPS' },
  { id: 'ingest', label: 'Lambda Ingest', layer: 'cloud', x: 790, y: 140, input: 'Eventos API', processing: 'Valida esquema', output: 'Mensajes SQS', protocol: 'AWS Lambda' },
  { id: 'sqs', label: 'Amazon SQS', layer: 'cloud', x: 790, y: 245, input: 'Eventos validados', processing: 'Cola de ingestión', output: 'Lotes Worker', protocol: 'SQS' },
  { id: 'worker', label: 'Lambda Worker', layer: 'cloud', x: 790, y: 350, input: 'Mensajes SQS', processing: 'Idempotencia y escritura', output: 'DynamoDB / S3', protocol: 'AWS Lambda' },
  { id: 'dynamodb', label: 'DynamoDB', layer: 'cloud', x: 1015, y: 210, input: 'Eventos persistidos', processing: 'Índice por ID', output: 'Consultas', protocol: 'DynamoDB' },
  { id: 's3', label: 'Amazon S3', layer: 'cloud', x: 1015, y: 315, input: 'Histórico', processing: 'Almacena objetos', output: 'Exportación', protocol: 'S3' },
  { id: 'cloudwatch', label: 'CloudWatch', layer: 'cloud', x: 1015, y: 420, input: 'Logs y métricas AWS', processing: 'Observabilidad', output: 'Alarmas', protocol: 'CloudWatch' },
  { id: 'lambda-rules', label: 'Lambda Rules', layer: 'cloud', x: 790, y: 455, input: 'Eventos', processing: 'Reglas Cloud', output: 'Decisiones', protocol: 'AWS Lambda' },
  { id: 'lambda-query', label: 'Lambda Query', layer: 'cloud', x: 790, y: 560, input: 'Consultas API', processing: 'Lectura histórica', output: 'JSON', protocol: 'AWS Lambda' },
  { id: 'lambda-predict', label: 'Lambda Predict', layer: 'cloud', x: 1015, y: 535, input: 'Características', processing: 'Predicción', output: 'Potencia estimada', protocol: 'AWS Lambda' },
]

const recent = computed(() => props.events.filter((event) => now.value - Date.parse(event.timestamp) < 12000))
const cloudConfigured = computed(() => props.health?.cloud_mode === 'cloud')
const fogNode = (id: string) => props.architecture.nodes.find((node) => node.fog_id === id)
// Solo se afirma lo observado: la consulta prueba API, Query y DynamoDB; el envío del Fog prueba la ingesta.
const cloudStatus = (id: string) => {
  if (!cloudConfigured.value) return 'Sin conexión'
  if (props.health?.cloud_verified && ['api', 'lambda-query', 'dynamodb'].includes(id)) return 'Respondiendo'
  const sending = props.architecture.nodes.some((node) => Number(node.remote_metrics?.cloud_requests ?? 0) > 0 && node.remote_metrics?.cloud_link_up !== false && Number(node.remote_metrics?.outbox_pending ?? 0) === 0)
  if (sending && ['ingest', 'sqs'].includes(id)) return 'Aceptando eventos'
  return id === 's3' ? 'No desplegado' : 'Desplegado'
}
const nodeStatus = (service: Service) => {
  if (service.id === 'mqtt') return props.health?.mqtt_connected ? 'Conectado' : 'Desconectado'
  if (service.id.startsWith('fog-')) return fogNode(service.id)?.status ?? 'Sin heartbeat'
  if (service.layer === 'edge') return props.campus.buildings.some((building) => (!service.building || building.building_id === service.building) && building.rooms.some((room) => isReadingFresh(room, now.value))) ? 'Transmitiendo' : 'Sin transmisión reciente'
  if (service.layer === 'cloud') return cloudStatus(service.id)
  return props.health?.mqtt_connected ? 'Disponible' : 'Sin conexión'
}
const nodes = computed<Node[]>(() => services.map((service) => ({
  id: service.id,
  type: 'default',
  position: { x: service.x, y: service.y },
  data: { label: `${service.label}\n${nodeStatus(service)}` },
  class: `arch-node arch-${service.layer} ${nodeStatus(service) === 'online' || nodeStatus(service) === 'Transmitiendo' || ['Conectado', 'Respondiendo', 'Aceptando eventos'].includes(nodeStatus(service)) ? 'online' : 'inactive'} ${buildingFilter.value && service.building && service.building !== buildingFilter.value ? 'dimmed' : ''}`,
  draggable: false,
  connectable: false,
})))

type Link = { source: string; target: string; kind: 'reading' | 'aggregate' | 'command' | 'cloud' | 'control'; label?: string }
const baseLinks: Link[] = [
  ...['a', 'b', 'c'].map((letter): Link => ({ source: `edge-${letter}`, target: 'mqtt', kind: 'reading', label: 'MQTT' })),
  { source: 'fog-a', target: 'rules', kind: 'aggregate' }, { source: 'fog-b', target: 'rules', kind: 'aggregate' }, { source: 'fog-c', target: 'rules', kind: 'aggregate' },
  { source: 'rules', target: 'mqtt', kind: 'command', label: 'comando' }, { source: 'mqtt', target: 'actuators', kind: 'command', label: 'ACK' },
  { source: 'fog-a', target: 'outbox', kind: 'aggregate' }, { source: 'fog-b', target: 'outbox', kind: 'aggregate' }, { source: 'fog-c', target: 'outbox', kind: 'aggregate' },
  { source: 'outbox', target: 'api', kind: 'cloud', label: 'HTTPS' }, { source: 'api', target: 'ingest', kind: 'cloud' }, { source: 'ingest', target: 'sqs', kind: 'cloud' }, { source: 'sqs', target: 'worker', kind: 'cloud' },
  { source: 'worker', target: 'dynamodb', kind: 'cloud' }, { source: 'worker', target: 's3', kind: 'cloud' }, { source: 'worker', target: 'cloudwatch', kind: 'cloud' },
  { source: 'api', target: 'lambda-query', kind: 'cloud' }, { source: 'api', target: 'lambda-predict', kind: 'cloud' }, { source: 'ingest', target: 'lambda-rules', kind: 'cloud' },
  { source: 'coordinator', target: 'fog-a', kind: 'control' }, { source: 'coordinator', target: 'fog-b', kind: 'control' }, { source: 'coordinator', target: 'fog-c', kind: 'control' },
]
const links = computed<Link[]>(() => [
  ...baseLinks,
  ...['A', 'B', 'C'].map((building): Link => ({
    source: 'mqtt',
    target: props.architecture.nodes.find((node) => node.buildings.includes(building))?.fog_id ?? `fog-${building.toLowerCase()}`,
    kind: 'reading',
    label: building,
  })),
])
const colors = { reading: '#43d7b2', aggregate: '#82abef', command: '#c9a0e9', cloud: '#eab665', control: '#8fa2ba' }
const edges = computed<Edge[]>(() => links.value.map((link) => {
  const building = link.source.startsWith('edge-') ? link.source.at(-1)?.toUpperCase() : link.source === 'mqtt' && link.target.startsWith('fog-') ? link.label : undefined
  const observedFlow = (event: CampusEvent) => !building || event.building_id === building
  const active = link.kind === 'reading'
    ? props.health?.mqtt_connected && recent.value.some((event) => event.event_type === 'sensor_reading' && observedFlow(event))
    : link.kind === 'aggregate'
      ? recent.value.some((event) => event.event_type === 'sensor_aggregate' && (!link.source.startsWith('fog-') || event.fog_id === link.source))
      : link.kind === 'command'
        ? recent.value.some((event) => ['actuator_command', 'actuator_ack', 'anomaly_detected'].includes(event.event_type))
        : false
  return { id: `${link.source}-${link.target}-${link.label ?? link.kind}`, source: link.source, target: link.target, label: link.label,
    animated: Boolean(active && (!eventFilter.value || eventFilter.value === link.kind)),
    type: 'smoothstep', style: { stroke: colors[link.kind], strokeWidth: active ? 2.5 : 1.3, opacity: active ? .9 : .38 },
    class: buildingFilter.value && link.source.startsWith('edge-') && link.source.at(-1)?.toUpperCase() !== buildingFilter.value ? 'arch-edge-dimmed' : '',
  }
}))
const selected = computed(() => services.find((service) => service.id === selectedId.value) ?? services[0]!)
const metrics = computed(() => selected.value.id.startsWith('fog-') ? fogNode(selected.value.id)?.remote_metrics : null)
const outbox = computed(() => props.architecture.nodes.reduce((total, node) => total + (node.remote_metrics.outbox_pending ?? 0), 0))
function onNodeClick(event: NodeMouseEvent) { selectedId.value = event.node.id }
</script>

<template>
  <div class="arch-layout">
    <section class="arch-canvas-panel">
      <div class="arch-toolbar"><div><strong>Topología distribuida</strong><small>Arrastra para desplazar · rueda para zoom</small></div><div class="arch-toolbar-actions"><select v-model="buildingFilter" class="select" aria-label="Filtrar edificio"><option value="">Todos los edificios</option><option v-for="id in ['A','B','C']" :key="id" :value="id">Edificio {{ id }}</option></select><select v-model="eventFilter" class="select" aria-label="Filtrar flujo"><option value="">Todos los flujos</option><option value="reading">Lecturas</option><option value="aggregate">Agregados</option><option value="command">Comandos y ACK</option></select><button type="button" title="Alejar" aria-label="Alejar" @click="zoomOut()"><ZoomOut :size="16" /></button><button type="button" title="Acercar" aria-label="Acercar" @click="zoomIn()"><ZoomIn :size="16" /></button><button type="button" title="Ajustar grafo" aria-label="Ajustar grafo" @click="fitView()"><Maximize2 :size="16" /></button></div></div>
      <div class="arch-band-labels"><span>EDGE COMPUTING</span><span>FOG COMPUTING</span><span>AWS CLOUD · SERVERLESS</span></div>
      <VueFlow id="campuspulse-architecture" :nodes="nodes" :edges="edges" :fit-view-on-init="true" :min-zoom="0.35" :max-zoom="1.8" :nodes-draggable="false" :nodes-connectable="false" class="arch-flow" @node-click="onNodeClick" />
      <div class="arch-flow-legend"><span><i class="reading"></i> Lectura</span><span><i class="aggregate"></i> Agregado / Fog</span><span><i class="command"></i> Comando / ACK</span><span><i class="cloud"></i> Cloud</span><span>Animación: eventos recientes observados</span></div>
    </section>
    <aside class="arch-inspector"><p class="eyebrow">NODO SELECCIONADO</p><h3>{{ selected.label }}</h3><span class="pill" :class="selected.layer === 'edge' ? 'ok' : selected.layer === 'fog' ? 'info' : 'warn'">{{ selected.layer.toUpperCase() }}</span><p class="arch-node-status">{{ nodeStatus(selected) }}</p><div><h4>Input</h4><p>{{ selected.input }}</p></div><div><h4>Processing</h4><p>{{ selected.processing }}</p></div><div><h4>Output</h4><p>{{ selected.output }}</p></div><div><h4>Metrics</h4><p>Protocolo: {{ selected.protocol }}</p><p v-if="metrics">Lecturas: {{ metrics.readings_processed ?? '—' }} · Agregados: {{ metrics.aggregates_emitted ?? '—' }} · Outbox: {{ metrics.outbox_pending ?? '—' }}</p><p v-else-if="selected.id === 'outbox'">Pendientes observados: {{ outbox }}</p><p v-else>Rendimiento y recursos: sin medición disponible.</p></div><small v-if="selected.layer === 'cloud'">Configuración AWS no equivale a ejecución o persistencia confirmada.</small></aside>
  </div>
</template>
