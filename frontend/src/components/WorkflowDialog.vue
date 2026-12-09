<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import {
  api,
  type DataSource,
  type ProjectListItem,
  type Workflow,
  type WorkflowInput,
  type WorkflowKind,
  type WorkflowParams,
  type WorkflowPatch,
} from '../services/api'
import { buildParams, cronToText, initialParams, paramFields, sameParams, validateWorkflow } from '../services/automation'

/** `workflow` = null → create, otherwise edit (PATCH with the changed fields only; kind is fixed). */
const props = defineProps<{ open: boolean; workflow: Workflow | null; kinds: WorkflowKind[]; busy?: boolean; error?: string }>()
const emit = defineEmits<{ create: [input: WorkflowInput]; update: [patch: WorkflowPatch]; close: [] }>()

const dialog = ref<HTMLDialogElement>()
const form = reactive({ kind: '', name: '', schedule: '', enabled: true })
const params = ref<WorkflowParams>({})
const submitted = ref(false)
const errors = computed(() => (submitted.value ? validateWorkflow(form) : {}))

const kind = computed(() => props.kinds.find((k) => k.kind === form.kind))
const fields = computed(() => paramFields(kind.value))
const preview = computed(() => {
  const s = form.schedule.trim()
  if (!s) return ''
  const text = cronToText(s)
  return text === s ? 'Eigener Zeitplan (wird vom Server geprüft)' : text
})

const projects = ref<ProjectListItem[]>([])
const sources = ref<DataSource[]>([])
const listError = ref('')
async function loadLists() {
  listError.value = ''
  try {
    const needs = new Set(fields.value.map((f) => f.type))
    if (needs.has('projects') && !projects.value.length) projects.value = await api.listProjects()
    if (needs.has('sources') && !sources.value.length) sources.value = await api.listSources()
  } catch (e) {
    listError.value = `Auswahlliste konnte nicht geladen werden: ${e instanceof Error ? e.message : String(e)}`
  }
}
watch(fields, () => void loadLists())

/** Choosing a kind (create only) prefills name and schedule and resets params to the defaults. */
function onKindChange() {
  const k = kind.value
  if (!k) return
  const previous = props.kinds.map((x) => x.label)
  if (!form.name.trim() || previous.includes(form.name.trim())) form.name = k.label
  form.schedule = k.default_schedule
  params.value = initialParams(fields.value)
}

function options(type: 'projects' | 'sources') {
  return type === 'projects'
    ? projects.value.map((p) => ({ id: p.id, name: p.name }))
    : sources.value.map((s) => ({ id: s.id, name: s.name }))
}
function selected(key: string): string[] {
  const v = params.value[key]
  return Array.isArray(v) ? (v as string[]) : []
}
function toggleId(key: string, id: string, on: boolean) {
  const cur = selected(key).filter((x) => x !== id)
  params.value = { ...params.value, [key]: on ? [...cur, id] : cur }
}

watch(
  () => props.open,
  (open) => {
    if (!dialog.value) return
    if (open && !dialog.value.open) {
      const w = props.workflow
      Object.assign(form, { kind: w?.kind ?? '', name: w?.name ?? '', schedule: w?.schedule ?? '', enabled: true })
      params.value = initialParams(fields.value, w?.params)
      submitted.value = false
      projects.value = [] // reload, may have changed since last open
      sources.value = []
      void loadLists()
      dialog.value.showModal()
    } else if (!open && dialog.value.open) dialog.value.close()
  },
  { flush: 'post' },
)

