<script setup lang="ts">
import type { McpServerInfo } from '../services/api'
import { CONN_STATUS_LABEL } from '../services/connections'
import { TRANSPORT_LABEL } from '../services/mcp'
import { formatDate } from '../services/memory'

defineProps<{ server: McpServerInfo; testing?: boolean; savingTool?: string | null }>()
const emit = defineEmits<{ test: []; edit: []; delete: []; toggle: [tool: string, on: boolean] }>()

/** Checkbox shows the saved state; it flips once the server confirms the new allowlist. */
function onChange(event: Event, tool: string, current: boolean) {
  const el = event.target as HTMLInputElement
  emit('toggle', tool, el.checked)
  el.checked = current
}
</script>

<template>
  <article class="memory-card source-card connection-card">
    <header>
      <h3>{{ server.name }}</h3>
      <span class="chip static">{{ TRANSPORT_LABEL[server.transport as keyof typeof TRANSPORT_LABEL] ?? server.transport }}</span>
      <span v-if="!server.enabled" class="chip static">Deaktiviert</span>
      <span class="status" :class="server.status" role="status">
        {{ testing ? 'Prüfe…' : (CONN_STATUS_LABEL[server.status as keyof typeof CONN_STATUS_LABEL] ?? server.status) }}
      </span>
    </header>
    <p class="source-path muted">
      <code v-if="server.transport === 'stdio'">{{ [server.command, ...server.args].join(' ') }}</code>
      <code v-else>{{ server.url }}</code>
      <template v-if="server.env_keys.length"> · Variablen: {{ server.env_keys.join(', ') }}</template>
      <template v-if="server.has_token"> · Token gespeichert</template>
    </p>
    <p class="source-stats">
      {{ server.tool_count }} Werkzeuge · Zuletzt geprüft:
      {{ server.last_check_at ? formatDate(server.last_check_at) : 'noch nie' }}
    </p>
    <p v-if="server.last_error" class="error source-error" role="alert">{{ server.last_error }}</p>

    <fieldset v-if="server.tools.length" class="mcp-tools">
      <legend>Werkzeuge – angehakt = ohne Freigabe ausführen (nur für rein lesende Werkzeuge)</legend>
      <ul class="permission-list">
        <li v-for="t in server.tools" :key="t.name">
          <label :for="`mcp-${server.name}-${t.name}`">
            <code>{{ t.tool_name }}</code>
            <small class="muted">{{ t.description || 'Keine Beschreibung' }}</small>
          </label>
          <input
            :id="`mcp-${server.name}-${t.name}`"
            type="checkbox"
            :checked="t.auto"
            :disabled="savingTool === t.name"
            @change="onChange($event, t.name, t.auto)"
          />
        </li>
      </ul>
    </fieldset>

    <footer>
      <span class="actions">
        <button type="button" :disabled="testing" @click="emit('test')">Prüfen</button>
        <button type="button" @click="emit('edit')">Bearbeiten</button>
        <button type="button" class="danger" @click="emit('delete')">Entfernen</button>
      </span>
    </footer>
  </article>
</template>
