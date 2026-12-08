<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError, type ProjectDetail, type ProjectSnapshotPoint } from '../services/api'
import { formatDate } from '../services/memory'
import {
  bars,
  CI_LABEL,
  chatQuestion,
  formatDay,
  historySeries,
  isSyncing,
  POLL_MS,
  relativeTime,
  SEVERITY_LABEL,
  sortOutdated,
  SYNC_LABEL,
} from '../services/projects'
import { tokenRequired } from '../stores/auth'

const route = useRoute()
const router = useRouter()
const project = ref<ProjectDetail | null>(null)
const snapshots = ref<ProjectSnapshotPoint[]>([])
const error = ref('')
const notFound = ref(false)
const tab = ref<'issue' | 'pr'>('issue')

const data = computed(() => project.value?.status?.data ?? null)
const git = computed(() => data.value?.git ?? null)
const remote = computed(() => data.value?.remote ?? null)
const stack = computed(() => data.value?.stack ?? null)
const deps = computed(() => data.value?.dependencies ?? null)
const outdated = computed(() => sortOutdated(deps.value?.outdated))
const items = computed(() => (remote.value?.items ?? []).filter((i) => i.kind === tab.value))
const itemCount = (kind: 'issue' | 'pr') => (remote.value?.items ?? []).filter((i) => i.kind === kind).length
const stackEmpty = computed(() => {
  const st = stack.value
  return !st || (!st.languages?.length && !st.composer && !st.pyproject && !st.symfony && !st.contao)
})
const composerRequire = computed(() => Object.entries(stack.value?.composer?.require ?? {}))

const CHART_W = 240
const CHART_H = 48
const charts = computed(() =>
  (
    [
      ['commits_30d', 'Commits (30 Tage)'],
      ['open_issues', 'Offene Issues'],
    ] as const
  ).map(([key, label]) => {
    const series = historySeries(snapshots.value, key)
    const values = series.map((p) => p.value)
    return { key, label, series, bars: bars(values, CHART_W, CHART_H), last: values.at(-1), max: Math.max(0, ...values) }
  }),
)

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))

// ---- Loading + polling while a sync is queued/running ----
let timer: ReturnType<typeof setTimeout> | undefined
let alive = true
let lastSynced: string | null | undefined
async function load() {
  clearTimeout(timer)
  const id = route.params.id as string | undefined
  if (tokenRequired.value || !id || route.name !== 'project') return
  try {
    const p = await api.getProject(id)
    if (route.params.id !== id) return // navigated away meanwhile
    project.value = p
    notFound.value = false
    error.value = ''
    if (p.last_synced_at !== lastSynced) {
      lastSynced = p.last_synced_at
      snapshots.value = await api.projectSnapshots(id, 30)
    }
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound.value = true
    else error.value = `Projekt konnte nicht geladen werden: ${msg(e)}`
  }
  clearTimeout(timer)
  if (alive && project.value && isSyncing(project.value.sync_status)) timer = setTimeout(load, POLL_MS)
}
watch(
  () => route.params.id,
  () => {
    project.value = null
    snapshots.value = []
    lastSynced = undefined
    void load()
  },
  { immediate: true },
)
watch(tokenRequired, (required) => {
  if (!required) void load()
})
onBeforeUnmount(() => {
  alive = false
  clearTimeout(timer)
})

async function sync() {
  if (!project.value) return
  try {
    await api.syncProject(project.value.id)
    await load()
  } catch (e) {
    error.value = `Synchronisierung konnte nicht gestartet werden: ${msg(e)}`
  }
}

function askChat() {
  if (project.value) void router.push({ path: '/', query: { frage: chatQuestion(project.value.name) } })
}

const shortSha = (sha: string) => sha.slice(0, 8)
</script>

