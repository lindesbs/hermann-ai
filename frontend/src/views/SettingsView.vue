<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import ConnectionCard from '../components/ConnectionCard.vue'
import ConnectionDialog from '../components/ConnectionDialog.vue'
import McpServers from '../components/McpServers.vue'
import NotificationChannels from '../components/NotificationChannels.vue'
import VoiceSettings from '../components/VoiceSettings.vue'
import {
  api,
  ApiError,
  type ConnectionInfo,
  type ConnectionInput,
  type ConnectionPatch,
  type ToolPermission,
  type ToolPermissionMode,
} from '../services/api'
import { PERMISSION_LABEL } from '../services/automation'
import { tokenRequired } from '../stores/auth'

const connections = ref<ConnectionInfo[]>([])
const loaded = ref(false)
const error = ref('')
/** Last check result per name from POST/PATCH/test (GET has no `check_error`). */
const checkErrors = reactive<Record<string, string | null>>({})
const testing = ref<string | null>(null)

const dialogOpen = ref(false)
const editing = ref<ConnectionInfo | null>(null)
const saving = ref(false)
const dialogError = ref('')

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))

async function load() {
  if (tokenRequired.value) return
  try {
    connections.value = await api.listConnections()
    loaded.value = true
    error.value = ''
  } catch (e) {
    error.value = `Verbindungen konnten nicht geladen werden: ${msg(e)}`
  }
}
void load()
watch(tokenRequired, (required) => {
  if (!required) {
    void load()
    void loadPermissions()
  }
})

// ---- Automatische Aktionen (tool permissions) ----
const permissions = ref<ToolPermission[]>([])
const permLoaded = ref(false)
const permError = ref('')
const permSaving = ref<string | null>(null)

async function loadPermissions() {
  if (tokenRequired.value) return
  try {
    permissions.value = await api.toolPermissions()
    permLoaded.value = true
    permError.value = ''
  } catch (e) {
    permError.value = `Tool-Berechtigungen konnten nicht geladen werden: ${msg(e)}`
  }
}
/** The select only mirrors server state: undo the change, the PUT response sets the new mode. */
async function setPermission(p: ToolPermission, e: Event) {
  const select = e.target as HTMLSelectElement
  const mode = select.value as ToolPermissionMode
  select.value = p.mode
  if (mode === 'auto' && !confirm(`„${p.tool}“ in Workflows ohne Rückfrage ausführen?`)) return
  permSaving.value = p.tool
  try {
    const saved = await api.setToolPermission(p.tool, mode)
    permissions.value = permissions.value.map((x) => (x.tool === saved.tool ? saved : x))
    permError.value = ''
  } catch (e) {
    permError.value = `Speichern fehlgeschlagen: ${msg(e)}`
  } finally {
    permSaving.value = null
  }
}
void loadPermissions()

function remember(c: ConnectionInfo) {
  checkErrors[c.name] = c.check_error ?? null
}

// ---- Actions ----
async function test(c: ConnectionInfo) {
  testing.value = c.name
  try {
    remember(await api.testConnection(c.name))
    await load()
  } catch (e) {
    error.value = `Prüfung konnte nicht gestartet werden: ${msg(e)}`
  } finally {
    testing.value = null
  }
}

async function remove(c: ConnectionInfo) {
  if (!confirm(`Verbindung „${c.name}“ entfernen?\n\nDas gespeicherte Passwort/Token wird gelöscht.`)) return
  try {
    await api.deleteConnection(c.name)
    delete checkErrors[c.name]
    await load()
  } catch (e) {
    // 409 names the projects/sources still using it.
    error.value = e instanceof ApiError && e.status === 409 ? e.detail : `Entfernen fehlgeschlagen: ${msg(e)}`
  }
}

function openCreate() {
  editing.value = null
  dialogError.value = ''
  dialogOpen.value = true
}
function openEdit(c: ConnectionInfo) {
  editing.value = c
  dialogError.value = ''
  dialogOpen.value = true
}
async function persist(action: () => Promise<ConnectionInfo>) {
  saving.value = true
  dialogError.value = ''
  try {
    remember(await action()) // a failed check still saves; the card shows check_error
    dialogOpen.value = false
    await load()
  } catch (e) {
    dialogError.value =
      e instanceof ApiError && (e.status === 422 || e.status === 409) ? e.detail : `Speichern fehlgeschlagen: ${msg(e)}`
  } finally {
    saving.value = false
  }
}
const create = (input: ConnectionInput) => persist(() => api.createConnection(input))
function update(patch: ConnectionPatch) {
  if (Object.keys(patch).length) void persist(() => api.updateConnection(editing.value!.name, patch))
  else dialogOpen.value = false // nothing changed
}
</script>

