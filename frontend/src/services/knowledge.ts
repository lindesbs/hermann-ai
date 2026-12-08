import { api, type DataSource, type SourceKind, type SourceRef, type SourceStatus } from './api'

export const STATUS_LABEL: Record<SourceStatus, string> = {
  idle: 'Bereit',
  queued: 'Eingereiht',
  indexing: 'Indexiert gerade…',
  error: 'Fehler',
}

export const POLL_MS = 3000

/** Keep polling while any source waits for or runs an indexing job. */
export function shouldPoll(sources: Pick<DataSource, 'status'>[]): boolean {
  return sources.some((s) => s.status === 'queued' || s.status === 'indexing')
}

/** Glob list from a textarea: comma- or line-separated, trimmed, without empties/duplicates. */
export function parseGlobs(text: string): string[] {
  return [...new Set(text.split(/[,\n]/).map((g) => g.trim()).filter(Boolean))]
}

/** "Titel – Abschnitt, S. 3" */
export function sourceLabel(s: Pick<SourceRef, 'title' | 'heading' | 'page'>): string {
  let label = s.title || 'Ohne Titel'
  if (s.heading) label += ` – ${s.heading}`
  if (s.page != null) label += `, S. ${s.page}`
  return label
}

/**
 * Add the items of one SSE `sources` event to the reply's list (in place).
 * Numbers run on across searches; a repeated number replaces the old entry. Result is sorted by n.
 */
export function mergeSources(target: SourceRef[], incoming: SourceRef[]): SourceRef[] {
  for (const s of incoming) {
    const i = target.findIndex((t) => t.n === s.n)
    if (i === -1) target.push(s)
    else target[i] = s
  }
  target.sort((a, b) => a.n - b.n)
  return target
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB']
  let v = bytes / 1024
  let u = 0
  while (v >= 1024 && u < units.length - 1) {
    v /= 1024
    u++
  }
  return `${v.toLocaleString('de-DE', { maximumFractionDigits: 1 })} ${units[u]}`
}

export interface SourceForm {
  name: string
  kind: SourceKind
  path: string
  connection: string
}

/** German validation messages; local paths must be absolute (the server checks existence). */
export function validateSource(f: SourceForm, editing = false): Partial<Record<keyof SourceForm, string>> {
  const e: Partial<Record<keyof SourceForm, string>> = {}
  if (!f.name.trim()) e.name = 'Bitte einen Namen eingeben.'
  if (editing) return e
  const path = f.path.trim()
  if (!path) e.path = f.kind === 'local' ? 'Bitte einen Ordnerpfad eingeben.' : 'Bitte einen Ordner in Nextcloud angeben.'
  else if (f.kind === 'local' && !path.startsWith('/')) e.path = 'Der Pfad muss absolut sein (beginnt mit /).'
  if (f.kind === 'webdav' && !f.connection.trim()) e.connection = 'Bitte den Namen der Nextcloud-Verbindung angeben.'
  return e
}

/** Object URL for the opened file; PDFs jump to the page via the `#page=N` fragment. */
export function fileUrl(objectUrl: string, contentType: string, page?: number | null): string {
  return page && contentType.includes('pdf') ? `${objectUrl}#page=${page}` : objectUrl
}

/**
 * Open the original document in a new tab. The file needs the auth header, so it is fetched as a Blob
 * and shown via an object URL. The tab is opened before the await, otherwise popup blockers interfere.
 */
export async function openDocument(documentId: string, page?: number | null): Promise<void> {
  const win = window.open('', '_blank')
  try {
    const blob = await api.documentFile(documentId)
    const url = URL.createObjectURL(blob)
    const target = fileUrl(url, blob.type, page)
    if (win) win.location.href = target
    else window.open(target, '_blank')
    // shortcut: fixed lifetime; a reload of the tab after 10 min fails, upgrade with a server-side signed URL.
    setTimeout(() => URL.revokeObjectURL(url), 10 * 60 * 1000)
  } catch (e) {
    win?.close()
    throw e
  }
}
