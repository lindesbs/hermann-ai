import type {
  CiState,
  OutdatedDependency,
  ProjectListItem,
  ProjectSnapshotPoint,
  ProjectSyncStatus,
  RepoInfo,
  Severity,
} from './api'

export { POLL_MS } from './knowledge'

export const SYNC_LABEL: Record<ProjectSyncStatus, string> = {
  idle: 'Bereit',
  queued: 'Eingereiht',
  syncing: 'Synchronisiert gerade…',
  error: 'Fehler',
  rate_limited: 'Rate-Limit erreicht',
}

export const CI_LABEL: Record<CiState, string> = {
  success: 'CI erfolgreich',
  failure: 'CI fehlgeschlagen',
  pending: 'CI läuft',
  none: 'Kein CI',
}

export const SEVERITY_LABEL: Record<Severity, string> = { major: 'Major', minor: 'Minor', patch: 'Patch' }

export const isSyncing = (s: ProjectSyncStatus) => s === 'queued' || s === 'syncing'

/** Keep polling while any project waits for or runs a sync job. */
export function shouldPollProjects(projects: Pick<ProjectListItem, 'sync_status'>[]): boolean {
  return projects.some((p) => isSyncing(p.sync_status))
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['year', 365 * 86400],
  ['month', 30 * 86400],
  ['week', 7 * 86400],
  ['day', 86400],
  ['hour', 3600],
  ['minute', 60],
]
const rtf = new Intl.RelativeTimeFormat('de-DE', { numeric: 'auto' })

/** "vor 3 Tagen", "gestern", "vor 2 Stunden", "gerade eben" (past and future). */
export function relativeTime(iso: string, now: number = Date.now()): string {
  const sec = (new Date(iso).getTime() - now) / 1000
  if (!Number.isFinite(sec)) return ''
  for (const [unit, size] of UNITS) {
    if (Math.abs(sec) >= size) return rtf.format(Math.round(sec / size), unit)
  }
  return 'gerade eben'
}

export const formatDay = (iso: string) => new Date(iso).toLocaleDateString('de-DE', { dateStyle: 'medium' })

const SEVERITY_RANK: Record<string, number> = { major: 0, minor: 1, patch: 2 }

/** Major first, then minor, patch; by name within a severity. Accepts missing lists. */
export function sortOutdated(deps: OutdatedDependency[] | null | undefined): OutdatedDependency[] {
  return [...(deps ?? [])].sort(
    (a, b) => (SEVERITY_RANK[a.severity] ?? 3) - (SEVERITY_RANK[b.severity] ?? 3) || a.name.localeCompare(b.name),
  )
}

export type ProjectFilter = 'all' | 'stale' | 'prs' | 'updates'
export const FILTER_LABEL: Record<ProjectFilter, string> = {
  all: 'Alle',
  stale: 'Inaktiv',
  prs: 'mit offenen PRs',
  updates: 'mit Updates',
}
export type ProjectSort = 'name' | 'recent' | 'oldest'
export const SORT_LABEL: Record<ProjectSort, string> = {
  name: 'Name',
  recent: 'Letzter Commit (neueste zuerst)',
  oldest: 'Letzter Commit (älteste zuerst)',
}

export function filterProjects(list: ProjectListItem[], f: ProjectFilter): ProjectListItem[] {
  if (f === 'stale') return list.filter((p) => p.stale === true)
  if (f === 'prs') return list.filter((p) => (p.open_prs ?? 0) > 0)
  if (f === 'updates') return list.filter((p) => (p.outdated_count ?? 0) > 0)
  return list
}

/** Projects without commit date go last for both commit sorts. */
export function sortProjects(list: ProjectListItem[], s: ProjectSort): ProjectListItem[] {
  const byName = (a: ProjectListItem, b: ProjectListItem) => a.name.localeCompare(b.name, 'de')
  if (s === 'name') return [...list].sort(byName)
  const dir = s === 'recent' ? -1 : 1
  return [...list].sort((a, b) => {
    if (!a.last_commit_at || !b.last_commit_at) return a.last_commit_at ? -1 : b.last_commit_at ? 1 : byName(a, b)
    return dir * (Date.parse(a.last_commit_at) - Date.parse(b.last_commit_at)) || byName(a, b)
  })
}

/** Case-insensitive filter on name and description. */
export function filterRepos(repos: RepoInfo[], q: string): RepoInfo[] {
  const s = q.trim().toLowerCase()
  if (!s) return repos
  return repos.filter((r) => r.full_name.toLowerCase().includes(s) || (r.description ?? '').toLowerCase().includes(s))
}

export interface ProjectForm {
  name: string
  local_path: string
  connection: string
  repo: string
}

/** German validation; the server additionally checks that the path is a Git repo and the connection exists. */
export function validateProject(f: ProjectForm): Partial<Record<keyof ProjectForm, string>> {
  const e: Partial<Record<keyof ProjectForm, string>> = {}
  if (!f.name.trim()) e.name = 'Bitte einen Namen eingeben.'
  const path = f.local_path.trim()
  if (path && !path.startsWith('/')) e.local_path = 'Der Pfad muss absolut sein (beginnt mit /).'
  if (f.connection && !f.repo.trim()) e.repo = 'Bitte ein Repository auswählen.'
  if (!path && !f.connection) e.local_path = 'Bitte einen lokalen Pfad und/oder ein Remote-Repository angeben.'
  return e
}

export const chatQuestion = (name: string) => `Wie ist der aktuelle Entwicklungsstand von ${name}?`

/** Chronological series of one snapshot figure (missing values count as 0). */
export function historySeries(
  points: ProjectSnapshotPoint[],
  key: 'commits_30d' | 'open_issues',
): { date: string; value: number }[] {
  return [...points]
    .sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at))
    .map((p) => ({ date: p.created_at, value: p[key] ?? 0 }))
}

/** Bar geometry for an inline SVG chart of width w and height h (min. 1 px per bar so zeros stay visible). */
export function bars(values: number[], w: number, h: number): { x: number; y: number; width: number; height: number }[] {
  if (!values.length) return []
  const max = Math.max(...values, 1)
  const slot = w / values.length
  const width = Math.max(slot * 0.8, 1)
  return values.map((v, i) => {
    const height = Math.max((v / max) * h, 1)
    return { x: i * slot + (slot - width) / 2, y: h - height, width, height }
  })
}
