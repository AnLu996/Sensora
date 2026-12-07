<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ value: unknown }>()
const highlighted = computed(() => JSON.stringify(props.value, null, 2)
  .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
  .replace(/("(?:\\.|[^"\\])*"\s*:|"(?:\\.|[^"\\])*"|\b(?:true|false|null)\b|-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)/g, (token) => {
    const cls = token.endsWith(':') ? 'json-key' : token.startsWith('"') ? 'json-string' : /^(true|false|null)$/.test(token) ? 'json-boolean' : 'json-number'
    return `<span class="${cls}">${token}</span>`
  }))
</script>

<template><pre class="json-box mono" v-html="highlighted"></pre></template>
