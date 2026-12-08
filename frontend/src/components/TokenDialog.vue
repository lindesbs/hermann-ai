<script setup lang="ts">
import { ref, watch, onMounted } from 'vue'
import { token, tokenRequired, setToken } from '../stores/auth'

const emit = defineEmits<{ saved: [] }>()
const dialog = ref<HTMLDialogElement>()
const value = ref('')

function sync(open: boolean) {
  if (!dialog.value) return
  if (open && !dialog.value.open) {
    value.value = ''
    dialog.value.showModal()
  } else if (!open && dialog.value.open) dialog.value.close()
}
onMounted(() => sync(tokenRequired.value))
watch(tokenRequired, sync)

function submit() {
  if (!value.value.trim()) return
  setToken(value.value)
  emit('saved')
}
</script>

<template>
  <!-- @cancel.prevent: Escape must not dismiss the dialog, a token is required -->
  <dialog ref="dialog" class="token-dialog" aria-labelledby="token-title" @cancel.prevent>
    <form method="dialog" @submit.prevent="submit">
      <h2 id="token-title">Zugriffstoken</h2>
      <p v-if="token">Das gespeicherte Token wurde vom Server abgelehnt. Bitte ein gültiges Token eingeben.</p>
      <p v-else>Hermann benötigt ein API-Token.</p>
      <p class="hint">
        Token erzeugen mit <code>uv run hermann token create &lt;name&gt;</code> im Ordner <code>backend</code>.
      </p>
      <label for="token-input">Token</label>
      <input id="token-input" v-model="value" type="password" autocomplete="off" required autofocus />
      <div class="actions">
        <button type="submit" class="primary" :disabled="!value.trim()">Speichern</button>
      </div>
    </form>
  </dialog>
</template>
