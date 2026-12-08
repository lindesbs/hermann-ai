<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import type { DataSource, SourceInput, SourceKind, SourcePatch } from '../services/api'
import { parseGlobs, validateSource } from '../services/knowledge'

/** `source` = null → add, otherwise edit (name, globs, enabled; kind/path are fixed). */
const props = defineProps<{ open: boolean; source: DataSource | null; busy?: boolean; error?: string }>()
const emit = defineEmits<{ create: [input: SourceInput]; update: [patch: SourcePatch]; close: [] }>()

const dialog = ref<HTMLDialogElement>()
const form = reactive({
  name: '',
  kind: 'local' as SourceKind,
  path: '',
  connection: 'nextcloud',
  include: '',
  exclude: '',
  enabled: true,
})
const submitted = ref(false)
const errors = computed(() => (submitted.value ? validateSource(form, !!props.source) : {}))

watch(
  () => props.open,
  (open) => {
    if (!dialog.value) return
    if (open && !dialog.value.open) {
      const s = props.source
      Object.assign(form, {
        name: s?.name ?? '',
        kind: s?.kind ?? 'local',
        path: s?.path ?? '',
        connection: s?.connection ?? 'nextcloud',
        include: s?.include.join('\n') ?? '',
        exclude: s?.exclude.join('\n') ?? '',
        enabled: s?.enabled ?? true,
      })
      submitted.value = false
      dialog.value.showModal()
    } else if (!open && dialog.value.open) dialog.value.close()
  },
  { flush: 'post' },
)

function submit() {
  submitted.value = true
  if (Object.keys(validateSource(form, !!props.source)).length) return
  const globs = { include: parseGlobs(form.include), exclude: parseGlobs(form.exclude) }
  if (props.source) {
    emit('update', { name: form.name.trim(), ...globs, enabled: form.enabled })
    return
  }
  emit('create', {
    name: form.name.trim(),
    kind: form.kind,
    path: form.path.trim(),
    ...(form.kind === 'webdav' ? { connection: form.connection.trim() } : {}),
    ...globs,
  })
}
</script>

<template>
  <dialog ref="dialog" class="token-dialog memory-dialog" aria-labelledby="source-dialog-title" @close="emit('close')">
    <form novalidate @submit.prevent="submit">
      <h2 id="source-dialog-title">{{ source ? 'Quelle bearbeiten' : 'Quelle hinzufügen' }}</h2>

      <label for="src-name">Name</label>
      <input
        id="src-name"
        v-model="form.name"
        type="text"
        autocomplete="off"
        placeholder="z. B. Handbücher"
        :aria-invalid="!!errors.name"
        :aria-describedby="errors.name ? 'src-name-err' : undefined"
      />
      <small v-if="errors.name" id="src-name-err" class="field-error">{{ errors.name }}</small>

      <template v-if="!source">
        <fieldset class="kind-choice">
          <legend>Art</legend>
          <label class="check"><input v-model="form.kind" type="radio" value="local" /> Lokaler Ordner</label>
          <label class="check"><input v-model="form.kind" type="radio" value="webdav" /> Nextcloud (WebDAV)</label>
        </fieldset>

        <template v-if="form.kind === 'webdav'">
          <label for="src-conn">Verbindung</label>
          <input
            id="src-conn"
            v-model="form.connection"
            type="text"
            autocomplete="off"
            :aria-invalid="!!errors.connection"
            aria-describedby="src-conn-hint"
          />
          <small id="src-conn-hint" :class="errors.connection ? 'field-error' : 'muted'">
            {{ errors.connection ?? 'Name aus „hermann connection list“.' }}
          </small>
        </template>

        <label for="src-path">{{ form.kind === 'local' ? 'Ordnerpfad (absolut)' : 'Ordner in Nextcloud' }}</label>
        <input
          id="src-path"
          v-model="form.path"
          type="text"
          autocomplete="off"
          :placeholder="form.kind === 'local' ? '/home/stefan/Dokumente' : '/Dokumente/Handbücher'"
          :aria-invalid="!!errors.path"
          :aria-describedby="errors.path ? 'src-path-err' : undefined"
        />
        <small v-if="errors.path" id="src-path-err" class="field-error">{{ errors.path }}</small>
      </template>
      <p v-else class="muted">
        {{ source.kind === 'webdav' ? `Nextcloud (${source.connection})` : 'Lokaler Ordner' }}: <code>{{ source.path }}</code>
      </p>

      <label for="src-include">Nur diese Dateien <span class="muted">(Glob-Muster, Komma oder Zeile; leer = alle)</span></label>
      <textarea id="src-include" v-model="form.include" rows="2" placeholder="**/*.pdf, **/*.md" />
      <label for="src-exclude">Ausschließen <span class="muted">(zusätzlich zu versteckten Dateien, .git, node_modules …)</span></label>
      <textarea id="src-exclude" v-model="form.exclude" rows="2" placeholder="Archiv/**" />

      <label v-if="source" class="check"><input v-model="form.enabled" type="checkbox" /> Aktiv</label>

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button type="button" @click="emit('close')">Abbrechen</button>
        <button type="submit" class="primary" :disabled="busy">{{ busy ? 'Speichere…' : 'Speichern' }}</button>
      </div>
    </form>
  </dialog>
</template>
