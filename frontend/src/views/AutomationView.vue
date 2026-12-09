<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import WorkflowCard from '../components/WorkflowCard.vue'
import WorkflowDialog from '../components/WorkflowDialog.vue'
import { api, ApiError, type Workflow, type WorkflowInput, type WorkflowKind, type WorkflowPatch } from '../services/api'
import { isRunActive, POLL_MS, replaceById, shouldPollWorkflows } from '../services/automation'
import { tokenRequired } from '../stores/auth'

const workflows = ref<Workflow[]>([])
const kinds = ref<WorkflowKind[]>([])
const loaded = ref(false)
const error = ref('')
const busy = ref<string | null>(null)

const dialogOpen = ref(false)
const editing = ref<Workflow | null>(null)
const saving = ref(false)
const dialogError = ref('')

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))
const kindLabel = (k: string) => kinds.value.find((x) => x.kind === k)?.label ?? k

// ---- Loading + polling the latest run every 3 s while one is queued/running ----
let timer: ReturnType<typeof setTimeout> | undefined
let alive = true
function schedule() {
  clearTimeout(timer)
  if (alive && shouldPollWorkflows(workflows.value)) timer = setTimeout(poll, POLL_MS)
}
async function load() {
  clearTimeout(timer)
  if (tokenRequired.value) return
  try {
    const [list, k] = await Promise.all([api.listWorkflows(), kinds.value.length ? kinds.value : api.workflowKinds()])
    workflows.value = list
    kinds.value = k
    loaded.value = true
    error.value = ''
  } catch (e) {
    error.value = `Workflows konnten nicht geladen werden: ${msg(e)}`
  }
  schedule()
}
/** Refresh only the active runs (`/runs?limit=1`); once all finished, reload the list for next_run_at etc. */
async function poll() {
  const active = workflows.value.filter((w) => isRunActive(w.last_run?.status))
  try {
    await Promise.all(
      active.map(async (w) => {
        const [run] = await api.workflowRuns(w.id, 1)
        if (run) workflows.value = replaceById(workflows.value, { ...w, last_run: run })
      }),
    )
  } catch {
    /* next tick retries */
  }
  if (shouldPollWorkflows(workflows.value)) schedule()
  else await load()
}
void load()
watch(tokenRequired, (required) => {
  if (!required) void load()
})
onBeforeUnmount(() => {
  alive = false
  clearTimeout(timer)
})

// ---- Actions ----
async function act(w: Workflow, action: () => Promise<void>, failText: string): Promise<boolean> {
  busy.value = w.id
  try {
    await action()
    error.value = ''
    return true
  } catch (e) {
    // 409 (läuft schon), 422 and 503 (Redis fehlt) carry a readable German detail.
    error.value = e instanceof ApiError && [409, 422, 503].includes(e.status) ? e.detail : `${failText}: ${msg(e)}`
    return false
  } finally {
    busy.value = null
  }
}

const toggle = (w: Workflow, enabled: boolean) =>
  act(
    w,
    async () => {
      workflows.value = replaceById(workflows.value, await api.updateWorkflow(w.id, { enabled }))
    },
    'Umschalten fehlgeschlagen',
  )

const run = (w: Workflow) =>
  act(
    w,
    async () => {
      const r = await api.runWorkflow(w.id)
      workflows.value = replaceById(workflows.value, { ...w, last_run: r })
      schedule()
    },
    'Start fehlgeschlagen',
  )

async function remove(w: Workflow) {
  if (!confirm(`Workflow „${w.name}“ entfernen?\n\nDer Verlauf seiner Läufe wird mitgelöscht.`)) return
  await act(
    w,
    async () => {
      await api.deleteWorkflow(w.id)
      await load()
    },
    'Entfernen fehlgeschlagen',
  )
}

function openCreate() {
  editing.value = null
  dialogError.value = ''
  dialogOpen.value = true
}
function openEdit(w: Workflow) {
  editing.value = w
  dialogError.value = ''
  dialogOpen.value = true
}
async function persist(action: () => Promise<unknown>) {
  saving.value = true
  dialogError.value = ''
  try {
    await action()
    dialogOpen.value = false
    await load()
  } catch (e) {
    dialogError.value =
      e instanceof ApiError && (e.status === 422 || e.status === 409) ? e.detail : `Speichern fehlgeschlagen: ${msg(e)}`
  } finally {
    saving.value = false
  }
}
const create = (input: WorkflowInput) => persist(() => api.createWorkflow(input))
function update(patch: WorkflowPatch) {
  if (Object.keys(patch).length) void persist(() => api.updateWorkflow(editing.value!.id, patch))
  else dialogOpen.value = false // nothing changed
}
</script>

<template>
  <main class="memory-view automation-view">
    <div class="memory-head">
      <h2>Automatisierung</h2>
      <div class="memory-tools">
        <button type="button" class="primary" :disabled="!kinds.length" @click="openCreate">+ Workflow anlegen</button>
      </div>
    </div>

    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <p v-if="!loaded && !error" class="muted" role="status">Lade…</p>
    <div v-else-if="loaded && workflows.length === 0" class="memory-empty">
      <p>Noch keine Workflows.</p>
      <p class="muted">
        Workflows laufen nach Zeitplan im Hintergrund – z. B. eine tägliche Kalenderübersicht oder ein wöchentlicher
        Projektbericht – und melden Ergebnisse über die Glocke oben. Schreibende Aktionen brauchen weiterhin eine Freigabe,
        außer du erlaubst sie unter Einstellungen → Automatische Aktionen.
      </p>
    </div>
    <div v-else class="memory-list">
      <WorkflowCard
        v-for="w in workflows"
        :key="w.id"
        :workflow="w"
        :kind-label="kindLabel(w.kind)"
        :busy="busy === w.id"
        @toggle="toggle(w, $event)"
        @run="run(w)"
        @edit="openEdit(w)"
        @delete="remove(w)"
      />
    </div>

    <WorkflowDialog
      :open="dialogOpen"
      :workflow="editing"
      :kinds="kinds"
      :busy="saving"
      :error="dialogError"
      @create="create"
      @update="update"
      @close="dialogOpen = false"
    />
  </main>
</template>
