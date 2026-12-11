<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ConversationList from '../components/ConversationList.vue'
import ChatMessage from '../components/ChatMessage.vue'
import ApprovalCard from '../components/ApprovalCard.vue'
import MicButton from '../components/MicButton.vue'
import { sourceListKeys, useChat } from '../composables/useChat'
import { useVoice } from '../composables/useVoice'
import type { Source, SourceRef } from '../services/api'
import { openDocument } from '../services/knowledge'
import { tokenRequired } from '../stores/auth'

const route = useRoute()
const router = useRouter()
const chat = useChat()
const { conversations, currentId, items, streaming, error, mode } = chat
const voice = useVoice()
const { recording, transcribing, speaking, lastRaw } = voice

const input = ref('')
const inputEl = ref<HTMLTextAreaElement>()
const listEl = ref<HTMLElement>()
const sidebarOpen = ref(false)
const withSourceList = computed(() => sourceListKeys(items.value))

async function openSource(s: SourceRef) {
  try {
    await openDocument(s.document_id, s.page)
  } catch (e) {
    error.value = `Dokument konnte nicht geöffnet werden: ${e instanceof Error ? e.message : String(e)}`
  }
}

// URL is the source of truth for the selected conversation.
watch(
  () => route.params.id as string | undefined,
  (id) => {
    if (id) void chat.openConversation(id)
    else if (currentId.value && !streaming.value) chat.newConversation()
  },
  { immediate: true },
)
// Token was just (re-)entered → retry loading the conversation from the URL.
watch(tokenRequired, (required) => {
  if (!required && route.params.id) void chat.openConversation(route.params.id as string)
})
// A new conversation created by the server while streaming → reflect it in the URL.
watch(currentId, (id) => {
  if (id && route.params.id !== id) void router.replace(`/c/${id}`)
})

// `/?frage=…` (e.g. from a project page) prefills the input without sending; the param is then removed.
watch(
  () => route.query.frage,
  async (q) => {
    if (typeof q !== 'string' || !q.trim()) return
    input.value = q
    void router.replace({ path: route.path })
    await nextTick()
    inputEl.value?.focus()
  },
  { immediate: true },
)

// Auto-scroll while the answer streams in.
watch(
  () => items.value.map((i) => (i.kind === 'message' ? i.content.length : 0)).reduce((a, b) => a + b, items.value.length),
  async () => {
    await nextTick()
    listEl.value?.scrollTo({ top: listEl.value.scrollHeight })
  },
)

async function send(source: Source = 'text') {
  const text = input.value
  if (!text.trim() || streaming.value) return
  input.value = ''
  const answer = await chat.send(text, source)
  if (source === 'voice' && answer && voice.ttsEnabled.value) void voice.speak(answer)
  else if (source === 'text') inputEl.value?.focus()
}

function onTranscribed(text: string) {
  input.value = text // visible briefly as "erkannter Text", then sent
  void send('voice')
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    void send()
  }
}

function select(id: string) {
  sidebarOpen.value = false
  void router.push(`/c/${id}`)
}
function newChat() {
  sidebarOpen.value = false
  chat.newConversation()
  void router.push('/')
}
</script>

<template>
  <div class="chat-layout" :class="{ 'sidebar-open': sidebarOpen }">
    <ConversationList
      :conversations="conversations"
      :current-id="currentId"
      @new="newChat"
      @select="select"
      @delete="chat.deleteConversation"
    />
    <main class="chat">
      <div class="chat-toolbar">
        <button type="button" class="sidebar-toggle" :aria-expanded="sidebarOpen" @click="sidebarOpen = !sidebarOpen">
          ☰ Gespräche
        </button>
        <div class="mode" role="radiogroup" aria-label="Antwortmodus">
          <label :class="{ active: mode === 'think' }">
            <input v-model="mode" type="radio" name="mode" value="think" /> Gründlich (think)
          </label>
          <label :class="{ active: mode === 'fast' }">
            <input v-model="mode" type="radio" name="mode" value="fast" /> Schnell (fast)
          </label>
        </div>
      </div>

      <div ref="listEl" class="messages" aria-live="polite">
        <p v-if="items.length === 0" class="empty">Wie kann ich helfen?</p>
        <template v-for="item in items" :key="item.key">
          <ChatMessage
            v-if="item.kind === 'message'"
            :role="item.role"
            :content="item.content"
            :source="item.source"
            :streaming="item.streaming"
            :sources="item.sources"
            :show-sources="withSourceList.has(item.key)"
            @open="openSource"
          />
          <p v-else-if="item.kind === 'tool_call'" class="tool-note">
            🔧 Werkzeug <code>{{ item.name }}</code>
            <span class="args">{{ JSON.stringify(item.args) }}</span>
          </p>
          <p v-else-if="item.kind === 'memory'" class="memory-note">
            🧠 {{ item.action === 'updated' ? 'Aktualisiert' : 'Gemerkt' }}:
            <RouterLink :to="`/gedaechtnis/${item.id}`">{{ item.title }}</RouterLink>
            <span class="muted">({{ item.category }})</span>
          </p>
          <ApprovalCard
            v-else
            :tool="item.tool"
            :args="item.args"
            :summary="item.summary"
            :status="item.status"
            :result="item.result"
            :error="item.error"
            :busy="item.busy"
            @decide="(ok) => chat.decide(item, ok)" />
        </template>
        <p v-if="streaming && items[items.length - 1]?.kind !== 'message'" class="muted thinking">Hermann denkt nach…</p>
      </div>

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-if="voice.error.value" class="error" role="alert">
        {{ voice.error.value }}
        <button type="button" class="icon" aria-label="Meldung schließen" @click="voice.error.value = ''">✕</button>
      </p>

      <form class="composer" @submit.prevent="send()">
        <label for="chat-input" class="sr-only">Nachricht</label>
        <textarea
          id="chat-input"
          ref="inputEl"
          v-model="input"
          rows="2"
          :placeholder="recording ? 'Aufnahme läuft…' : transcribing ? 'Erkenne Sprache…' : 'Nachricht an Hermann (Enter senden, Shift+Enter neue Zeile)'"
          :readonly="transcribing"
          @keydown="onKeydown"
        />
        <MicButton @transcribed="onTranscribed" />
        <button v-if="speaking" type="button" class="stop" @click="voice.stopPlayback">■ Vorlesen stoppen</button>
        <button v-if="streaming" type="button" class="stop" @click="chat.stop">■ Stopp</button>
        <button v-else type="submit" class="primary" :disabled="!input.trim()">Senden</button>
      </form>
      <details v-if="lastRaw" class="raw-transcript">
        <summary>Rohtranskript anzeigen</summary>
        {{ lastRaw }}
      </details>
      <p v-if="recording" class="rec-indicator" role="status"><span class="dot" aria-hidden="true" /> Aufnahme läuft</p>
    </main>
  </div>
</template>
