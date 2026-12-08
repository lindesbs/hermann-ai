<script setup lang="ts">
import type { ConversationSummary } from '../services/api'

defineProps<{ conversations: ConversationSummary[]; currentId: string | null }>()
const emit = defineEmits<{ new: []; select: [id: string]; delete: [id: string] }>()

function remove(c: ConversationSummary) {
  if (confirm(`Gespräch „${c.title || 'Ohne Titel'}“ löschen?`)) emit('delete', c.id)
}
</script>

<template>
  <nav class="sidebar" aria-label="Gespräche">
    <button type="button" class="primary new-chat" @click="emit('new')">+ Neues Gespräch</button>
    <p v-if="conversations.length === 0" class="muted">Noch keine Gespräche.</p>
    <ul>
      <li v-for="c in conversations" :key="c.id" :class="{ active: c.id === currentId }">
        <button
          type="button"
          class="conv-title"
          :aria-current="c.id === currentId ? 'page' : undefined"
          @click="emit('select', c.id)"
        >
          {{ c.title || 'Ohne Titel' }}
          <small>{{ new Date(c.updated_at).toLocaleString('de-DE', { dateStyle: 'short', timeStyle: 'short' }) }}</small>
        </button>
        <button type="button" class="icon" :aria-label="`Gespräch ${c.title} löschen`" title="Löschen" @click="remove(c)">
          ✕
        </button>
      </li>
    </ul>
  </nav>
</template>
