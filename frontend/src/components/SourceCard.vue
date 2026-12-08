<script setup lang="ts">
import { ref, watch } from 'vue'
import { api, type DataSource, type KnowledgeDocument } from '../services/api'
import { formatSize, STATUS_LABEL } from '../services/knowledge'
import { formatDate } from '../services/memory'

const props = defineProps<{ source: DataSource }>()
const emit = defineEmits<{
  reindex: [full: boolean]
  edit: []
  delete: []
  open: [doc: KnowledgeDocument]
}>()

const expanded = ref(false)
const onlyErrors = ref(false)
const docs = ref<KnowledgeDocument[]>([])
const loading = ref(false)
const error = ref('')

let seq = 0
async function loadDocs() {
  if (!expanded.value) return
  const mine = ++seq
  loading.value = true
  error.value = ''
  try {
    const list = await api.listDocuments(props.source.id, { errors: onlyErrors.value })
    if (mine === seq) docs.value = list
  } catch (e) {
    if (mine === seq) error.value = `Dokumente konnten nicht geladen werden: ${e instanceof Error ? e.message : String(e)}`
  } finally {
    if (mine === seq) loading.value = false
  }
}
// Reload after a finished indexing run as well.
watch([expanded, onlyErrors, () => props.source.last_indexed_at], loadDocs)

const busy = () => props.source.status === 'queued' || props.source.status === 'indexing'
</script>

<template>
  <article class="memory-card source-card" :class="{ disabled: !source.enabled }">
    <header>
      <h3>{{ source.name }}</h3>
      <span class="status" :class="source.status" role="status">{{ STATUS_LABEL[source.status] ?? source.status }}</span>
      <span v-if="!source.enabled" class="chip static">deaktiviert</span>
    </header>
    <p class="source-path muted">
      {{ source.kind === 'webdav' ? `Nextcloud (${source.connection})` : 'Lokal' }}: <code>{{ source.path }}</code>
    </p>
    <p class="source-stats">
      {{ source.document_count }} Dokumente · {{ source.chunk_count }} Abschnitte
      <template v-if="source.error_count"> · <span class="warn-text">{{ source.error_count }} mit Fehler</span></template>
      · zuletzt indexiert: {{ source.last_indexed_at ? formatDate(source.last_indexed_at) : 'noch nie' }}
    </p>
    <p v-if="source.last_error" class="error source-error">{{ source.last_error }}</p>
    <footer>
      <button type="button" class="link" :aria-expanded="expanded" @click="expanded = !expanded">
        {{ expanded ? '▾' : '▸' }} Dokumente
      </button>
      <span class="actions">
        <button type="button" :disabled="busy()" @click="emit('reindex', false)">Neu indexieren</button>
        <button
          type="button"
          :disabled="busy()"
          title="Alle Dokumente verwerfen und neu einlesen"
          @click="emit('reindex', true)"
        >
          Vollständig neu aufbauen
        </button>
        <button type="button" @click="emit('edit')">Bearbeiten</button>
        <button type="button" class="danger" @click="emit('delete')">Entfernen</button>
      </span>
    </footer>

    <section v-if="expanded" class="doc-list" :aria-label="`Dokumente in ${source.name}`">
      <label class="check"><input v-model="onlyErrors" type="checkbox" /> Nur Dokumente mit Fehler</label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-else-if="loading && docs.length === 0" class="muted" role="status">Lade…</p>
      <p v-else-if="docs.length === 0" class="muted">
        {{ onlyErrors ? 'Keine Dokumente mit Fehler.' : 'Noch keine Dokumente indexiert.' }}
      </p>
      <ul v-else>
        <li v-for="d in docs" :key="d.id">
          <button type="button" class="link" :title="d.path" @click="emit('open', d)">{{ d.title || d.path }}</button>
          <small class="muted">
            {{ d.path }} · {{ formatSize(d.size) }} · {{ d.chunk_count }} Abschnitte
            <template v-if="d.indexed_at"> · {{ formatDate(d.indexed_at) }}</template>
          </small>
          <small v-if="d.error" class="field-error">{{ d.error }}</small>
        </li>
      </ul>
    </section>
  </article>
</template>
