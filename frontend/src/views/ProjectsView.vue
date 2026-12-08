<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import ProjectCard from '../components/ProjectCard.vue'
import ProjectDialog from '../components/ProjectDialog.vue'
import { api, ApiError, type ProjectInput, type ProjectListItem, type ProjectPatch } from '../services/api'
import {
  FILTER_LABEL,
  filterProjects,
  POLL_MS,
  type ProjectFilter,
  type ProjectSort,
  shouldPollProjects,
  SORT_LABEL,
  sortProjects,
} from '../services/projects'
import { tokenRequired } from '../stores/auth'

const projects = ref<ProjectListItem[]>([])
const loaded = ref(false)
const error = ref('')
const filter = ref<ProjectFilter>('all')
const sort = ref<ProjectSort>('name')
const shown = computed(() => sortProjects(filterProjects(projects.value, filter.value), sort.value))
const counts = computed(
  () => Object.fromEntries(Object.keys(FILTER_LABEL).map((f) => [f, filterProjects(projects.value, f as ProjectFilter).length])),
)

const dialogOpen = ref(false)
const editing = ref<ProjectListItem | null>(null)
const saving = ref(false)
const dialogError = ref('')

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))

// ---- Loading + polling while a sync is queued/running ----
let timer: ReturnType<typeof setTimeout> | undefined
let alive = true
async function load() {
  clearTimeout(timer)
  if (tokenRequired.value) return
  try {
    projects.value = await api.listProjects()
    loaded.value = true
    error.value = ''
  } catch (e) {
    error.value = `Projekte konnten nicht geladen werden: ${msg(e)}`
  }
  clearTimeout(timer) // a concurrent load() may have scheduled one meanwhile
  if (alive && shouldPollProjects(projects.value)) timer = setTimeout(load, POLL_MS)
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
async function sync(p: ProjectListItem) {
  try {
    await api.syncProject(p.id)
    await load()
  } catch (e) {
    error.value = `Synchronisierung konnte nicht gestartet werden: ${msg(e)}`
  }
}

async function remove(p: ProjectListItem) {
  if (
    !confirm(
      `Projekt „${p.name}“ entfernen?\n\nGelöscht werden Verlauf, Spiegel-Klon und die zugehörige Wissensquelle. Lokale Dateien bleiben unberührt.`,
    )
  )
    return
  try {
    await api.deleteProject(p.id)
    await load()
  } catch (e) {
    error.value = `Entfernen fehlgeschlagen: ${msg(e)}`
  }
}

function openCreate() {
  editing.value = null
  dialogError.value = ''
  dialogOpen.value = true
}
function openEdit(p: ProjectListItem) {
  editing.value = p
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
const create = (input: ProjectInput) => persist(() => api.createProject(input))
function update(patch: ProjectPatch) {
  if (Object.keys(patch).length) void persist(() => api.updateProject(editing.value!.id, patch))
  else dialogOpen.value = false // nothing changed
}
</script>

<template>
  <main class="memory-view projects-view">
    <div class="memory-head">
      <h2>Projekte</h2>
      <div class="memory-tools">
        <button type="button" class="primary" @click="openCreate">+ Projekt hinzufügen</button>
      </div>
    </div>

    <div v-if="projects.length" class="memory-filters project-filters">
      <div class="chips" role="group" aria-label="Filter">
        <button
          v-for="(label, f) in FILTER_LABEL"
          :key="f"
          type="button"
          class="chip"
          :aria-pressed="filter === f"
          @click="filter = f"
        >
          {{ label }} <span class="count">{{ counts[f] }}</span>
        </button>
      </div>
      <label class="check">
        Sortierung
        <select v-model="sort">
          <option v-for="(label, s) in SORT_LABEL" :key="s" :value="s">{{ label }}</option>
        </select>
      </label>
    </div>

    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <p v-if="!loaded && !error" class="muted" role="status">Lade…</p>
    <div v-else-if="loaded && projects.length === 0" class="memory-empty">
      <p>Noch keine Projekte.</p>
      <p class="muted">
        Füge über <strong>„Projekt hinzufügen“</strong> ein Git-Repository hinzu – lokal (absoluter Pfad, z. B.
        <code>/home/stefan/PythonProject/hermann-ai</code>) und/oder auf GitHub bzw. Forgejo. Hermann liest Commits, Branches,
        Issues, PRs, CI-Status und Abhängigkeiten nur, ändert nichts und kann dir danach im Chat den Stand erklären.
      </p>
    </div>
    <p v-else-if="loaded && shown.length === 0" class="muted">Keine Projekte für den Filter „{{ FILTER_LABEL[filter] }}“.</p>
    <div v-else class="memory-list">
      <ProjectCard
        v-for="p in shown"
        :key="p.id"
        :project="p"
        @sync="sync(p)"
        @edit="openEdit(p)"
        @delete="remove(p)"
      />
    </div>

    <ProjectDialog
      :open="dialogOpen"
      :project="editing"
      :busy="saving"
      :error="dialogError"
      @create="create"
      @update="update"
      @close="dialogOpen = false"
    />
  </main>
</template>
