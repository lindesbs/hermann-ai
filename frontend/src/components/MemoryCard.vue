<script setup lang="ts">
import type { Memory } from '../services/api'
import { formatDate } from '../services/memory'

defineProps<{ memory: Memory; showCategory?: boolean; activeTag?: string; highlight?: boolean }>()
const emit = defineEmits<{ edit: []; delete: []; tag: [tag: string] }>()
</script>

<template>
  <article class="memory-card" :class="{ highlight }">
    <header>
      <h3>{{ memory.title }}</h3>
      <span v-if="showCategory" class="chip static">{{ memory.category }}</span>
      <span v-if="memory.score !== undefined" class="score" :title="`Relevanz ${memory.score.toFixed(2)}`">
        {{ Math.round(memory.score * 100) }} %
      </span>
    </header>
    <p class="content">{{ memory.content }}</p>
    <ul v-if="memory.tags.length" class="tags" aria-label="Tags">
      <li v-for="t in memory.tags" :key="t">
        <button
          type="button"
          class="tag"
          :aria-pressed="activeTag === t"
          :title="`Nach Tag „${t}“ filtern`"
          @click="emit('tag', t)"
        >
          #{{ t }}
        </button>
      </li>
    </ul>
    <footer>
      <small class="muted">
        <template v-if="memory.source === 'conversation' && memory.conversation_id">
          aus <RouterLink :to="`/c/${memory.conversation_id}`">Gespräch</RouterLink>
        </template>
        <template v-else-if="memory.source === 'conversation'">aus Gespräch</template>
        <template v-else>manuell</template>
        · geändert {{ formatDate(memory.updated_at) }}
      </small>
      <span class="actions">
        <button type="button" @click="emit('edit')">Bearbeiten</button>
        <button type="button" class="danger" @click="emit('delete')">Löschen</button>
      </span>
    </footer>
  </article>
</template>
