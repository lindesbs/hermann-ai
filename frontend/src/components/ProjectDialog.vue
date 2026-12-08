<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, type ConnectionInfo, type Project, type ProjectInput, type ProjectPatch, type RepoInfo } from '../services/api'
import { filterRepos, validateProject } from '../services/projects'

/** `project` = null → add, otherwise edit (PATCH with the changed fields only). */
const props = defineProps<{ open: boolean; project: Project | null; busy?: boolean; error?: string }>()
const emit = defineEmits<{ create: [input: ProjectInput]; update: [patch: ProjectPatch]; close: [] }>()

const dialog = ref<HTMLDialogElement>()
const form = reactive({ name: '', description: '', local_path: '', connection: '', repo: '', index_docs: true })
const submitted = ref(false)
const errors = computed(() => (submitted.value ? validateProject(form) : {}))

const connections = ref<ConnectionInfo[]>([])
const connError = ref('')
const repos = ref<RepoInfo[]>([])
const repoFilter = ref('')
const repoError = ref('')
const loadingRepos = ref(false)
const shownRepos = computed(() => {
  const list = filterRepos(repos.value, repoFilter.value)
  // Keep the current choice selectable even when filtered out or not (yet) loaded.
  return form.repo && !list.some((r) => r.full_name === form.repo)
    ? [{ full_name: form.repo, description: null } as RepoInfo, ...list]
    : list
})

async function loadConnections() {
  connError.value = ''
  try {
    connections.value = (await api.listConnections()).filter((c) => c.type === 'github' || c.type === 'forgejo')
  } catch (e) {
    connError.value = `Verbindungen konnten nicht geladen werden: ${e instanceof Error ? e.message : String(e)}`
  }
}

let seq = 0
watch(
  () => form.connection,
  async (name) => {
    const mine = ++seq
    repos.value = []
    repoError.value = ''
    if (!name) return
    loadingRepos.value = true
    try {
      const list = await api.listRepos(name)
      if (mine === seq) repos.value = list
    } catch (e) {
      if (mine === seq) repoError.value = `Repositories konnten nicht geladen werden: ${e instanceof Error ? e.message : String(e)}`
    } finally {
      if (mine === seq) loadingRepos.value = false
    }
  },
)

function onConnectionChange() {
  form.repo = ''
  repoFilter.value = ''
}

/** Suggest name/description from the chosen repo if still empty. */
function onRepoChange() {
  const r = repos.value.find((x) => x.full_name === form.repo)
  if (!r) return
  if (!form.name.trim()) form.name = r.full_name.split('/').pop() ?? ''
  if (!form.description.trim() && r.description) form.description = r.description
}

watch(
  () => props.open,
  (open) => {
    if (!dialog.value) return
    if (open && !dialog.value.open) {
      const p = props.project
      Object.assign(form, {
        name: p?.name ?? '',
        description: p?.description ?? '',
        local_path: p?.local_path ?? '',
        connection: p?.connection ?? '',
        repo: p?.repo ?? '',
        index_docs: true,
      })
      repoFilter.value = ''
      submitted.value = false
      void loadConnections()
      dialog.value.showModal()
    } else if (!open && dialog.value.open) dialog.value.close()
  },
  { flush: 'post' },
)

function submit() {
  submitted.value = true
  if (Object.keys(validateProject(form)).length) return
  const v = {
    name: form.name.trim(),
    description: form.description.trim(),
    local_path: form.local_path.trim(),
    connection: form.connection,
    repo: form.connection ? form.repo.trim() : '',
  }
  const p = props.project
  if (p) {
    const patch: ProjectPatch = {}
    if (v.name !== p.name) patch.name = v.name
    for (const k of ['description', 'local_path', 'connection', 'repo'] as const) {
      if (v[k] !== (p[k] ?? '')) patch[k] = v[k] || null
    }
    emit('update', patch)
    return
  }
  const input: ProjectInput = { name: v.name, index_docs: form.index_docs }
  for (const k of ['description', 'local_path', 'connection', 'repo'] as const) if (v[k]) input[k] = v[k]
  emit('create', input)
}
</script>