<template>
  <main class="memory-view project-detail">
    <p><RouterLink to="/projekte">← Alle Projekte</RouterLink></p>

    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div v-if="notFound" class="memory-empty">
      <p>Projekt nicht gefunden.</p>
      <p class="muted">Es wurde vielleicht entfernt.</p>
    </div>
    <p v-else-if="!project && !error" class="muted" role="status">Lade…</p>

    <template v-else-if="project">
      <div class="memory-head">
        <h2>{{ project.name }}</h2>
        <div class="memory-tools">
          <span v-if="data?.stale" class="status stale">
            lange inaktiv<template v-if="data.stale_days != null"> ({{ data.stale_days }} Tage)</template>
          </span>
          <span class="status" :class="project.sync_status" role="status">
            {{ SYNC_LABEL[project.sync_status] ?? project.sync_status }}
          </span>
          <button type="button" :disabled="isSyncing(project.sync_status)" @click="sync">Jetzt synchronisieren</button>
          <button type="button" class="primary" @click="askChat">Im Chat fragen</button>
        </div>
      </div>

      <!-- Übersicht -->
      <section class="project-section" aria-labelledby="sec-summary">
        <h3 id="sec-summary" class="group-title">Übersicht</h3>
        <p v-if="project.description">{{ project.description }}</p>
        <p v-if="project.status?.summary" class="content">{{ project.status.summary }}</p>
        <p v-else-if="!project.status" class="muted">
          Noch nicht analysiert{{ isSyncing(project.sync_status) ? ' – die erste Synchronisierung läuft.' : '.' }}
        </p>
        <p class="source-path muted">
          <template v-if="project.local_path">Lokal: <code>{{ project.local_path }}</code><br /></template>
          <template v-if="project.repo">Remote: {{ project.connection }} · <code>{{ project.repo }}</code><br /></template>
          Zuletzt synchronisiert: {{ project.last_synced_at ? formatDate(project.last_synced_at) : 'noch nie' }}
        </p>
        <p v-if="project.sync_error" class="error source-error">{{ project.sync_error }}</p>
      </section>

      <template v-if="data">
        <!-- Git -->
        <section class="project-section" aria-labelledby="sec-git">
          <h3 id="sec-git" class="group-title">Git</h3>
          <p v-if="!git" class="muted">Keine Git-Daten.</p>
          <template v-else>
            <dl class="facts">
              <dt>Branch</dt>
              <dd>
                <code>{{ git.head_branch ?? '–' }}</code>&nbsp;<span class="muted">({{ git.source === 'mirror' ? 'Spiegel-Klon' : 'lokal' }})</span>
              </dd>
              <template v-if="git.head_commit">
                <dt>Letzter Commit</dt>
                <dd>
                  <code>{{ shortSha(git.head_commit.sha) }}</code> {{ git.head_commit.message }}
                  <small class="muted">
                    – {{ git.head_commit.author }},
                    <time :datetime="git.head_commit.date" :title="formatDate(git.head_commit.date)">
                      {{ relativeTime(git.head_commit.date) }}
                    </time>
                  </small>
                </dd>
              </template>
              <dt>Commits (30 Tage)</dt>
              <dd>{{ git.commits_30d ?? '–' }}</dd>
            </dl>

            <div v-if="git.branches?.length" class="table-wrap">
              <table class="data-table">
                <caption class="sr-only">Branches</caption>
                <thead>
                  <tr><th scope="col">Branch</th><th scope="col">Letzter Commit</th><th scope="col" class="num">Vor</th><th scope="col" class="num">Zurück</th></tr>
                </thead>
                <tbody>
                  <tr v-for="b in git.branches" :key="b.name">
                    <th scope="row"><code>{{ b.name }}</code></th>
                    <td>
                      <time v-if="b.last_commit_date" :datetime="b.last_commit_date" :title="formatDate(b.last_commit_date)">
                        {{ relativeTime(b.last_commit_date) }}
                      </time>
                      <template v-else>–</template>
                    </td>
                    <td class="num">{{ b.ahead ?? '–' }}</td>
                    <td class="num">{{ b.behind ?? '–' }}</td>
                  </tr>
                </tbody>
              </table>
            </div>

            <details v-if="git.uncommitted && (git.uncommitted.modified || git.uncommitted.untracked)" class="uncommitted">
              <summary class="warn-text">
                Uncommitted: {{ git.uncommitted.modified }} geändert, {{ git.uncommitted.untracked }} neu
              </summary>
              <ul>
                <li v-for="f in git.uncommitted.files" :key="f"><code>{{ f }}</code></li>
              </ul>
            </details>
            <p v-else-if="git.uncommitted" class="muted">Keine uncommitted Änderungen.</p>
          </template>
        </section>

        <!-- Remote -->
        <section class="project-section" aria-labelledby="sec-remote">
          <h3 id="sec-remote" class="group-title">Remote</h3>
          <p v-if="!remote" class="muted">
            {{ project.repo ? 'Keine Remote-Daten (Remote war beim letzten Sync nicht erreichbar).' : 'Kein Remote verbunden.' }}
          </p>
          <template v-else>
            <p class="remote-facts">
              <span v-if="remote.ci" class="status" :class="`ci-${remote.ci.state}`" :title="remote.ci.details?.join(', ')">
                {{ CI_LABEL[remote.ci.state] ?? remote.ci.state }} ({{ remote.ci.ref }})
              </span>
              <span v-if="remote.latest_release">
                Release:
                <a v-if="remote.latest_release.url" :href="remote.latest_release.url" target="_blank" rel="noopener noreferrer">
                  {{ remote.latest_release.tag }}
                </a>
                <strong v-else>{{ remote.latest_release.tag }}</strong>
                <small v-if="remote.latest_release.published_at" class="muted">
                  ({{ formatDay(remote.latest_release.published_at) }})
                </small>
              </span>
              <span v-else class="muted">Kein Release</span>
            </p>

            <div class="chips" role="tablist" aria-label="Issues und Pull Requests">
              <button
                v-for="k in ['issue', 'pr'] as const"
                :id="`tab-${k}`"
                :key="k"
                type="button"
                role="tab"
                class="chip"
                :aria-selected="tab === k"
                aria-controls="remote-items"
                @click="tab = k"
              >
                {{ k === 'issue' ? 'Issues' : 'Pull Requests' }}
                <span class="count">{{ k === 'issue' ? (remote.open_issues ?? itemCount(k)) : (remote.open_prs ?? itemCount(k)) }}</span>
              </button>
            </div>
            <div id="remote-items" role="tabpanel" :aria-labelledby="`tab-${tab}`">
              <p v-if="items.length === 0" class="muted">
                {{ tab === 'issue' ? 'Keine offenen Issues.' : 'Keine offenen Pull Requests.' }}
              </p>
              <ul v-else class="item-list">
                <li v-for="i in items" :key="i.number">
                  <a :href="i.url" target="_blank" rel="noopener noreferrer">#{{ i.number }} {{ i.title }}</a>
                  <span v-if="i.draft" class="chip static">Entwurf</span>
                  <span v-if="i.state === 'closed'" class="chip static">geschlossen</span>
                  <span v-for="l in i.labels ?? []" :key="l" class="chip static">{{ l }}</span>
                  <small class="muted">
                    <template v-if="i.author">{{ i.author }} · </template>
                    aktualisiert <time :datetime="i.updated_at" :title="formatDate(i.updated_at)">{{ relativeTime(i.updated_at) }}</time>
                  </small>
                </li>
              </ul>
            </div>
          </template>
        </section>

        <!-- Stack -->
        <section class="project-section" aria-labelledby="sec-stack">
          <h3 id="sec-stack" class="group-title">Stack</h3>
          <p v-if="stackEmpty" class="muted">Kein Stack erkannt.</p>
          <dl v-else-if="stack" class="facts">
            <template v-if="stack.languages?.length">
              <dt>Sprachen</dt>
              <dd><span v-for="l in stack.languages" :key="l" class="chip static">{{ l }}</span></dd>
            </template>
            <template v-if="stack.symfony">
              <dt>Symfony</dt>
              <dd>
                {{ stack.symfony.version ?? 'Version unbekannt' }}
                <details v-if="stack.symfony.bundles?.length">
                  <summary>{{ stack.symfony.bundles.length }} Bundles</summary>
                  <ul><li v-for="b in stack.symfony.bundles" :key="b"><code>{{ b }}</code></li></ul>
                </details>
              </dd>
            </template>
            <template v-if="stack.contao">
              <dt>Contao</dt>
              <dd>
                {{ stack.contao.version ?? 'Version unbekannt' }}
                <details v-if="stack.contao.dca_tables?.length">
                  <summary>{{ stack.contao.dca_tables.length }} DCA-Tabellen</summary>
                  <div class="table-wrap">
                    <table class="data-table">
                      <thead><tr><th scope="col">Tabelle</th><th scope="col" class="num">Felder</th><th scope="col">Datei</th></tr></thead>
                      <tbody>
                        <tr v-for="t in stack.contao.dca_tables" :key="t.table">
                          <th scope="row"><code>{{ t.table }}</code></th>
                          <td class="num">{{ t.fields }}</td>
                          <td><code>{{ t.file }}</code></td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </details>
              </dd>
            </template>
            <template v-if="stack.composer">
              <dt>Composer</dt>
              <dd>
                <code>{{ stack.composer.name ?? '(ohne Namen)' }}</code>
                <template v-if="stack.composer.php"> · PHP {{ stack.composer.php }}</template>
                <details v-if="composerRequire.length">
                  <summary>{{ composerRequire.length }} Abhängigkeiten</summary>
                  <ul><li v-for="[n, v] in composerRequire" :key="n"><code>{{ n }}</code> {{ v }}</li></ul>
                </details>
              </dd>
            </template>
            <template v-if="stack.pyproject">
              <dt>Python</dt>
              <dd>
                <code>{{ stack.pyproject.name ?? '(ohne Namen)' }}</code>
                <details v-if="stack.pyproject.dependencies?.length">
                  <summary>{{ stack.pyproject.dependencies.length }} Abhängigkeiten</summary>
                  <ul><li v-for="d in stack.pyproject.dependencies" :key="d"><code>{{ d }}</code></li></ul>
                </details>
              </dd>
            </template>
          </dl>
        </section>

        <!-- Abhängigkeiten -->
        <section class="project-section" aria-labelledby="sec-deps">
          <h3 id="sec-deps" class="group-title">Abhängigkeiten</h3>
          <p v-if="deps?.error" class="error source-error">{{ deps.error }}</p>
          <p v-if="!deps" class="muted">Noch nicht geprüft.</p>
          <p v-else-if="outdated.length === 0 && !deps.error" class="muted">Alle Abhängigkeiten sind aktuell.</p>
          <div v-if="outdated.length" class="table-wrap">
            <table class="data-table">
              <caption class="sr-only">Veraltete Abhängigkeiten</caption>
              <thead>
                <tr><th scope="col">Paket</th><th scope="col">Version</th><th scope="col">Update</th></tr>
              </thead>
              <tbody>
                <tr v-for="d in outdated" :key="`${d.ecosystem}:${d.name}`">
                  <th scope="row"><code>{{ d.name }}</code> <small class="muted">{{ d.ecosystem }}</small></th>
                  <td>{{ d.current }} → <strong>{{ d.latest }}</strong></td>
                  <td><span class="status" :class="`sev-${d.severity}`">{{ SEVERITY_LABEL[d.severity] ?? d.severity }}</span></td>
                </tr>
              </tbody>
            </table>
          </div>
          <small v-if="deps?.checked_at" class="muted">Geprüft: {{ formatDate(deps.checked_at) }}</small>
        </section>
      </template>

      <!-- Verlauf -->
      <section v-if="snapshots.length > 1" class="project-section" aria-labelledby="sec-history">
        <h3 id="sec-history" class="group-title">Verlauf <small class="muted">({{ snapshots.length }} Synchronisierungen)</small></h3>
        <div class="charts">
          <figure v-for="c in charts" :key="c.key" class="chart">
            <figcaption>{{ c.label }}: <strong>{{ c.last ?? '–' }}</strong> <small class="muted">(max. {{ c.max }})</small></figcaption>
            <svg
              :viewBox="`0 0 ${CHART_W} ${CHART_H}`"
              preserveAspectRatio="none"
              role="img"
              :aria-label="`${c.label} von ${formatDay(c.series[0].date)} bis ${formatDay(c.series[c.series.length - 1].date)}: ${c.series.map((p) => p.value).join(', ')}`"
            >
              <rect v-for="(b, i) in c.bars" :key="i" :x="b.x" :y="b.y" :width="b.width" :height="b.height">
                <title>{{ formatDate(c.series[i].date) }}: {{ c.series[i].value }}</title>
              </rect>
            </svg>
          </figure>
        </div>
      </section>
    </template>
  </main>
</template>
