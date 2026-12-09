import type { AppNotification, ToolPermissionMode, Workflow, WorkflowKind, WorkflowParams, WorkflowRun, WorkflowRunStatus } from './api'

export { POLL_MS } from './knowledge'
export const NOTIFICATION_POLL_MS = 30_000

export const RUN_STATUS_LABEL: Record<WorkflowRunStatus, string> = {
  queued: 'Eingereiht',
  running: 'Läuft…',
  ok: 'Erfolgreich',
  error: 'Fehler',
}

export const TRIGGER_LABEL: Record<WorkflowRun['trigger'], string> = { schedule: 'geplant', manual: 'manuell' }

export const PERMISSION_LABEL: Record<ToolPermissionMode, string> = {
  approval: 'Immer nachfragen',
  auto: 'In Workflows automatisch',
}

export const isRunActive = (s: WorkflowRunStatus | undefined) => s === 'queued' || s === 'running'

/** Keep polling while any workflow's last run waits or runs. */
export function shouldPollWorkflows(list: Pick<Workflow, 'last_run'>[]): boolean {
  return list.some((w) => isRunActive(w.last_run?.status))
}

// ---- Cron → German text ----
const DAYS = ['sonntags', 'montags', 'dienstags', 'mittwochs', 'donnerstags', 'freitags', 'samstags']
const num = (s: string) => (/^\d+$/.test(s) ? Number(s) : NaN)
const pad = (n: number) => String(n).padStart(2, '0')

/** "1-5" → werktags, "1,3" → "montags und mittwochs"; null if not understood. */
function weekdays(field: string): string | null {
  if (field === '1-5') return 'werktags'
  if (field === '0,6' || field === '6,0' || field === '6,7' || field === '6-7') return 'am Wochenende'
  const parts = field.split(',').map(num)
  if (parts.some((d) => !(d >= 0 && d <= 7))) return null
  const names = parts.map((d) => DAYS[d % 7])
  return names.length === 1 ? names[0] : `${names.slice(0, -1).join(', ')} und ${names[names.length - 1]}`
}

/**
 * Human-readable German text for the 5-field cron expressions the UI typically sees
 * ("täglich 07:00", "montags 08:00", "stündlich", "alle 15 Minuten"); anything else returns the raw expression.
 */
export function cronToText(expr: string): string {
  const raw = expr.trim()
  const f = raw.split(/\s+/)
  if (f.length !== 5) return raw
  const [min, hour, dom, mon, dow] = f
  const m = num(min)
  const h = num(hour)
  const validM = m >= 0 && m <= 59
  const validH = h >= 0 && h <= 23
  if (mon !== '*') return raw

  if (dom === '*' && dow === '*') {
    if (hour === '*') {
      if (min === '*') return 'jede Minute'
      const every = /^\*\/(\d+)$/.exec(min)
      if (every) return Number(every[1]) === 1 ? 'jede Minute' : `alle ${Number(every[1])} Minuten`
      if (validM) return m === 0 ? 'stündlich' : `stündlich um :${pad(m)}`
      return raw
    }
    const everyH = /^\*\/(\d+)$/.exec(hour)
    if (everyH && validM) {
      const n = Number(everyH[1])
      return n === 1 ? (m === 0 ? 'stündlich' : `stündlich um :${pad(m)}`) : `alle ${n} Stunden${m ? ` um :${pad(m)}` : ''}`
    }
  }
  if (!validM || !validH) return raw
  const time = `${pad(h)}:${pad(m)}`
  if (dom === '*' && dow === '*') return `täglich ${time}`
  if (dom === '*') {
    const days = weekdays(dow)
    return days ? `${days} ${time}` : raw
  }
  const d = num(dom)
  if (dow === '*' && d >= 1 && d <= 31) return `monatlich am ${d}. um ${time}`
  return raw
}

/** Cheap client-side shape check (5 fields); the server validates for real (422). */
export const looksLikeCron = (expr: string) => expr.trim().split(/\s+/).length === 5

// ---- Params ----
export type ParamField =
  | { key: string; type: 'projects' | 'sources'; label: string }
  | { key: string; type: 'boolean'; label: string; default: boolean }

const PARAM_LABEL: Record<string, string> = {
  project_ids: 'Projekte',
  source_ids: 'Quellen',
  only_major: 'Nur neue Major-Versionen melden',
  include_due_today: 'Auch heute fällige Aufgaben',
}

/** Editable params of a kind, from its JSON schema: `project_ids`/`source_ids` lists and booleans. Unknown types are skipped. */
export function paramFields(kind: Pick<WorkflowKind, 'params_schema'> | undefined): ParamField[] {
  const props = kind?.params_schema?.properties ?? {}
  const out: ParamField[] = []
  for (const [key, p] of Object.entries(props)) {
    const label = PARAM_LABEL[key] ?? p.title ?? key
    if (key === 'project_ids') out.push({ key, type: 'projects', label })
    else if (key === 'source_ids') out.push({ key, type: 'sources', label })
    else if (p.type === 'boolean' || typeof p.default === 'boolean') out.push({ key, type: 'boolean', label, default: p.default === true })
  }
  return out
}

/** Form values: existing params win, then schema defaults ([] = alle, booleans from `default`). */
export function initialParams(fields: ParamField[], existing: WorkflowParams = {}): WorkflowParams {
  const v: WorkflowParams = {}
  for (const f of fields) {
    const cur = existing[f.key]
    if (f.type === 'boolean') v[f.key] = typeof cur === 'boolean' ? cur : f.default
    else v[f.key] = Array.isArray(cur) ? [...cur] : []
  }
  return v
}

/** Request params: only the known fields, lists de-duplicated, booleans coerced. */
export function buildParams(fields: ParamField[], values: WorkflowParams): WorkflowParams {
  const out: WorkflowParams = {}
  for (const f of fields) {
    const v = values[f.key]
    out[f.key] = f.type === 'boolean' ? v === true : [...new Set(Array.isArray(v) ? (v as string[]) : [])]
  }
  return out
}

export const sameParams = (a: WorkflowParams, b: WorkflowParams) =>
  JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort())

export interface WorkflowForm {
  name: string
  schedule: string
}

export function validateWorkflow(f: WorkflowForm): Partial<Record<keyof WorkflowForm, string>> {
  const e: Partial<Record<keyof WorkflowForm, string>> = {}
  const name = f.name.trim()
  if (!name) e.name = 'Bitte einen Namen eingeben.'
  else if (name.length > 100) e.name = 'Der Name darf höchstens 100 Zeichen lang sein.'
  if (!looksLikeCron(f.schedule)) e.schedule = 'Bitte einen Cron-Ausdruck mit 5 Feldern angeben (z. B. „0 7 * * *“).'
  return e
}

// ---- Notifications ----
export const isUnread = (n: Pick<AppNotification, 'read_at'>) => !n.read_at

export const countUnread = (list: Pick<AppNotification, 'read_at'>[]) => list.filter(isUnread).length

/** Replace the item with the same id (e.g. after POST …/read). */
export function replaceById<T extends { id: string }>(list: T[], item: T): T[] {
  return list.map((x) => (x.id === item.id ? item : x))
}

/** All items marked read locally (after POST read-all). */
export function markAllRead<T extends Pick<AppNotification, 'read_at'>>(list: T[], at: string = new Date().toISOString()): T[] {
  return list.map((n) => (n.read_at ? n : { ...n, read_at: at }))
}

/** "99+" style badge text; empty for 0. */
export const badgeText = (count: number) => (count <= 0 ? '' : count > 99 ? '99+' : String(count))
