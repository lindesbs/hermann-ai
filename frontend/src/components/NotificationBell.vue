<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useChat } from '../composables/useChat'
import { api, type AppNotification } from '../services/api'
import { badgeText, isUnread, markAllRead, NOTIFICATION_POLL_MS, replaceById } from '../services/automation'
import { renderMarkdown } from '../services/markdown'
import { formatDate } from '../services/memory'
import { tokenRequired } from '../stores/auth'

const { pending, refreshPending } = useChat()

const open = ref(false)
const count = ref(0)
const items = ref<AppNotification[]>([])
const loading = ref(false)
const error = ref('')
/** Per notification: approval outcome text or error after Freigeben/Ablehnen. */
const decided = reactive<Record<string, string>>({})
const deciding = ref<string | null>(null)

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))
const pendingIds = computed(() => new Set(pending.value.map((a) => a.id)))

// ---- Unread counter: every 30 s, paused while the tab is hidden ----
let timer: ReturnType<typeof setInterval> | undefined
async function refreshCount() {
  if (tokenRequired.value) return
  try {
    count.value = (await api.unreadCount()).count
  } catch {
    /* best effort; auth errors surface via the token dialog */
  }
}
function startPolling() {
  clearInterval(timer)
  if (document.hidden) return
  void refreshCount()
  timer = setInterval(refreshCount, NOTIFICATION_POLL_MS)
}
function onVisibility() {
  if (document.hidden) clearInterval(timer)
  else startPolling()
}
onMounted(() => {
  startPolling()
  document.addEventListener('visibilitychange', onVisibility)
})
onBeforeUnmount(() => {
  clearInterval(timer)
  document.removeEventListener('visibilitychange', onVisibility)
})
watch(tokenRequired, (required) => {
  if (!required) startPolling()
})

// ---- List ----
async function load() {
  loading.value = true
  try {
    const [list] = await Promise.all([api.listNotifications(), refreshPending()])
    items.value = list
    error.value = ''
  } catch (e) {
    error.value = `Benachrichtigungen konnten nicht geladen werden: ${msg(e)}`
  } finally {
    loading.value = false
  }
  void refreshCount()
}
function toggle() {
  open.value = !open.value
  if (open.value) void load()
}

async function markRead(n: AppNotification) {
  try {
    items.value = replaceById(items.value, await api.markNotificationRead(n.id))
    void refreshCount()
  } catch (e) {
    error.value = `Konnte nicht als gelesen markiert werden: ${msg(e)}`
  }
}
async function readAll() {
  try {
    await api.markAllNotificationsRead()
    items.value = markAllRead(items.value)
    count.value = 0
  } catch (e) {
    error.value = `Konnte nicht als gelesen markiert werden: ${msg(e)}`
  }
}
async function remove(n: AppNotification) {
  try {
    await api.deleteNotification(n.id)
    items.value = items.value.filter((x) => x.id !== n.id)
    void refreshCount()
  } catch (e) {
    error.value = `Löschen fehlgeschlagen: ${msg(e)}`
  }
}
async function decide(n: AppNotification, approve: boolean) {
  if (!n.approval_id) return
  deciding.value = n.id
  try {
    const r = await (approve ? api.approve(n.approval_id) : api.reject(n.approval_id))
    decided[n.id] = r.result ?? (approve ? 'Freigegeben.' : 'Abgelehnt.')
    if (isUnread(n)) await markRead(n)
  } catch (e) {
    decided[n.id] = `Fehler: ${msg(e)}`
  } finally {
    deciding.value = null
    void refreshPending() // header badge "Freigaben" + hides the buttons
  }
}
</script>

<template>
  <div class="popover-anchor">
    <button
      type="button"
      :aria-expanded="open"
      aria-controls="notification-list"
      :aria-label="`Benachrichtigungen: ${count} ungelesen`"
      title="Benachrichtigungen"
      @click="toggle"
    >
      🔔<span v-if="count > 0" class="badge active">{{ badgeText(count) }}</span>
    </button>
    <div v-if="open" id="notification-list" class="popover notification-popover">
      <div class="memory-head">
        <strong>Benachrichtigungen</strong>
        <button type="button" class="link" :disabled="!items.some(isUnread)" @click="readAll">Alle gelesen</button>
      </div>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-if="loading && !items.length" class="muted">Lade…</p>
      <p v-else-if="!items.length" class="muted">Keine Benachrichtigungen.</p>
      <ul v-else>
        <li v-for="n in items" :key="n.id" class="notification" :class="[n.level, { unread: isUnread(n) }]">
          <header>
            <strong>{{ n.title }}</strong>
            <small>{{ formatDate(n.created_at) }}</small>
          </header>
          <div class="md" v-html="renderMarkdown(n.body)" />
          <small v-if="n.delivery_error" class="error">Zustellung fehlgeschlagen: {{ n.delivery_error }}</small>
          <div v-if="n.approval_id" class="actions">
            <template v-if="pendingIds.has(n.approval_id) && !decided[n.id]">
              <button type="button" class="primary" :disabled="deciding === n.id" @click="decide(n, true)">Freigeben</button>
              <button type="button" :disabled="deciding === n.id" @click="decide(n, false)">Ablehnen</button>
            </template>
            <small v-else-if="!decided[n.id]">Freigabe bereits entschieden.</small>
          </div>
          <pre v-if="decided[n.id]" class="tool-result">{{ decided[n.id] }}</pre>
          <div class="actions">
            <button v-if="isUnread(n)" type="button" class="link" @click="markRead(n)">Gelesen</button>
            <button type="button" class="link danger" @click="remove(n)">Löschen</button>
          </div>
        </li>
      </ul>
    </div>
  </div>
</template>
