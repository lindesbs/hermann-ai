<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import SourceCard from '../components/SourceCard.vue'
import SourceDialog from '../components/SourceDialog.vue'
import {
  api,
  ApiError,
  type DataSource,
  type SearchHit,
  type SourceInput,
  type SourcePatch,
} from '../services/api'
import { openDocument, POLL_MS, shouldPoll, sourceLabel } from '../services/knowledge'
import { tokenRequired } from '../stores/auth'

const sources = ref<DataSource[]>([])
const loaded = ref(false)
const error = ref('')

const dialogOpen = ref(false)
const editing = ref<DataSource | null>(null)
const saving = ref(false)
const dialogError = ref('')

const query = ref('')
const hits = ref<SearchHit[] | null>(null) // null = no search yet
const searchedFor = ref('')
const searching = ref(false)

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))

// ---- Loading + polling while a job is queued/running ----
let timer: ReturnType<typeof setTimeout> | undefined
let alive = true
async function load() {
  clearTimeout(timer)
  if (tokenRequired.value) return
  try {
    sources.value = await api.listSources()
    loaded.value = true
    error.value = ''
  } catch (e) {
    error.value = `Quellen konnten nicht geladen werden: ${msg(e)}`
  }
  clearTimeout(timer) // a concurrent load() may have scheduled one meanwhile
  if (alive && shouldPoll(sources.value)) timer = setTimeout(load, POLL_MS)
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
async function reindex(s: DataSource, full: boolean) {
  if (full && !confirm(`Index von „${s.name}“ vollständig verwerfen und alle Dateien neu einlesen?`)) return
  try {
    await api.reindexSource(s.id, full)
    await load()
  } catch (e) {
    error.value = `Indexierung konnte nicht gestartet werden: ${msg(e)}`
  }
}

async function remove(s: DataSource) {
  if (
    !confirm(
      `Quelle „${s.name}“ entfernen?\n\nDer Suchindex dieser Quelle wird gelöscht. Die Originaldateien bleiben unverändert.`,
    )
  )
    return
  try {
    await api.deleteSource(s.id)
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
function openEdit(s: DataSource) {
  editing.value = s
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
    dialogError.value = e instanceof ApiError && e.status === 422 ? e.detail : `Speichern fehlgeschlagen: ${msg(e)}`
  } finally {
    saving.value = false
  }
}
const create = (input: SourceInput) => persist(() => api.createSource(input))
const update = (patch: SourcePatch) => persist(() => api.updateSource(editing.value!.id, patch))

async function open(documentId: string, page?: number | null) {
  try {
    await openDocument(documentId, page)
  } catch (e) {
    error.value =
      e instanceof ApiError && e.status === 404
        ? 'Das Dokument ist nicht mehr im Index.'
        : `Dokument konnte nicht geöffnet werden: ${msg(e)}`
  }
}

// ---- Search ----
async function search() {
  const q = query.value.trim()
  if (!q) {
    hits.value = null
    return
  }
  searching.value = true
  try {
    hits.value = await api.searchKnowledge({ query: q, limit: 10 })
    searchedFor.value = q
    error.value = ''
  } catch (e) {
    error.value = `Suche fehlgeschlagen: ${msg(e)}`
  } finally {
    searching.value = false
  }
}
</script>

<template>
  <main class="memory-view knowledge-view">
    <div class="memory-head">
      <h2>Wissen</h2>
      <div class="memory-tools">
        <button type="button" class="primary" @click="openCreate">+ Quelle hinzufügen</button>
      </div>
    </div>

    <form v-if="sources.length" class="memory-filters knowledge-search" role="search" @submit.prevent="search">
      <label for="kn-search" class="sr-only">Dokumente durchsuchen</label>
      <input id="kn-search" v-model="query" type="search" placeholder="In allen Dokumenten suchen…" />
      <button type="submit" class="primary" :disabled="searching">{{ searching ? 'Suche…' : 'Suchen' }}</button>
    </form>

    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <section v-if="hits" aria-live="polite" class="search-hits">
      <h3 class="group-title">
        {{ hits.length }} Treffer für „{{ searchedFor }}“
        <button type="button" class="icon" aria-label="Suchergebnisse schließen" @click="hits = null">✕</button>
      </h3>
      <p v-if="hits.length === 0" class="muted">Nichts gefunden.</p>
      <ol class="memory-list">
        <li v-for="h in hits" :key="h.chunk_id" class="memory-card hit">
          <header>
            <h3>
              <button type="button" class="link" @click="open(h.document_id, h.page)">{{ sourceLabel(h) }}</button>
            </h3>
            <span class="score" :title="`Relevanz ${h.score.toFixed(2)}`">{{ Math.round(h.score * 100) }} %</span>
          </header>
          <p class="content">{{ h.snippet }}</p>
          <small class="muted">{{ h.source_name }} · {{ h.path }}</small>
        </li>
      </ol>
    </section>

    <p v-if="!loaded && !error" class="muted" role="status">Lade…</p>
    <div v-else-if="loaded && sources.length === 0" class="memory-empty">
      <p>Noch keine Wissensquellen.</p>
      <p class="muted">
        Füge über <strong>„Quelle hinzufügen“</strong> einen Ordner hinzu – einen lokalen Ordner (absoluter Pfad, z. B.
        <code>/home/stefan/Dokumente</code>) oder einen Ordner in deiner Nextcloud. Hermann liest die Dateien nur, indexiert
        sie im Hintergrund und kann danach im Chat mit Quellenangaben daraus antworten.
      </p>
    </div>
    <div v-else class="memory-list">
      <SourceCard
        v-for="s in sources"
        :key="s.id"
        :source="s"
        @reindex="(full) => reindex(s, full)"
        @edit="openEdit(s)"
        @delete="remove(s)"
        @open="(d) => open(d.id)"
      />
    </div>

    <SourceDialog
      :open="dialogOpen"
      :source="editing"
      :busy="saving"
      :error="dialogError"
      @create="create"
      @update="update"
      @close="dialogOpen = false"
    />
  </main>
</template>
