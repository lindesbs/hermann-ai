<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import type { McpServerInfo, McpServerInput, McpServerPatch, McpTransport } from '../services/api'
import { mcpInput, mcpPatch, TRANSPORT_LABEL, validateMcp, type McpForm } from '../services/mcp'

/** `server` = null → add, otherwise edit (name/transport fixed; PATCH with changed fields only). */
const props = defineProps<{ open: boolean; server: McpServerInfo | null; busy?: boolean; error?: string }>()
const emit = defineEmits<{ create: [input: McpServerInput]; update: [patch: McpServerPatch]; close: [] }>()

const dialog = ref<HTMLDialogElement>()
const form = reactive<McpForm>({ name: '', transport: 'stdio', command: '', args: '', env: '', url: '', token: '' })
const submitted = ref(false)
const errors = computed(() => (submitted.value ? validateMcp(form, !!props.server) : {}))

watch(
  () => props.open,
  (open) => {
    if (!dialog.value) return
    if (open && !dialog.value.open) {
      const s = props.server
      Object.assign(form, {
        name: s?.name ?? '',
        transport: (s?.transport as McpTransport) ?? 'stdio',
        command: s?.command ?? '',
        args: (s?.args ?? []).join('\n'),
        env: '',
        url: s?.url ?? '',
        token: '',
      })
      submitted.value = false
      dialog.value.showModal()
    } else if (!open && dialog.value.open) dialog.value.close()
  },
  { flush: 'post' },
)

function submit() {
  submitted.value = true
  if (Object.keys(validateMcp(form, !!props.server)).length) return
  if (props.server) emit('update', mcpPatch(props.server, form))
  else emit('create', mcpInput(form))
}
</script>

<template>
  <dialog ref="dialog" class="token-dialog memory-dialog" aria-labelledby="mcp-dialog-title" @close="emit('close')">
    <form novalidate @submit.prevent="submit">
      <h2 id="mcp-dialog-title">{{ server ? 'MCP-Server bearbeiten' : 'MCP-Server hinzufügen' }}</h2>

      <template v-if="!server">
        <label for="mcp-transport">Anbindung</label>
        <select id="mcp-transport" v-model="form.transport">
          <option v-for="(label, t) in TRANSPORT_LABEL" :key="t" :value="t">{{ label }}</option>
        </select>

        <label for="mcp-name">Name</label>
        <input
          id="mcp-name"
          v-model="form.name"
          type="text"
          autocomplete="off"
          placeholder="z. B. dateisystem"
          :aria-invalid="!!errors.name"
          aria-describedby="mcp-name-hint"
        />
        <small id="mcp-name-hint" :class="errors.name ? 'field-error' : 'muted'">
          {{ errors.name ?? 'Kleinbuchstaben, Ziffern, Bindestrich; Werkzeuge heißen dann mcp_<name>_<werkzeug>.' }}
        </small>
      </template>
      <p v-else class="muted">
        {{ TRANSPORT_LABEL[server.transport as McpTransport] ?? server.transport }}: <strong>{{ server.name }}</strong>
      </p>

      <template v-if="form.transport === 'stdio'">
        <label for="mcp-command">Befehl</label>
        <input
          id="mcp-command"
          v-model="form.command"
          type="text"
          autocomplete="off"
          placeholder="z. B. uvx"
          :aria-invalid="!!errors.command"
          aria-describedby="mcp-command-hint"
        />
        <small id="mcp-command-hint" :class="errors.command ? 'field-error' : 'muted'">
          {{ errors.command ?? 'Wird auf dem Hermann-Server ausgeführt – nur vertrauenswürdige Programme eintragen.' }}
        </small>

        <label for="mcp-args">Argumente <span class="muted">(eins pro Zeile)</span></label>
        <textarea id="mcp-args" v-model="form.args" rows="3" placeholder="mcp-server-fetch"></textarea>

        <label for="mcp-env">
          Umgebungsvariablen <span class="muted">(NAME=Wert pro Zeile{{ server ? '; leer lassen = unverändert' : '' }})</span>
        </label>
        <textarea
          id="mcp-env"
          v-model="form.env"
          rows="3"
          autocomplete="off"
          :aria-invalid="!!errors.env"
          aria-describedby="mcp-env-hint"
        ></textarea>
        <small id="mcp-env-hint" :class="errors.env ? 'field-error' : 'muted'">
          {{
            errors.env ??
            (server?.env_keys.length ? `Gespeichert: ${server.env_keys.join(', ')}. ` : '') +
              'Werte werden verschlüsselt gespeichert und nie wieder angezeigt.'
          }}
        </small>
      </template>

      <template v-else>
        <label for="mcp-url">Adresse</label>
        <input
          id="mcp-url"
          v-model="form.url"
          type="url"
          autocomplete="off"
          placeholder="https://example.org/mcp"
          :aria-invalid="!!errors.url"
          aria-describedby="mcp-url-hint"
        />
        <small id="mcp-url-hint" :class="errors.url ? 'field-error' : 'muted'">
          {{ errors.url ?? 'Streamable-HTTP-Endpunkt des Servers.' }}
        </small>

        <label for="mcp-token">
          Bearer-Token <span class="muted">(optional{{ server ? ', leer lassen = unverändert' : '' }})</span>
        </label>
        <input id="mcp-token" v-model="form.token" type="password" autocomplete="new-password" aria-describedby="mcp-token-hint" />
        <small id="mcp-token-hint" class="muted">Wird verschlüsselt gespeichert und nie wieder angezeigt.</small>
      </template>

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button type="button" @click="emit('close')">Abbrechen</button>
        <button type="submit" class="primary" :disabled="busy">{{ busy ? 'Speichere und prüfe…' : 'Speichern' }}</button>
      </div>
    </form>
  </dialog>
</template>
