<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import MemoryCard from '../components/MemoryCard.vue'
import MemoryDialog from '../components/MemoryDialog.vue'
import {
  api,
  ApiError,
  type CategoryCount,
  type ExportFormat,
  type Memory,
  type MemoryCategory,
  type MemoryInput,
} from '../services/api'
import { groupByCategory, orderedCounts } from '../services/memory'
import { tokenRequired } from '../stores/auth'

const route = useRoute()
const router = useRouter()

const memories = ref<Memory[]>([])
const counts = ref<CategoryCount[]>(orderedCounts([]))
const loading = ref(false)
const error = ref('')

const category = ref<MemoryCategory | ''>('')
const tag = ref('')
const search = ref('') // input value
const q = ref('') // debounced search actually sent

const detail = ref<Memory | null>(null)
const detailError = ref('')

const dialogOpen = ref(false)
const editing = ref<Memory | null>(null)
const saving = ref(false)
const dialogError = ref('')

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))
const total = computed(() => counts.value.reduce((n, c) => n + c.count, 0))
const searching = computed(() => q.value !== '')
const filtered = computed(() => searching.value || category.value !== '' || tag.value !== '')
const groups = computed(() =>
  groupByCategory(memories.value).filter((g) => !category.value || g.category === category.value),
)
const emptyCategories = computed(() => groups.value.filter((g) => g.items.length === 0).map((g) => g.category))

// ---- Loading ----
let seq = 0
async function load() {
  if (tokenRequired.value) return
  const mine = ++seq
  loading.value = true
  error.value = ''
  try {
    const [list, cats] = await Promise.all([
      api.listMemories({ category: category.value, tag: tag.value, q: q.value }),
      api.memoryCategories(),
    ])
    if (mine !== seq) return // a newer filter request is underway
    memories.value = list
    counts.value = orderedCounts(cats)
  } catch (e) {
    if (mine === seq) error.value = `Gedächtnis konnte nicht geladen werden: ${msg(e)}`
  } finally {
    if (mine === seq) loading.value = false
  }
}
watch([category, tag, q], load, { immediate: true })
watch(tokenRequired, (required) => {
  if (!required) {
    void load()
    void loadDetail(route.params.id as string | undefined)
  }
})

let timer: ReturnType<typeof setTimeout> | undefined
watch(search, (v) => {
  clearTimeout(timer)
  timer = setTimeout(() => (q.value = v.trim()), 300)
})
onBeforeUnmount(() => clearTimeout(timer))

// ---- Detail (/gedaechtnis/:id, e.g. from the "Gemerkt" note in the chat) ----
async function loadDetail(id: string | undefined) {
  detail.value = null
  detailError.value = ''
  if (!id || tokenRequired.value) return
  try {
    const m = await api.getMemory(id)
    if (route.params.id === id) detail.value = m
  } catch (e) {
    detailError.value =
      e instanceof ApiError && e.status === 404 ? 'Diese Erinnerung gibt es nicht mehr.' : `Fehler: ${msg(e)}`
  }
}
watch(() => route.params.id as string | undefined, loadDetail, { immediate: true })

// ---- Filters ----
function toggleCategory(c: MemoryCategory | '') {
  category.value = category.value === c ? '' : c
}
function toggleTag(t: string) {
  tag.value = tag.value === t ? '' : t
}

// ---- Create / edit / delete ----
function openCreate() {
  editing.value = null
  dialogError.value = ''
  dialogOpen.value = true
}
function openEdit(m: Memory) {
  editing.value = m
  dialogError.value = ''
  dialogOpen.value = true
}
async function save(input: MemoryInput) {
  saving.value = true
  dialogError.value = ''
  try {
    const saved = editing.value ? await api.updateMemory(editing.value.id, input) : await api.createMemory(input)
    if (detail.value?.id === saved.id) detail.value = saved
    dialogOpen.value = false
    await load()
  } catch (e) {
    dialogError.value =
      e instanceof ApiError && e.status === 422 ? `Ungültige Eingabe: ${e.detail}` : `Speichern fehlgeschlagen: ${msg(e)}`
  } finally {
    saving.value = false
  }
}
async function remove(m: Memory) {
  if (!confirm(`Erinnerung „${m.title}“ endgültig löschen?`)) return
  try {
    await api.deleteMemory(m.id)
    if (detail.value?.id === m.id) await router.push('/gedaechtnis')
    await load()
  } catch (e) {
    error.value = `Löschen fehlgeschlagen: ${msg(e)}`
  }
}

