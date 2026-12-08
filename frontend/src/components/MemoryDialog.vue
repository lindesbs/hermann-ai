<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { MEMORY_CATEGORIES, type Memory, type MemoryCategory, type MemoryInput } from '../services/api'
import { parseTags, validateMemory } from '../services/memory'

/** `memory` = null → create, otherwise edit. Open while `open` is true. */
const props = defineProps<{
  open: boolean
  memory: Memory | null
  defaultCategory?: MemoryCategory | ''
  busy?: boolean
  error?: string
}>()
const emit = defineEmits<{ save: [input: MemoryInput]; close: [] }>()

const dialog = ref<HTMLDialogElement>()
const form = reactive({ category: '' as MemoryCategory | '', title: '', content: '', tags: '' })
const submitted = ref(false)
const errors = computed(() => (submitted.value ? validateMemory(form) : {}))

watch(
  () => props.open,
  (open) => {
    if (!dialog.value) return
    if (open && !dialog.value.open) {
      const m = props.memory
      Object.assign(form, {
        category: m?.category ?? props.defaultCategory ?? '',
        title: m?.title ?? '',
        content: m?.content ?? '',
        tags: m?.tags.join(', ') ?? '',
      })
      submitted.value = false
      dialog.value.showModal()
    } else if (!open && dialog.value.open) dialog.value.close()
  },
  { flush: 'post' },
)

function submit() {
  submitted.value = true
  if (Object.keys(validateMemory(form)).length) return
  emit('save', {
    category: form.category as MemoryCategory,
    title: form.title.trim(),
    content: form.content.trim(),
    tags: parseTags(form.tags),
  })
}
</script>

<template>
  <dialog ref="dialog" class="token-dialog memory-dialog" aria-labelledby="memory-dialog-title" @close="emit('close')">
    <form novalidate @submit.prevent="submit">
      <h2 id="memory-dialog-title">{{ memory ? 'Erinnerung bearbeiten' : 'Neue Erinnerung' }}</h2>

      <label for="mem-category">Kategorie</label>
      <select
        id="mem-category"
        v-model="form.category"
        :aria-invalid="!!errors.category"
        :aria-describedby="errors.category ? 'mem-category-err' : undefined"
      >
        <option value="" disabled>Bitte wählen…</option>
        <option v-for="c in MEMORY_CATEGORIES" :key="c" :value="c">{{ c }}</option>
      </select>
      <small v-if="errors.category" id="mem-category-err" class="field-error">{{ errors.category }}</small>

      <label for="mem-title">Titel</label>
      <input
        id="mem-title"
        v-model="form.title"
        type="text"
        autocomplete="off"
        :aria-invalid="!!errors.title"
        :aria-describedby="errors.title ? 'mem-title-err' : undefined"
      />
      <small v-if="errors.title" id="mem-title-err" class="field-error">{{ errors.title }}</small>

      <label for="mem-content">Inhalt</label>
      <textarea
        id="mem-content"
        v-model="form.content"
        rows="5"
        :aria-invalid="!!errors.content"
        :aria-describedby="errors.content ? 'mem-content-err' : undefined"
      />
      <small v-if="errors.content" id="mem-content-err" class="field-error">{{ errors.content }}</small>

      <label for="mem-tags">Tags <span class="muted">(durch Komma getrennt)</span></label>
      <input id="mem-tags" v-model="form.tags" type="text" autocomplete="off" placeholder="z. B. essen, morgens" />

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button type="button" @click="emit('close')">Abbrechen</button>
        <button type="submit" class="primary" :disabled="busy">{{ busy ? 'Speichere…' : 'Speichern' }}</button>
      </div>
    </form>
  </dialog>
</template>
