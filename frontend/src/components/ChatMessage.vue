<script setup lang="ts">
import { computed } from 'vue'
import { renderMarkdown } from '../services/markdown'
import { sourceLabel } from '../services/knowledge'
import type { Role, Source, SourceRef } from '../services/api'

const props = defineProps<{
  role: Role
  content: string
  source: Source | null
  streaming?: boolean
  sources?: SourceRef[]
  showSources?: boolean
}>()
const emit = defineEmits<{ open: [src: SourceRef] }>()
const html = computed(() => (props.role === 'assistant' ? renderMarkdown(props.content, props.sources) : ''))
const label = { user: 'Du', assistant: 'Hermann', tool: 'Tool-Ergebnis' }

// `[n]` links are rendered by markdown-it (data-cite); one delegated handler instead of per-link listeners.
function onClick(e: MouseEvent) {
  const a = (e.target as Element).closest?.('a.cite')
  if (!a) return
  e.preventDefault()
  const src = props.sources?.find((s) => String(s.n) === a.getAttribute('data-cite'))
  if (src) emit('open', src)
}
</script>

<template>
  <article class="msg" :class="role" :aria-busy="streaming || undefined">
    <header>
      {{ label[role] }}<span v-if="source === 'voice'" title="Spracheingabe" aria-label="Spracheingabe"> 🎤</span>
    </header>
    <!-- markdown-it runs with html:false, so the rendered HTML contains no raw HTML from the model -->
    <div v-if="role === 'assistant'" class="md" @click="onClick" v-html="html" />
    <pre v-else-if="role === 'tool'" class="tool-result">{{ content }}</pre>
    <p v-else class="plain">{{ content }}</p>
    <span v-if="streaming" class="cursor" aria-hidden="true">▍</span>
    <section v-if="showSources && sources?.length" class="msg-sources" aria-label="Quellen">
      <h4>Quellen</h4>
      <ol>
        <li v-for="s in sources" :key="s.n">
          <button type="button" class="link" :title="`${s.source_name}: ${s.path}`" @click="emit('open', s)">
            [{{ s.n }}] {{ sourceLabel(s) }}
          </button>
        </li>
      </ol>
    </section>
  </article>
</template>