function submit() {
  submitted.value = true
  if (!form.kind || Object.keys(validateWorkflow(form)).length) return
  const name = form.name.trim()
  const schedule = form.schedule.trim().replace(/\s+/g, ' ')
  const w = props.workflow
  if (w) {
    // Keep unknown params the form doesn't show; overwrite only the edited ones.
    const next = { ...w.params, ...buildParams(fields.value, params.value) }
    const patch: WorkflowPatch = {}
    if (name !== w.name) patch.name = name
    if (schedule !== w.schedule) patch.schedule = schedule
    if (!sameParams(next, w.params)) patch.params = next
    emit('update', patch)
    return
  }
  emit('create', { kind: form.kind, name, schedule, params: buildParams(fields.value, params.value), enabled: form.enabled })
}
</script>

<template>
  <dialog ref="dialog" class="token-dialog memory-dialog" aria-labelledby="wf-dialog-title" @close="emit('close')">
    <form novalidate @submit.prevent="submit">
      <h2 id="wf-dialog-title">{{ workflow ? 'Workflow bearbeiten' : 'Workflow anlegen' }}</h2>

      <label for="wf-kind">Art</label>
      <select
        id="wf-kind"
        v-model="form.kind"
        :disabled="!!workflow"
        :aria-invalid="submitted && !form.kind"
        aria-describedby="wf-kind-hint"
        @change="onKindChange"
      >
        <option value="" disabled>– Art auswählen –</option>
        <option v-for="k in kinds" :key="k.kind" :value="k.kind">{{ k.label }}</option>
      </select>
      <small id="wf-kind-hint" :class="submitted && !form.kind ? 'field-error' : 'muted'">
        {{ submitted && !form.kind ? 'Bitte eine Art auswählen.' : kind?.description ?? '' }}
      </small>

      <template v-if="form.kind">
        <label for="wf-name">Name</label>
        <input
          id="wf-name"
          v-model="form.name"
          type="text"
          maxlength="100"
          autocomplete="off"
          :aria-invalid="!!errors.name"
          :aria-describedby="errors.name ? 'wf-name-err' : undefined"
        />
        <small v-if="errors.name" id="wf-name-err" class="field-error">{{ errors.name }}</small>

        <label for="wf-schedule">Zeitplan <span class="muted">(Cron: Minute Stunde Tag Monat Wochentag, Europe/Berlin)</span></label>
        <input
          id="wf-schedule"
          v-model="form.schedule"
          type="text"
          autocomplete="off"
          spellcheck="false"
          placeholder="0 7 * * *"
          :aria-invalid="!!errors.schedule"
          aria-describedby="wf-schedule-hint"
        />
        <small id="wf-schedule-hint" :class="errors.schedule ? 'field-error' : 'muted'" aria-live="polite">
          {{ errors.schedule || preview }}
        </small>

        <template v-for="f in fields" :key="f.key">
          <label v-if="f.type === 'boolean'" class="check">
            <input
              type="checkbox"
              :checked="params[f.key] === true"
              @change="params = { ...params, [f.key]: ($event.target as HTMLInputElement).checked }"
            />
            {{ f.label }}
          </label>
          <fieldset v-else class="param-list">
            <legend>{{ f.label }} <span class="muted">(keine Auswahl = alle)</span></legend>
            <p v-if="!options(f.type).length" class="muted">
              {{ f.type === 'projects' ? 'Keine Projekte vorhanden.' : 'Keine Wissensquellen vorhanden.' }}
            </p>
            <label v-for="o in options(f.type)" :key="o.id" class="check">
              <input
                type="checkbox"
                :checked="selected(f.key).includes(o.id)"
                @change="toggleId(f.key, o.id, ($event.target as HTMLInputElement).checked)"
              />
              {{ o.name }}
            </label>
          </fieldset>
        </template>
        <small v-if="listError" class="field-error">{{ listError }}</small>

        <label v-if="!workflow" class="check"><input v-model="form.enabled" type="checkbox" /> Sofort aktivieren</label>
      </template>

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button type="button" @click="emit('close')">Abbrechen</button>
        <button type="submit" class="primary" :disabled="busy">{{ busy ? 'Speichere…' : 'Speichern' }}</button>
      </div>
    </form>
  </dialog>
</template>
