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
  /** null for approvals created by a workflow (Phase 6). */
  conversation_id: string | null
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

/** Nachbearbeitung eines Diktats (ADR-0013). */
export type SpeechMode = 'clean' | 'raw' | 'structured' | 'email'

export interface Transcription {
  text: string
  raw?: string
  mode?: SpeechMode
  language?: string
  duration?: number
  warning?: string
  timings?: Record<string, number>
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

// ---- Projekte (Phase 5, docs/development/phase5-contract.md) ----
export type ConnectionType = 'nextcloud' | 'github' | 'forgejo'

export type ConnectionStatus = 'unknown' | 'ok' | 'error'

/** A connection as returned by the server (never contains secrets; docs/development/connections-contract.md). */
export interface ConnectionInfo {
  name: string
  type: ConnectionType | string
  base_url: string
  /** null for GitHub/Forgejo until the first check determined it; missing on older servers. */
  username?: string | null
  status: ConnectionStatus | string
  last_check_at: string | null
  /** Only in POST/PATCH/test responses: German reason of a failed check, otherwise null. */
  check_error?: string | null
}

export interface ConnectionInput {
  type: ConnectionType
  name: string
  base_url?: string
  username?: string
  /** Either secret or login_token (completed Nextcloud browser login; the server holds the app password). */
  secret?: string
  login_token?: string
}

/** Only changed fields; a missing secret stays unchanged. */
export interface ConnectionPatch {
  base_url?: string
  username?: string
  secret?: string
  login_token?: string
}

export type NextcloudLoginPoll = { status: 'pending' } | { status: 'done'; username: string }

// ---- MCP-Server (ADR-0012, docs/development/mcp.md) ----
export type McpTransport = 'stdio' | 'http'

export interface McpTool {
  /** name at the MCP server */
  name: string
  /** gateway name mcp_<server>_<tool> */
  tool_name: string
  description: string
  /** runs without approval (allowlist) */
  auto: boolean
}

/** Never contains env values or the token, only env_keys/has_token. */
export interface McpServerInfo {
  name: string
  transport: McpTransport | string
  command: string | null
  args: string[]
  url: string | null
  env_keys: string[]
  has_token: boolean
  enabled: boolean
  auto_tools: string[]
  tools: McpTool[]
  tool_count: number
  status: ConnectionStatus | string
  last_error: string | null
  last_check_at: string | null
}

export interface McpServerInput {
  name: string
  transport: McpTransport
  command?: string
  args?: string[]
  env?: Record<string, string>
  url?: string
  token?: string
  enabled?: boolean
  auto_tools?: string[]
}

/** Only changed fields; env replaces all variables, token "" removes it. */
export type McpServerPatch = Partial<Omit<McpServerInput, 'name' | 'transport'>>

export interface RepoInfo {
  full_name: string
  description: string | null
  default_branch: string
  private: boolean
  archived?: boolean
  html_url: string
  clone_url: string
  updated_at: string | null
  pushed_at: string | null
  open_issues_count: number | null
}

export type ProjectSyncStatus = 'idle' | 'queued' | 'syncing' | 'error' | 'rate_limited'

export interface Project {
  id: string
  name: string
  description: string | null
  local_path: string | null
  connection: string | null
  repo: string | null
  default_branch: string | null
  knowledge_source_id: string | null
  sync_status: ProjectSyncStatus
  sync_error: string | null
  last_synced_at: string | null
  created_at: string
}

/** `GET /projects` item: project + figures from the latest snapshot (null without snapshot). */
export interface ProjectListItem extends Project {
  summary: string | null
  last_commit_at: string | null
  open_issues: number | null
  open_prs: number | null
  uncommitted_count: number | null
  outdated_count: number | null
  stale: boolean | null
}

export interface CommitInfo {
  sha: string
  message: string
  author: string
  date: string
}

export interface BranchInfo {
  name: string
  last_commit_date: string | null
  ahead: number | null
  behind: number | null
}

export interface GitData {
  source: 'local' | 'mirror'
  head_branch: string | null
  head_commit: CommitInfo | null
  branches: BranchInfo[] | null
  commits_30d: number | null
  last_commit_at: string | null
  uncommitted: { modified: number; untracked: number; files: string[] } | null
}

export interface RemoteItem {
  kind: 'issue' | 'pr'
  number: number
  title: string
  state: 'open' | 'closed'
  author?: string | null
  labels?: string[]
  url: string
  created_at: string
  updated_at: string
  draft?: boolean
}

export type CiState = 'success' | 'failure' | 'pending' | 'none'

export interface RemoteData {
  open_issues: number | null
  open_prs: number | null
  latest_release: { tag: string; published_at: string | null; name?: string | null; url?: string } | null
  ci: { state: CiState; ref: string; details?: string[] } | null
  items: RemoteItem[] | null
}

export interface StackData {
  languages: string[] | null
  composer: { name?: string | null; php?: string | null; require?: Record<string, string> | null } | null
  pyproject: { name?: string | null; dependencies?: string[] | null } | null
  symfony: { version: string | null; bundles: string[] | null } | null
  contao: { version: string | null; dca_tables: { table: string; fields: number; file: string }[] | null } | null
}

export type Severity = 'major' | 'minor' | 'patch'

export interface OutdatedDependency {
  ecosystem: 'composer' | 'pypi'
  name: string
  current: string
  latest: string
  severity: Severity
}

/** Snapshot `data`; every part may be null (e.g. no remote → `remote: null`). */
export interface SnapshotData {
  git: GitData | null
  remote: RemoteData | null
  stack: StackData | null
  dependencies: { outdated: OutdatedDependency[] | null; checked_at: string | null; error: string | null } | null
  stale: boolean | null
  stale_days: number | null
}

export interface ProjectStatus {
  created_at: string
  summary: string | null
  data: SnapshotData | null
}

export interface ProjectDetail extends Project {
  status: ProjectStatus | null
}

export interface ProjectSnapshotPoint {
  id: string
  created_at: string
  summary: string | null
  commits_30d: number | null
  open_issues: number | null
  open_prs: number | null
  outdated_count: number | null
  uncommitted_count: number | null
}

export interface ProjectInput {
  name: string
  description?: string
  local_path?: string
  connection?: string
  repo?: string
  index_docs?: boolean
}

/** null clears a field. */
export interface ProjectPatch {
  name?: string
  description?: string | null
  local_path?: string | null
  connection?: string | null
  repo?: string | null
}

// ---- Automatisierung (Phase 6, docs/development/phase6-contract.md) ----
export type WorkflowRunStatus = 'queued' | 'running' | 'ok' | 'error'

export interface WorkflowRun {
  id: string
  workflow_id: string
  trigger: 'schedule' | 'manual'
  status: WorkflowRunStatus
  started_at: string
  finished_at: string | null
  summary: string | null
  error: string | null
}

export type WorkflowParams = Record<string, unknown>

export interface Workflow {
  id: string
  kind: string
  name: string
  enabled: boolean
  schedule: string
  params: WorkflowParams
  /** null while disabled. */
  next_run_at: string | null
  last_run: WorkflowRun | null
  created_at: string
}

/** Minimal JSON-schema shape of the Pydantic params model (only what the dialog reads). */
export interface JsonSchemaProp {
  type?: string
  title?: string
  description?: string
  default?: unknown
}

export interface WorkflowKind {
  kind: string
  label: string
  description: string
  default_schedule: string
  params_schema: { properties?: Record<string, JsonSchemaProp> } & Record<string, unknown>
}

export interface WorkflowInput {
  kind: string
  name: string
  schedule?: string
  params?: WorkflowParams
  enabled?: boolean
}

export interface WorkflowPatch {
  name?: string
  schedule?: string
  params?: WorkflowParams
  enabled?: boolean
}

export interface AppNotification {
  id: string
  created_at: string
  title: string
  /** Markdown. */
  body: string
  level: 'info' | 'warning'
  workflow_id: string | null
  approval_id: string | null
  read_at: string | null
  /** Error from delivery via e-mail/Nextcloud (ADR-0010); missing on older servers. */
  delivery_error?: string | null
}

export type ChannelKind = 'email' | 'nextcloud'
export type NotificationLevel = 'info' | 'warning'

export interface EmailChannelSettings {
  host: string
  port: number
  security: 'starttls' | 'ssl' | 'none'
  username: string | null
  from_addr: string
  to_addr: string
}

export interface NextcloudChannelSettings {
  connection: string
  method: 'talk' | 'notification'
  target: string | null
}

export interface NotificationChannel {
  kind: ChannelKind
  enabled: boolean
  min_level: NotificationLevel
  /** null = not configured yet. */
  settings: EmailChannelSettings | NextcloudChannelSettings | null
  password_set: boolean
}

export interface NotificationChannelInput {
  enabled: boolean
  min_level: NotificationLevel
  settings: EmailChannelSettings | NextcloudChannelSettings
  /** E-mail only; omitted = unchanged, '' = delete. */
  password?: string
}

export type ToolPermissionMode = 'approval' | 'auto'

export interface ToolPermission {
  tool: string
  description: string
  mode: ToolPermissionMode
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
    // FastAPI validation errors: [{loc, msg, …}, …]
    if (Array.isArray(body?.detail) && body.detail.every((d: unknown) => typeof (d as { msg?: unknown })?.msg === 'string'))
      return body.detail.map((d: { msg: string }) => d.msg).join('; ')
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

