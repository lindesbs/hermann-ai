import { token, markUnauthorized } from '../stores/auth'

export const API_BASE = '/api/v1'

// ---- Types (docs/development/api-contract.md) ----
export type Mode = 'think' | 'fast'
export type Source = 'text' | 'voice'
export type Role = 'user' | 'assistant' | 'tool'
export type ApprovalStatus = 'pending' | 'approved' | 'rejected' | 'executed' | 'failed'

export interface ChatRequest {
  conversation_id: string | null
  message: string
  mode: Mode
  source: Source
}

export type ChatEvent =
  | { type: 'conversation'; data: { id: string; title: string } }
  | { type: 'token'; data: { text: string } }
  | { type: 'tool_call'; data: { name: string; args: Record<string, unknown> } }
  | {
      type: 'approval_required'
      data: { approval_id: string; tool: string; args: Record<string, unknown>; summary: string }
    }
  | { type: 'memory_saved'; data: MemorySaved }
  | { type: 'sources'; data: { items: SourceRef[] } }
  | { type: 'done'; data: { message_id: string } }
  | { type: 'error'; data: { detail: string } }

export interface ConversationSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
}

export interface Message {
  id: string
  role: Role
  content: string
  source: Source | null
  created_at: string
  /** Cited knowledge sources of an assistant message (Phase 4; `[]` otherwise, missing on older servers). */
  sources?: SourceRef[]
}

export interface Conversation extends ConversationSummary {
  messages: Message[]
}

export interface Approval {
  id: string
  conversation_id: string
  tool: string
  args: Record<string, unknown>
  summary: string
  status: ApprovalStatus
  created_at: string
}

export interface ApprovalResult {
  id: string
  status: ApprovalStatus
  result?: string
}

export interface Transcription {
  text: string
  language?: string
  duration?: number
}

export interface Voice {
  id: string
  default?: boolean
}

// ---- Memory (Phase 1b) ----
/** Fixed categories (ADR-0004); array order = display order. */
export const MEMORY_CATEGORIES = ['Person', 'Projekt', 'Vorliebe', 'Fakt', 'Entscheidung', 'Termin/Routine', 'Sonstiges'] as const
export type MemoryCategory = (typeof MEMORY_CATEGORIES)[number]

export interface Memory {
  id: string
  category: MemoryCategory
  title: string
  content: string
  tags: string[]
  source: 'conversation' | 'manual'
  conversation_id: string | null
  created_at: string
  updated_at: string
  /** Only present when listing with `q` (relevance 0–1). */
  score?: number
}

export interface MemoryInput {
  category: MemoryCategory
  title: string
  content: string
  tags?: string[]
}

export interface MemoryFilter {
  category?: MemoryCategory | ''
  tag?: string
  q?: string
}

export interface CategoryCount {
  id: MemoryCategory
  count: number
}

export interface MemorySaved {
  id: string
  category: MemoryCategory
  title: string
  action: 'created' | 'updated'
}

export type ExportFormat = 'md' | 'json'

/** `?category=…&tag=…&q=…` with empty values left out ("" when nothing is set). */
export function memoryQuery(f: MemoryFilter = {}): string {
  const p = new URLSearchParams()
  if (f.category) p.set('category', f.category)
  if (f.tag?.trim()) p.set('tag', f.tag.trim())
  if (f.q?.trim()) p.set('q', f.q.trim())
  const s = p.toString()
  return s ? `?${s}` : ''
}

// ---- Wissen (Phase 4, docs/development/phase4-contract.md) ----
export type SourceKind = 'local' | 'webdav'
export type SourceStatus = 'idle' | 'queued' | 'indexing' | 'error'

export interface DataSource {
  id: string
  name: string
  kind: SourceKind
  path: string
  connection: string | null
  include: string[]
  exclude: string[]
  enabled: boolean
  status: SourceStatus
  last_indexed_at: string | null
  last_error: string | null
  created_at: string
  document_count: number
  chunk_count: number
  error_count: number
}

export interface SourceInput {
  name: string
  kind: SourceKind
  path: string
  connection?: string
  include?: string[]
  exclude?: string[]
}

export interface SourcePatch {
  name?: string
  include?: string[]
  exclude?: string[]
  enabled?: boolean
}

export interface KnowledgeDocument {
  id: string
  source_id: string
  path: string
  title: string
  content_type?: string
  size: number
  mtime?: string
  chunk_count: number
  error: string | null
  indexed_at: string | null
}

export interface DocumentFilter {
  q?: string
  errors?: boolean
}

export interface SearchRequest {
  query: string
  source_ids?: string[]
  limit?: number
}

export interface SearchHit {
  chunk_id: string
  document_id: string
  source_id: string
  source_name: string
  path: string
  title: string
  heading: string | null
  page: number | null
  snippet: string
  score: number
}

