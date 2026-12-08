import { reactive, ref, watch } from 'vue'
import {
  api,
  ApiError,
  type Approval,
  type ApprovalStatus,
  type ConversationSummary,
  type MemorySaved,
  type Message,
  type Mode,
  type Role,
  type Source,
  type SourceRef,
} from '../services/api'
import { mergeSources } from '../services/knowledge'
import { streamChat } from '../services/sse'

export type ChatItem =
  | {
      kind: 'message'
      key: string
      role: Role
      content: string
      source: Source | null
      streaming?: boolean
      /** Cited knowledge sources. Live: all assistant segments of one reply share the same array. */
      sources?: SourceRef[]
    }
  | { kind: 'tool_call'; key: string; name: string; args: Record<string, unknown> }
  | ({ kind: 'memory'; key: string } & MemorySaved)
  | {
      kind: 'approval'
      key: string
      approvalId: string
      tool: string
      args: Record<string, unknown>
      summary: string
      status: ApprovalStatus
      result?: string
      error?: string
      busy?: boolean
    }

const MODE_KEY = 'hermann.mode'

const conversations = ref<ConversationSummary[]>([])
const currentId = ref<string | null>(null)
const items = ref<ChatItem[]>([])
const pending = ref<Approval[]>([])
const streaming = ref(false)
const error = ref('')
const mode = ref<Mode>(localStorage.getItem(MODE_KEY) === 'fast' ? 'fast' : 'think')
watch(mode, (m) => localStorage.setItem(MODE_KEY, m))

let abort: AbortController | null = null
let seq = 0
const key = () => `k${++seq}`

