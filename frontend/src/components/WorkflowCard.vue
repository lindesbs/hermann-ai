<script setup lang="ts">
import { ref, watch } from 'vue'
import { api, type Workflow, type WorkflowRun } from '../services/api'
import { cronToText, isRunActive, RUN_STATUS_LABEL, TRIGGER_LABEL } from '../services/automation'
import { formatDate } from '../services/memory'
import { relativeTime } from '../services/projects'

const props = defineProps<{ workflow: Workflow; kindLabel: string; busy?: boolean }>()
const emit = defineEmits<{ toggle: [enabled: boolean]; run: []; edit: []; delete: [] }>()

/** The checkbox only mirrors server state: undo the click, let the PATCH response flip it. */
function onToggle(e: Event) {
  const box = e.target as HTMLInputElement
  const want = box.checked
  box.checked = props.workflow.enabled
  emit('toggle', want)
}

// ---- Run history (loaded on expand, reloaded when the last run changes) ----
const showRuns = ref(false)
const runs = ref<WorkflowRun[]>([])
const runsError = ref('')
const loadingRuns = ref(false)

async function loadRuns() {
  loadingRuns.value = true
  try {
    runs.value = await api.workflowRuns(props.workflow.id)
    runsError.value = ''
  } catch (e) {
    runsError.value = `Verlauf konnte nicht geladen werden: ${e instanceof Error ? e.message : String(e)}`
  } finally {
    loadingRuns.value = false
  }
}
function toggleRuns() {
  showRuns.value = !showRuns.value
  if (showRuns.value) void loadRuns()
}
watch(
  () => [props.workflow.last_run?.id, props.workflow.last_run?.status],
  () => {
    if (showRuns.value) void loadRuns()
  },
)
</script>

<template>
  <article class="memory-card source-card workflow-card" :class="{ disabled: !workflow.enabled }">
    <header>
      <h3>{{ workflow.name }}</h3>
      <span
        v-if="workflow.last_run"
        class="status"
        :class="workflow.last_run.status"
        role="status"
        :title="workflow.last_run.error ?? workflow.last_run.summary ?? undefined"
      >
        {{ RUN_STATUS_LABEL[workflow.last_run.status] ?? workflow.last_run.status }}
      </span>
      <label class="check switch">
        <input
          type="checkbox"
          :checked="workflow.enabled"
          :disabled="busy"
          @change="onToggle"
        />
        {{ workflow.enabled ? 'Aktiv' : 'Inaktiv' }}
      </label>
    </header>
    <p class="muted">
      {{ kindLabel }} · <span :title="workflow.schedule">{{ cronToText(workflow.schedule) }}</span>
    </p>
    <p class="source-stats">
      Nächster Lauf:
      <time v-if="workflow.next_run_at" :datetime="workflow.next_run_at">{{ formatDate(workflow.next_run_at) }}</time>
      <template v-else>–{{ workflow.enabled ? '' : ' (inaktiv)' }}</template>
      <br />
      Letzter Lauf:
      <template v-if="workflow.last_run">
        <time :datetime="workflow.last_run.started_at" :title="formatDate(workflow.last_run.started_at)">
          {{ relativeTime(workflow.last_run.started_at) }}
        </time>
        <template v-if="workflow.last_run.summary"> – {{ workflow.last_run.summary }}</template>
      </template>
      <template v-else>noch nie</template>
    </p>
    <p v-if="workflow.last_run?.error" class="error source-error">{{ workflow.last_run.error }}</p>
    <footer>
      <button type="button" class="link" :aria-expanded="showRuns" @click="toggleRuns">
        {{ showRuns ? 'Verlauf ausblenden' : 'Verlauf anzeigen' }}
      </button>
      <span class="actions">
        <button type="button" :disabled="busy || isRunActive(workflow.last_run?.status)" @click="emit('run')">
          Jetzt ausführen
        </button>
        <button type="button" @click="emit('edit')">Bearbeiten</button>
        <button type="button" class="danger" @click="emit('delete')">Entfernen</button>
      </span>
    </footer>
    <div v-if="showRuns" class="doc-list">
      <p v-if="runsError" class="error">{{ runsError }}</p>
      <p v-else-if="loadingRuns && !runs.length" class="muted">Lade…</p>
      <p v-else-if="!runs.length" class="muted">Noch keine Läufe.</p>
      <ul v-else>
        <li v-for="r in runs" :key="r.id">
          <span>
            <span class="status" :class="r.status">{{ RUN_STATUS_LABEL[r.status] ?? r.status }}</span>
            {{ formatDate(r.started_at) }} · {{ TRIGGER_LABEL[r.trigger] ?? r.trigger }}
          </span>
          <small v-if="r.summary">{{ r.summary }}</small>
          <small v-if="r.error" class="error source-error">{{ r.error }}</small>
        </li>
      </ul>
    </div>
  </article>
</template>
