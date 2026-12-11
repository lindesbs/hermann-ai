<script setup lang="ts">
import { ref, watch } from 'vue'
import { api, ApiError, type McpServerInfo, type McpServerInput, type McpServerPatch } from '../services/api'
import { toggleAuto } from '../services/mcp'
import { tokenRequired } from '../stores/auth'
import McpServerCard from './McpServerCard.vue'
import McpServerDialog from './McpServerDialog.vue'

const servers = ref<McpServerInfo[]>([])
const loaded = ref(false)
const error = ref('')
const testing = ref<string | null>(null)
const savingTool = ref<string | null>(null)
const dialogOpen = ref(false)
const editing = ref<McpServerInfo | null>(null)
const saving = ref(false)
const dialogError = ref('')

const msg = (e: unknown) => (e instanceof ApiError ? e.detail : e instanceof Error ? e.message : String(e))

function replace(s: McpServerInfo) {
  const i = servers.value.findIndex((x) => x.name === s.name)
  if (i >= 0) servers.value[i] = s
  else servers.value = [...servers.value, s].sort((a, b) => a.name.localeCompare(b.name))
}

async function load() {
  if (tokenRequired.value) return
  try {
    servers.value = await api.listMcpServers()
    loaded.value = true
    error.value = ''
  } catch (e) {
    error.value = `MCP-Server konnten nicht geladen werden: ${msg(e)}`
  }
}
void load()
watch(tokenRequired, (required) => {
  if (!required) void load()
})

function openCreate() {
  editing.value = null
  dialogError.value = ''
  dialogOpen.value = true
}

function openEdit(s: McpServerInfo) {
  editing.value = s
  dialogError.value = ''
  dialogOpen.value = true
}

async function save(action: () => Promise<McpServerInfo>) {
  saving.value = true
  dialogError.value = ''
  try {
    replace(await action())
    dialogOpen.value = false
  } catch (e) {
    dialogError.value = msg(e)
  } finally {
    saving.value = false
  }
}
const create = (input: McpServerInput) => save(() => api.createMcpServer(input))
const update = (patch: McpServerPatch) => save(() => api.updateMcpServer(editing.value!.name, patch))

async function test(s: McpServerInfo) {
  testing.value = s.name
  error.value = ''
  try {
    replace(await api.testMcpServer(s.name))
  } catch (e) {
    error.value = msg(e)
  } finally {
    testing.value = null
  }
}

async function toggle(s: McpServerInfo, tool: string, on: boolean) {
  if (on && !confirm(`„${tool}“ von „${s.name}“ ohne Rückfrage ausführen?\n\nNur für rein lesende Werkzeuge wählen.`)) return
  savingTool.value = tool
  error.value = ''
  try {
    replace(await api.updateMcpServer(s.name, { auto_tools: toggleAuto(s, tool, on) }))
  } catch (e) {
    error.value = msg(e)
  } finally {
    savingTool.value = null
  }
}

async function remove(s: McpServerInfo) {
  if (!confirm(`MCP-Server „${s.name}“ entfernen?\n\nGespeicherte Variablen und Token werden gelöscht.`)) return
  error.value = ''
  try {
    await api.deleteMcpServer(s.name)
    servers.value = servers.value.filter((x) => x.name !== s.name)
  } catch (e) {
    error.value = msg(e)
  }
}
</script>

<template>
  <div class="memory-tools">
    <button type="button" class="primary" @click="openCreate">+ MCP-Server hinzufügen</button>
  </div>
  <p v-if="error" class="error" role="alert">{{ error }}</p>
  <p v-if="!loaded && !error" class="muted" role="status">Lade…</p>
  <div v-else-if="loaded && servers.length === 0" class="memory-empty">
    <p>Noch keine MCP-Server.</p>
    <p class="muted">
      Über das <strong>Model Context Protocol</strong> kann Hermann Werkzeuge externer Server nutzen (z. B. Dateisystem,
      Web-Abruf). Jeder Aufruf braucht deine Freigabe, außer du schaltest einzelne lesende Werkzeuge frei.
    </p>
  </div>
  <div v-else class="memory-list">
    <McpServerCard
      v-for="s in servers"
      :key="s.name"
      :server="s"
      :testing="testing === s.name"
      :saving-tool="savingTool"
      @test="test(s)"
      @edit="openEdit(s)"
      @delete="remove(s)"
      @toggle="(tool, on) => toggle(s, tool, on)"
    />
  </div>
  <McpServerDialog
    :open="dialogOpen"
    :server="editing"
    :busy="saving"
    :error="dialogError"
    @create="create"
    @update="update"
    @close="dialogOpen = false"
  />
</template>