<template>
  <dialog ref="dialog" class="token-dialog memory-dialog" aria-labelledby="project-dialog-title" @close="emit('close')">
    <form novalidate @submit.prevent="submit">
      <h2 id="project-dialog-title">{{ project ? 'Projekt bearbeiten' : 'Projekt hinzufügen' }}</h2>

      <label for="prj-name">Name</label>
      <input
        id="prj-name"
        v-model="form.name"
        type="text"
        autocomplete="off"
        placeholder="z. B. hermann-ai"
        :aria-invalid="!!errors.name"
        :aria-describedby="errors.name ? 'prj-name-err' : undefined"
      />
      <small v-if="errors.name" id="prj-name-err" class="field-error">{{ errors.name }}</small>

      <label for="prj-desc">Beschreibung <span class="muted">(optional)</span></label>
      <textarea id="prj-desc" v-model="form.description" rows="2" />

      <label for="prj-path">Lokaler Pfad <span class="muted">(absolut, Git-Repository; optional mit Remote)</span></label>
      <input
        id="prj-path"
        v-model="form.local_path"
        type="text"
        autocomplete="off"
        placeholder="/home/stefan/PythonProject/hermann-ai"
        :aria-invalid="!!errors.local_path"
        :aria-describedby="errors.local_path ? 'prj-path-err' : undefined"
      />
      <small v-if="errors.local_path" id="prj-path-err" class="field-error">{{ errors.local_path }}</small>

      <label for="prj-conn">Remote-Verbindung <span class="muted">(GitHub/Forgejo, optional)</span></label>
      <select id="prj-conn" v-model="form.connection" aria-describedby="prj-conn-hint" @change="onConnectionChange">
        <option value="">– kein Remote –</option>
        <option v-for="c in connections" :key="c.name" :value="c.name">{{ c.name }} ({{ c.type }}, {{ c.base_url }})</option>
      </select>
      <small id="prj-conn-hint" :class="connError ? 'field-error' : 'muted'">
        {{
          connError ||
          (connections.length
            ? 'Hermann liest Issues, PRs, Releases und CI-Status nur.'
            : 'Keine GitHub-/Forgejo-Verbindung eingerichtet – anlegen unter Einstellungen → Verbindungen.')
        }}
      </small>

      <template v-if="form.connection">
        <label for="prj-repo-filter">Repository</label>
        <input
          id="prj-repo-filter"
          v-model="repoFilter"
          type="search"
          autocomplete="off"
          placeholder="Repositories filtern…"
          aria-controls="prj-repo"
        />
        <label for="prj-repo" class="sr-only">Repository auswählen</label>
        <select
          id="prj-repo"
          v-model="form.repo"
          size="6"
          :aria-invalid="!!errors.repo"
          aria-describedby="prj-repo-hint"
          @change="onRepoChange"
        >
          <option v-for="r in shownRepos" :key="r.full_name" :value="r.full_name">
            {{ r.full_name }}{{ r.private ? ' 🔒' : '' }}{{ r.archived ? ' (archiviert)' : '' }}
          </option>
        </select>
        <small id="prj-repo-hint" :class="errors.repo || repoError ? 'field-error' : 'muted'" role="status">
          {{
            errors.repo ||
            repoError ||
            (loadingRepos ? 'Lade Repositories…' : `${shownRepos.length} von ${repos.length} Repositories`)
          }}
        </small>
      </template>

      <label v-if="!project" class="check">
        <input v-model="form.index_docs" type="checkbox" /> Dokumentation in Wissensbasis aufnehmen
      </label>

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button type="button" @click="emit('close')">Abbrechen</button>
        <button type="submit" class="primary" :disabled="busy">{{ busy ? 'Speichere…' : 'Speichern' }}</button>
      </div>
    </form>
  </dialog>
</template>
