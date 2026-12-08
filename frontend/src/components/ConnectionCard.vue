<script setup lang="ts">
import type { ConnectionInfo } from '../services/api'
import { CONN_STATUS_LABEL, TYPE_LABEL } from '../services/connections'
import { formatDate } from '../services/memory'

/** `checkError` = reason of the last failed check in this session (GET does not return it). */
defineProps<{ connection: ConnectionInfo; checkError?: string | null; testing?: boolean }>()
const emit = defineEmits<{ test: []; edit: []; delete: [] }>()
</script>

<template>
  <article class="memory-card source-card connection-card">
    <header>
      <h3>{{ connection.name }}</h3>
      <span class="chip static">{{ TYPE_LABEL[connection.type as keyof typeof TYPE_LABEL] ?? connection.type }}</span>
      <span class="status" :class="connection.status" role="status">
        {{ testing ? 'Prüfe…' : (CONN_STATUS_LABEL[connection.status as keyof typeof CONN_STATUS_LABEL] ?? connection.status) }}
      </span>
    </header>
    <p class="source-path muted">
      <code>{{ connection.base_url }}</code>
      · Benutzer: {{ connection.username || 'wird bei der Prüfung ermittelt' }}
    </p>
    <p class="source-stats">
      Zuletzt geprüft: {{ connection.last_check_at ? formatDate(connection.last_check_at) : 'noch nie' }}
    </p>
    <p v-if="checkError" class="error source-error" role="alert">Prüfung fehlgeschlagen: {{ checkError }}</p>
    <footer>
      <span class="actions">
        <button type="button" :disabled="testing" @click="emit('test')">Prüfen</button>
        <button type="button" @click="emit('edit')">Bearbeiten</button>
        <button type="button" class="danger" @click="emit('delete')">Entfernen</button>
      </span>
    </footer>
  </article>
</template>