/** One cited source in a chat answer (SSE `sources`, persisted per message). */
export interface SourceRef {
  n: number
  document_id: string
  title: string
  path: string
  heading: string | null
  page: number | null
  source_name: string
}

// ---- Client ----
export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string,
  ) {
    super(detail)
  }
}

export async function errorDetail(res: Response): Promise<string> {
  try {
    const body = await res.json()
    if (typeof body?.detail === 'string') return body.detail
    if (body?.detail) return JSON.stringify(body.detail)
  } catch {
    /* not JSON */
  }
  return `HTTP ${res.status} ${res.statusText}`.trim()
}

async function call(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  headers.set('Authorization', `Bearer ${token.value}`)
  if (typeof init.body === 'string') headers.set('Content-Type', 'application/json')
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers })
  if (res.status === 401) markUnauthorized()
  if (!res.ok) throw new ApiError(res.status, await errorDetail(res))
  return res
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  return (await call(path, init)).json() as Promise<T>
}

const post = (body?: unknown): RequestInit => ({
  method: 'POST',
  body: body === undefined ? undefined : JSON.stringify(body),
})

export const api = {
  health: () => fetch(`${API_BASE}/health`).then((r) => r.json() as Promise<{ status: string }>),

  listConversations: () => json<ConversationSummary[]>('/conversations'),
  getConversation: (id: string) => json<Conversation>(`/conversations/${encodeURIComponent(id)}`),
  deleteConversation: async (id: string): Promise<void> => {
    await call(`/conversations/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },

  listApprovals: (status: ApprovalStatus = 'pending') =>
    json<Approval[]>(`/approvals?status=${encodeURIComponent(status)}`),
  approve: (id: string) => json<ApprovalResult>(`/approvals/${encodeURIComponent(id)}/approve`, post()),
  reject: (id: string) => json<ApprovalResult>(`/approvals/${encodeURIComponent(id)}/reject`, post()),

  transcribe: (audio: Blob, language = 'de') => {
    const form = new FormData()
    const ext = audio.type.includes('ogg') ? 'ogg' : audio.type.includes('wav') ? 'wav' : 'webm'
    form.append('file', audio, `aufnahme.${ext}`)
    form.append('language', language)
    return json<Transcription>('/speech/transcribe', { method: 'POST', body: form })
  },
  synthesize: async (text: string, voice?: string, signal?: AbortSignal): Promise<Blob> =>
    (await call('/speech/synthesize', { ...post(voice ? { text, voice } : { text }), signal })).blob(),
  voices: () => json<Voice[]>('/speech/voices'),

  listMemories: (filter?: MemoryFilter) => json<Memory[]>(`/memories${memoryQuery(filter)}`),
  memoryCategories: () => json<CategoryCount[]>('/memories/categories'),
  getMemory: (id: string) => json<Memory>(`/memories/${encodeURIComponent(id)}`),
  createMemory: (input: MemoryInput) => json<Memory>('/memories', post(input)),
  updateMemory: (id: string, patch: Partial<MemoryInput>) =>
    json<Memory>(`/memories/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  deleteMemory: async (id: string): Promise<void> => {
    await call(`/memories/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
  exportMemories: async (format: ExportFormat): Promise<Blob> =>
    (await call(`/memories/export?format=${format}`)).blob(),

  listSources: () => json<DataSource[]>('/sources'),
  getSource: (id: string) => json<DataSource>(`/sources/${encodeURIComponent(id)}`),
  createSource: (input: SourceInput) => json<DataSource>('/sources', post(input)),
  updateSource: (id: string, patch: SourcePatch) =>
    json<DataSource>(`/sources/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  deleteSource: async (id: string): Promise<void> => {
    await call(`/sources/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
  reindexSource: (id: string, full = false) =>
    json<{ status: SourceStatus }>(`/sources/${encodeURIComponent(id)}/reindex${full ? '?full=true' : ''}`, post()),
  listDocuments: (sourceId: string, f: DocumentFilter = {}) => {
    const p = new URLSearchParams()
    if (f.q?.trim()) p.set('q', f.q.trim())
    if (f.errors) p.set('errors', 'true')
    const qs = p.toString()
    return json<KnowledgeDocument[]>(`/sources/${encodeURIComponent(sourceId)}/documents${qs ? `?${qs}` : ''}`)
  },
  searchKnowledge: (req: SearchRequest) => json<SearchHit[]>('/knowledge/search', post(req)),
  getDocument: (id: string) => json<KnowledgeDocument>(`/documents/${encodeURIComponent(id)}`),
  /** Original file; fetched with the auth header, so it can't be a plain link. */
  documentFile: async (id: string): Promise<Blob> => (await call(`/documents/${encodeURIComponent(id)}/file`)).blob(),
}
