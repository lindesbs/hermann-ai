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
}
