<script setup lang="ts">
import { computed } from 'vue'
import { renderMarkdown } from '../services/markdown'
import type { Role, Source } from '../services/api'

const props = defineProps<{ role: Role; content: string; source: Source | null; streaming?: boolean }>()
const html = computed(() => (props.role === 'assistant' ? renderMarkdown(props.content) : ''))
const label = { user: 'Du', assistant: 'Hermann', tool: 'Tool-Ergebnis' }
</script>

<template>
  <article class="msg" :class="role" :aria-busy="streaming || undefined">
    <header>
      {{ label[role] }}<span v-if="source === 'voice'" title="Spracheingabe" aria-label="Spracheingabe"> 🎤</span>
    </header>
    <!-- markdown-it runs with html:false, so the rendered HTML contains no raw HTML from the model -->
    <div v-if="role === 'assistant'" class="md" v-html="html" />
    <pre v-else-if="role === 'tool'" class="tool-result">{{ content }}</pre>
    <p v-else class="plain">{{ content }}</p>
    <span v-if="streaming" class="cursor" aria-hidden="true">▍</span>
  </article>
</template>