function msg(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

function approvalItem(a: Approval): ChatItem {
  return { kind: 'approval', key: key(), approvalId: a.id, tool: a.tool, args: a.args, summary: a.summary, status: a.status }
}

async function refreshConversations(): Promise<void> {
  try {
    conversations.value = await api.listConversations()
  } catch (e) {
    error.value = `Gespräche konnten nicht geladen werden: ${msg(e)}`
  }
}

async function refreshPending(): Promise<void> {
  try {
    pending.value = await api.listApprovals('pending')
  } catch {
    /* badge is best effort; auth errors surface via the token dialog */
  }
}

function newConversation(): void {
  stop()
  currentId.value = null
  items.value = []
  error.value = ''
}

async function openConversation(id: string): Promise<void> {
  if (id === currentId.value) return
  stop()
  currentId.value = id
  items.value = []
  error.value = ''
  try {
    const conv = await api.getConversation(id)
    if (currentId.value !== id) return // user switched meanwhile
    items.value = conv.messages.map((m: Message) => ({
      kind: 'message',
      key: m.id,
      role: m.role,
      content: m.content,
      source: m.source,
      sources: m.sources ?? [],
    }))
    // Approvals still waiting in this conversation are shown at the end.
    items.value.push(...pending.value.filter((a) => a.conversation_id === id).map(approvalItem))
  } catch (e) {
    if (currentId.value === id) currentId.value = null // allow a retry (e.g. after entering the token)
    error.value =
      e instanceof ApiError && e.status === 404 ? 'Gespräch nicht gefunden.' : `Gespräch konnte nicht geladen werden: ${msg(e)}`
  }
}

async function deleteConversation(id: string): Promise<void> {
  try {
    await api.deleteConversation(id)
    if (id === currentId.value) newConversation()
    conversations.value = conversations.value.filter((c) => c.id !== id)
  } catch (e) {
    error.value = `Löschen fehlgeschlagen: ${msg(e)}`
  }
}

/**
 * Send a message and stream the answer.
 * Returns the full assistant text when the answer completed (`done`), otherwise null.
 */
async function send(text: string, source: Source = 'text'): Promise<string | null> {
  const message = text.trim()
  if (!message || streaming.value) return null
  error.value = ''
  items.value.push({ kind: 'message', key: key(), role: 'user', content: message, source })
  abort = new AbortController()
  streaming.value = true
  type MsgItem = Extract<ChatItem, { kind: 'message' }>
  let current = null as MsgItem | null
  let answer = ''
  let completed = false
  // Sources of this reply; numbering runs on across several searches, so one list serves every segment.
  const replySources = reactive<SourceRef[]>([])
  try {
    for await (const ev of streamChat(
      { conversation_id: currentId.value, message, mode: mode.value, source },
      abort.signal,
    )) {
      switch (ev.type) {
        case 'conversation':
          if (currentId.value !== ev.data.id) {
            currentId.value = ev.data.id
            void refreshConversations()
          }
          break
        case 'token':
          if (!current) {
            items.value.push({
              kind: 'message',
              key: key(),
              role: 'assistant',
              content: '',
              source: null,
              streaming: true,
              sources: replySources,
            })
            current = items.value[items.value.length - 1] as MsgItem // reactive proxy
          }
          current.content += ev.data.text
          answer += ev.data.text
          break
        case 'tool_call':
          if (current) current.streaming = false
          current = null
          items.value.push({ kind: 'tool_call', key: key(), ...ev.data })
          break
        case 'approval_required':
          if (current) current.streaming = false
          current = null
          items.value.push({
            kind: 'approval',
            key: key(),
            approvalId: ev.data.approval_id,
            tool: ev.data.tool,
            args: ev.data.args,
            summary: ev.data.summary,
            status: 'pending',
          })
          void refreshPending()
          break
        case 'memory_saved':
          // Small note only; does not split the answer text that may still be streaming.
          items.value.push({ kind: 'memory', key: key(), ...ev.data })
          break
        case 'sources':
          mergeSources(replySources, ev.data.items)
          break
        case 'done':
          completed = true
          break
        case 'error':
          error.value = ev.data.detail
          break
      }
    }
  } catch (e) {
    if (abort?.signal.aborted) {
      if (current) current.content += ' …(abgebrochen)'
    } else {
      error.value = e instanceof ApiError && e.status === 401 ? 'Nicht angemeldet – bitte Token eingeben.' : msg(e)
    }
  } finally {
    if (current) current.streaming = false
    streaming.value = false
    abort = null
  }
  void refreshConversations() // updated_at / title changed
  return completed ? answer : null
}

/**
 * Keys of the messages that show the "Quellen" list: an assistant message with sources, unless a later
 * segment of the same reply shares the same (live) list – then only the last segment shows it.
 */
export function sourceListKeys(list: ChatItem[]): Set<string> {
  const keys = new Set<string>()
  const seen = new Set<SourceRef[]>()
  for (let i = list.length - 1; i >= 0; i--) {
    const it = list[i]
    if (it.kind !== 'message') continue
    if (it.role === 'user') seen.clear()
    else if (it.role === 'assistant' && it.sources?.length && !seen.has(it.sources)) {
      seen.add(it.sources)
      keys.add(it.key)
    }
  }
  return keys
}

function stop(): void {
  abort?.abort()
}

async function decide(item: Extract<ChatItem, { kind: 'approval' }>, approve: boolean): Promise<void> {
  item.busy = true
  item.error = ''
  try {
    const res = approve ? await api.approve(item.approvalId) : await api.reject(item.approvalId)
    item.status = res.status
    item.result = res.result
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) {
      // Decided elsewhere; the real status is not in the 409 body, so only the note is shown.
      item.result = 'Diese Freigabe wurde bereits entschieden.'
    } else item.error = `Fehler: ${msg(e)}`
  } finally {
    item.busy = false
    void refreshPending()
  }
}

export function useChat() {
  return {
    conversations,
    currentId,
    items,
    pending,
    streaming,
    error,
    mode,
    refreshConversations,
    refreshPending,
    newConversation,
    openConversation,
    deleteConversation,
    send,
    stop,
    decide,
  }
}
