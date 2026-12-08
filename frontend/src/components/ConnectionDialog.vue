<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import type { ConnectionInfo, ConnectionInput, ConnectionPatch, ConnectionType } from '../services/api'
import {
  CONNECTION_TYPES,
  connectionInput,
  connectionPatch,
  GITHUB_URL,
  SECRET_HINT,
  TYPE_LABEL,
  validateConnection,
} from '../services/connections'

/** `connection` = null → add, otherwise edit (type/name fixed; PATCH with changed fields only). */
const props = defineProps<{ open: boolean; connection: ConnectionInfo | null; busy?: boolean; error?: string }>()
const emit = defineEmits<{ create: [input: ConnectionInput]; update: [patch: ConnectionPatch]; close: [] }>()

const dialog = ref<HTMLDialogElement>()
const form = reactive({ type: 'nextcloud' as ConnectionType, name: '', base_url: '', username: '', secret: '' })
const submitted = ref(false)
const errors = computed(() => (submitted.value ? validateConnection(form, !!props.connection) : {}))
const isNextcloud = computed(() => form.type === 'nextcloud')

watch(
  () => props.open,
  (open) => {
    if (!dialog.value) return
    if (open && !dialog.value.open) {
      const c = props.connection
      Object.assign(form, {
        type: (c?.type as ConnectionType) ?? 'nextcloud',
        name: c?.name ?? '',
        base_url: c?.base_url ?? '',
        username: c?.username ?? '',
        secret: '',
      })
      submitted.value = false
      dialog.value.showModal()
    } else if (!open && dialog.value.open) dialog.value.close()
  },
  { flush: 'post' },
)

/** Prefill github.com for GitHub; drop that default again when switching away. */
function onTypeChange() {
  if (form.type === 'github' && !form.base_url.trim()) form.base_url = GITHUB_URL
  else if (form.type !== 'github' && form.base_url.trim() === GITHUB_URL) form.base_url = ''
}

function submit() {
  submitted.value = true
  if (Object.keys(validateConnection(form, !!props.connection)).length) return
  if (props.connection) emit('update', connectionPatch(props.connection, form))
  else emit('create', connectionInput(form))
}
</script>

<template>
  <dialog ref="dialog" class="token-dialog memory-dialog" aria-labelledby="conn-dialog-title" @close="emit('close')">
    <form novalidate @submit.prevent="submit">
      <h2 id="conn-dialog-title">{{ connection ? 'Verbindung bearbeiten' : 'Verbindung hinzufügen' }}</h2>

      <template v-if="!connection">
        <label for="conn-type">Dienst</label>
        <select id="conn-type" v-model="form.type" @change="onTypeChange">
          <option v-for="t in CONNECTION_TYPES" :key="t" :value="t">{{ TYPE_LABEL[t] }}</option>
        </select>

        <label for="conn-name">Name</label>
        <input
          id="conn-name"
          v-model="form.name"
          type="text"
          autocomplete="off"
          :placeholder="`z. B. ${form.type}`"
          :aria-invalid="!!errors.name"
          aria-describedby="conn-name-hint"
        />
        <small id="conn-name-hint" :class="errors.name ? 'field-error' : 'muted'">
          {{ errors.name ?? 'Buchstaben, Ziffern, . _ - ; wird später nicht mehr geändert.' }}
        </small>
      </template>
      <p v-else class="muted">
        {{ TYPE_LABEL[connection.type as ConnectionType] ?? connection.type }}: <strong>{{ connection.name }}</strong>
      </p>

      <label for="conn-url">Adresse</label>
      <input
        id="conn-url"
        v-model="form.base_url"
        type="url"
        autocomplete="off"
        :placeholder="form.type === 'github' ? GITHUB_URL : 'https://cloud.example.org'"
        :aria-invalid="!!errors.base_url"
        aria-describedby="conn-url-hint"
      />
      <small id="conn-url-hint" :class="errors.base_url ? 'field-error' : 'muted'">
        {{
          errors.base_url ??
          (form.type === 'github' ? 'Für github.com unverändert lassen; nur bei GitHub Enterprise anpassen.' : 'Basis-Adresse des Servers.')
        }}
      </small>

      <label for="conn-user">
        Benutzername <span v-if="!isNextcloud" class="muted">(optional, wird bei der Prüfung ermittelt)</span>
      </label>
      <input
        id="conn-user"
        v-model="form.username"
        type="text"
        autocomplete="off"
        :aria-invalid="!!errors.username"
        :aria-describedby="errors.username ? 'conn-user-err' : undefined"
      />
      <small v-if="errors.username" id="conn-user-err" class="field-error">{{ errors.username }}</small>

      <label for="conn-secret">
        {{ isNextcloud ? 'App-Passwort' : 'Token' }}
        <span v-if="connection" class="muted">(leer lassen = unverändert)</span>
      </label>
      <input
        id="conn-secret"
        v-model="form.secret"
        type="password"
        autocomplete="new-password"
        :aria-invalid="!!errors.secret"
        aria-describedby="conn-secret-hint"
      />
      <small id="conn-secret-hint" :class="errors.secret ? 'field-error' : 'muted'">
        {{ errors.secret ?? SECRET_HINT[form.type] }}
        <template v-if="!errors.secret"> Wird nur gespeichert, nie wieder angezeigt.</template>
      </small>

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button type="button" @click="emit('close')">Abbrechen</button>
        <button type="submit" class="primary" :disabled="busy">{{ busy ? 'Speichere und prüfe…' : 'Speichern' }}</button>
      </div>
    </form>
  </dialog>
</template>