// ---- Export ----
async function download(format: ExportFormat) {
  try {
    const blob = await api.exportMemories(format)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `hermann-gedaechtnis-${new Date().toISOString().slice(0, 10)}.${format}`
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) {
    error.value = `Export fehlgeschlagen: ${msg(e)}`
  }
}
</script>

<template>
  <main class="memory-view">
    <div class="memory-head">
      <h2>Gedächtnis</h2>
      <div class="memory-tools">
        <button type="button" class="primary" @click="openCreate">+ Neue Erinnerung</button>
        <button type="button" :disabled="total === 0" @click="download('md')">Export Markdown</button>
        <button type="button" :disabled="total === 0" @click="download('json')">Export JSON</button>
      </div>
    </div>

    <section v-if="detail || detailError" class="memory-detail" aria-label="Ausgewählte Erinnerung">
      <p v-if="detailError" class="error" role="alert">{{ detailError }}</p>
      <MemoryCard
        v-if="detail"
        :memory="detail"
        show-category
        highlight
        :active-tag="tag"
        @edit="openEdit(detail)"
        @delete="remove(detail)"
        @tag="toggleTag"
      />
      <RouterLink to="/gedaechtnis" class="muted">Auswahl schließen</RouterLink>
    </section>

    <div class="memory-filters">
      <label for="mem-search" class="sr-only">Gedächtnis durchsuchen</label>
      <input id="mem-search" v-model="search" type="search" placeholder="Suchen (auch nach Bedeutung)…" />
      <div class="chips" role="group" aria-label="Nach Kategorie filtern">
        <button type="button" class="chip" :aria-pressed="category === ''" @click="toggleCategory('')">
          Alle <span class="count">{{ total }}</span>
        </button>
        <button
          v-for="c in counts"
          :key="c.id"
          type="button"
          class="chip"
          :class="{ empty: c.count === 0 }"
          :aria-pressed="category === c.id"
          @click="toggleCategory(c.id)"
        >
          {{ c.id }} <span class="count">{{ c.count }}</span>
        </button>
      </div>
      <p v-if="tag" class="active-tag">
        Tag: <strong>#{{ tag }}</strong>
        <button type="button" class="icon" :aria-label="`Tag-Filter ${tag} entfernen`" @click="tag = ''">✕</button>
      </p>
    </div>

    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="loading && memories.length === 0" class="muted" role="status">Lade…</p>

    <div v-else-if="total === 0 && !filtered" class="memory-empty">
      <p>Hermann hat sich noch nichts gemerkt.</p>
      <p class="muted">
        Im Gespräch merkt sich Hermann selbstständig Wichtiges – Personen, Projekte, Vorlieben, Entscheidungen. Du
        kannst auch direkt sagen: <em>„Merk dir, dass ich Kaffee schwarz trinke.“</em> Oder lege hier eine
        Erinnerung von Hand an.
      </p>
    </div>

    <!-- Search: one flat list in relevance order; grouping would hide the ranking. -->
    <section v-else-if="searching" aria-live="polite">
      <h3 class="group-title">
        {{ memories.length }} Treffer für „{{ q }}“
      </h3>
      <p v-if="memories.length === 0" class="muted">Nichts gefunden.</p>
      <div class="memory-list">
        <MemoryCard
          v-for="m in memories"
          :key="m.id"
          :memory="m"
          show-category
          :active-tag="tag"
          @edit="openEdit(m)"
          @delete="remove(m)"
          @tag="toggleTag"
        />
      </div>
    </section>

    <template v-else>
      <p v-if="filtered && memories.length === 0" class="muted">Keine Erinnerungen für diesen Filter.</p>
      <template v-for="g in groups" :key="g.category">
        <section v-if="g.items.length" class="memory-group" :aria-labelledby="`grp-${g.category}`">
          <h3 :id="`grp-${g.category}`" class="group-title">
            {{ g.category }} <span class="count">{{ g.items.length }}</span>
          </h3>
          <div class="memory-list">
            <MemoryCard
              v-for="m in g.items"
              :key="m.id"
              :memory="m"
              :active-tag="tag"
              @edit="openEdit(m)"
              @delete="remove(m)"
              @tag="toggleTag"
            />
          </div>
        </section>
      </template>
      <p v-if="!filtered && emptyCategories.length" class="muted empty-groups">
        Noch leer: {{ emptyCategories.join(', ') }}
      </p>
    </template>

    <MemoryDialog
      :open="dialogOpen"
      :memory="editing"
      :default-category="category"
      :busy="saving"
      :error="dialogError"
      @save="save"
      @close="dialogOpen = false"
    />
  </main>
</template>