<template>
  <main class="memory-view settings-view">
    <div class="memory-head">
      <h2>Einstellungen</h2>
    </div>

    <section aria-labelledby="connections-title">
      <div class="memory-head">
        <h3 id="connections-title">Verbindungen</h3>
        <div class="memory-tools">
          <button type="button" class="primary" @click="openCreate">+ Verbindung hinzufügen</button>
        </div>
      </div>

      <p v-if="error" class="error" role="alert">{{ error }}</p>

      <p v-if="!loaded && !error" class="muted" role="status">Lade…</p>
      <div v-else-if="loaded && connections.length === 0" class="memory-empty">
        <p>Noch keine Verbindungen.</p>
        <p class="muted">
          Verbindungen geben Hermann lesenden Zugriff auf externe Dienste: <strong>Nextcloud</strong> für Kalender, Aufgaben,
          Kontakte und Dateien (Wissensquellen), <strong>GitHub</strong> bzw. <strong>Forgejo</strong> für Projekte (Issues,
          PRs, Releases, CI-Status). Passwörter und Tokens werden nur gespeichert und nie wieder angezeigt.
        </p>
      </div>
      <div v-else class="memory-list">
        <ConnectionCard
          v-for="c in connections"
          :key="c.name"
          :connection="c"
          :check-error="checkErrors[c.name]"
          :testing="testing === c.name"
          @test="test(c)"
          @edit="openEdit(c)"
          @delete="remove(c)"
        />
      </div>
    </section>

    <section aria-labelledby="permissions-title">
      <div class="memory-head">
        <h3 id="permissions-title">Automatische Aktionen</h3>
      </div>
      <p class="warn-box" role="note">
        <strong>Achtung:</strong> Mit „In Workflows automatisch“ führt Hermann das Tool in geplanten Workflows
        <strong>ohne Rückfrage</strong> aus (z. B. Aufgaben anlegen). Jede Ausführung wird protokolliert. Im Chat wird
        weiterhin immer nachgefragt. Nur für Aktionen wählen, deren Ergebnis du jederzeit selbst korrigieren kannst.
      </p>
      <p v-if="permError" class="error" role="alert">{{ permError }}</p>
      <p v-if="!permLoaded && !permError" class="muted" role="status">Lade…</p>
      <p v-else-if="permLoaded && permissions.length === 0" class="muted">Keine freigabepflichtigen Tools.</p>
      <ul v-else class="permission-list">
        <li v-for="p in permissions" :key="p.tool">
          <label :for="`perm-${p.tool}`">
            <code>{{ p.tool }}</code>
            <small class="muted">{{ p.description }}</small>
          </label>
          <select
            :id="`perm-${p.tool}`"
            :value="p.mode"
            :disabled="permSaving === p.tool"
            :class="{ 'warn-text': p.mode === 'auto' }"
            @change="setPermission(p, $event)"
          >
            <option v-for="(label, mode) in PERMISSION_LABEL" :key="mode" :value="mode">{{ label }}</option>
          </select>
        </li>
      </ul>
    </section>

    <section aria-labelledby="mcp-title">
      <div class="memory-head">
        <h3 id="mcp-title">MCP-Server</h3>
      </div>
      <McpServers />
    </section>

    <section aria-labelledby="notifications-title">
      <div class="memory-head">
        <h3 id="notifications-title">Benachrichtigungen</h3>
      </div>
      <NotificationChannels />
    </section>

    <section aria-labelledby="voice-title">
      <div class="memory-head">
        <h3 id="voice-title">Sprache</h3>
      </div>
      <VoiceSettings />
    </section>

    <ConnectionDialog
      :open="dialogOpen"
      :connection="editing"
      :busy="saving"
      :error="dialogError"
      @create="create"
      @update="update"
      @close="dialogOpen = false"
    />
  </main>
</template>
