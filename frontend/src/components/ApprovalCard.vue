<script setup lang="ts">
import type { ApprovalStatus } from '../services/api'

defineProps<{
  tool: string
  args: Record<string, unknown>
  summary: string
  status: ApprovalStatus
  result?: string
  error?: string
  busy?: boolean
}>()
const emit = defineEmits<{ decide: [approve: boolean] }>()

const statusText: Record<ApprovalStatus, string> = {
  pending: 'Wartet auf Freigabe',
  approved: 'Freigegeben',
  rejected: 'Abgelehnt',
  executed: 'Ausgeführt',
  failed: 'Fehlgeschlagen',
}
</script>

<template>
  <section class="approval" :class="status" role="group" :aria-label="`Freigabe: ${summary}`">
    <header>
      <strong>Freigabe erforderlich</strong> <span class="status">{{ statusText[status] }}</span>
    </header>
    <p>{{ summary }}</p>
    <details>
      <summary>Details: <code>{{ tool }}</code></summary>
      <pre>{{ JSON.stringify(args, null, 2) }}</pre>
    </details>
    <div v-if="status === 'pending' && !result" class="actions">
      <button type="button" class="primary" :disabled="busy" @click="emit('decide', true)">Freigeben</button>
      <button type="button" :disabled="busy" @click="emit('decide', false)">Ablehnen</button>
    </div>
    <pre v-if="result" class="tool-result">{{ result }}</pre>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </section>
</template>