  transcribe: (audio: Blob, mode: SpeechMode = 'clean', language = 'de') => {
    const form = new FormData()
    const ext = audio.type.includes('ogg') ? 'ogg' : audio.type.includes('wav') ? 'wav' : 'webm'
    form.append('file', audio, `aufnahme.${ext}`)
    form.append('language', language)
    form.append('mode', mode)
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

  listConnections: () => json<ConnectionInfo[]>('/connections'),
  createConnection: (input: ConnectionInput) => json<ConnectionInfo>('/connections', post(input)),
  updateConnection: (name: string, patch: ConnectionPatch) =>
    json<ConnectionInfo>(`/connections/${encodeURIComponent(name)}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  /** Nextcloud Login Flow v2: open login_url in the browser, then poll with the token. */
  startNextcloudLogin: (base_url: string) =>
    json<{ login_url: string; token: string }>('/connections/nextcloud-login', post({ base_url })),
  pollNextcloudLogin: (token: string) => json<NextcloudLoginPoll>('/connections/nextcloud-login/poll', post({ token })),
  testConnection: (name: string) => json<ConnectionInfo>(`/connections/${encodeURIComponent(name)}/test`, post()),
  deleteConnection: async (name: string): Promise<void> => {
    await call(`/connections/${encodeURIComponent(name)}`, { method: 'DELETE' })
  },
  listMcpServers: () => json<McpServerInfo[]>('/mcp-servers'),
  createMcpServer: (input: McpServerInput) => json<McpServerInfo>('/mcp-servers', post(input)),
  updateMcpServer: (name: string, patch: McpServerPatch) =>
    json<McpServerInfo>(`/mcp-servers/${encodeURIComponent(name)}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  testMcpServer: (name: string) => json<McpServerInfo>(`/mcp-servers/${encodeURIComponent(name)}/test`, post()),
  deleteMcpServer: async (name: string): Promise<void> => {
    await call(`/mcp-servers/${encodeURIComponent(name)}`, { method: 'DELETE' })
  },
  listRepos: (connection: string) => json<RepoInfo[]>(`/connections/${encodeURIComponent(connection)}/repos`),
  listProjects: () => json<ProjectListItem[]>('/projects'),
  getProject: (id: string) => json<ProjectDetail>(`/projects/${encodeURIComponent(id)}`),
  createProject: (input: ProjectInput) => json<Project>('/projects', post(input)),
  updateProject: (id: string, patch: ProjectPatch) =>
    json<Project>(`/projects/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  deleteProject: async (id: string): Promise<void> => {
    await call(`/projects/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
  projectStatus: (id: string) => json<ProjectStatus>(`/projects/${encodeURIComponent(id)}/status`),
  projectSnapshots: (id: string, limit = 30) =>
    json<ProjectSnapshotPoint[]>(`/projects/${encodeURIComponent(id)}/snapshots?limit=${limit}`),
  projectIssues: (id: string, kind?: 'issue' | 'pr', state = 'open') =>
    json<RemoteItem[]>(
      `/projects/${encodeURIComponent(id)}/issues?state=${encodeURIComponent(state)}${kind ? `&kind=${kind}` : ''}`,
    ),
  syncProject: (id: string) => json<{ status: ProjectSyncStatus }>(`/projects/${encodeURIComponent(id)}/sync`, post()),

  workflowKinds: () => json<WorkflowKind[]>('/workflow-kinds'),
  listWorkflows: () => json<Workflow[]>('/workflows'),
  createWorkflow: (input: WorkflowInput) => json<Workflow>('/workflows', post(input)),
  updateWorkflow: (id: string, patch: WorkflowPatch) =>
    json<Workflow>(`/workflows/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  deleteWorkflow: async (id: string): Promise<void> => {
    await call(`/workflows/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
  runWorkflow: (id: string) => json<WorkflowRun>(`/workflows/${encodeURIComponent(id)}/run`, post()),
  workflowRuns: (id: string, limit = 20) =>
    json<WorkflowRun[]>(`/workflows/${encodeURIComponent(id)}/runs?limit=${limit}`),

  listNotifications: (unread = false, limit = 50) =>
    json<AppNotification[]>(`/notifications?${unread ? 'unread=true&' : ''}limit=${limit}`),
  unreadCount: () => json<{ count: number }>('/notifications/unread-count'),
  markNotificationRead: (id: string) => json<AppNotification>(`/notifications/${encodeURIComponent(id)}/read`, post()),
  markAllNotificationsRead: () => json<{ count: number }>('/notifications/read-all', post()),
  deleteNotification: async (id: string): Promise<void> => {
    await call(`/notifications/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },

  notificationChannels: () => json<NotificationChannel[]>('/notification-channels'),
  saveNotificationChannel: (kind: ChannelKind, input: NotificationChannelInput) =>
    json<NotificationChannel>(`/notification-channels/${kind}`, { method: 'PUT', body: JSON.stringify(input) }),
  testNotificationChannel: (kind: ChannelKind) =>
    json<{ ok: boolean; error: string | null }>(`/notification-channels/${kind}/test`, post()),

  toolPermissions: () => json<ToolPermission[]>('/tool-permissions'),
  setToolPermission: (tool: string, mode: ToolPermissionMode) =>
    json<ToolPermission>(`/tool-permissions/${encodeURIComponent(tool)}`, { method: 'PUT', body: JSON.stringify({ mode }) }),
}
