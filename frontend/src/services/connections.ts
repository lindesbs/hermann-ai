import type { ConnectionInfo, ConnectionInput, ConnectionPatch, ConnectionStatus, ConnectionType } from './api'

export const CONNECTION_TYPES: ConnectionType[] = ['nextcloud', 'github', 'forgejo']

export const TYPE_LABEL: Record<ConnectionType, string> = {
  nextcloud: 'Nextcloud',
  github: 'GitHub',
  forgejo: 'Forgejo',
}

export const CONN_STATUS_LABEL: Record<ConnectionStatus, string> = {
  unknown: 'Nicht geprüft',
  ok: 'Verbunden',
  error: 'Fehler',
}

export const GITHUB_URL = 'https://github.com'

export const SECRET_HINT: Record<ConnectionType, string> = {
  nextcloud:
    'App-Passwort: in Nextcloud unter Einstellungen → Sicherheit → „Neues App-Passwort erstellen“. Nicht das normale Login-Passwort verwenden.',
  github:
    'Fine-grained Personal Access Token mit lesenden Rechten (Contents, Issues, Pull requests, Metadata: Read-only). Nur wenn Hermann (mit Freigabe) Issues anlegen oder kommentieren soll: „Issues: Read and write“.',
  forgejo:
    'Zugangstoken mit den Bereichen read:repository, read:issue und read:user (Einstellungen → Anwendungen). Nur wenn Hermann (mit Freigabe) Issues anlegen oder kommentieren soll: write:issue statt read:issue.',
}

export interface ConnectionForm {
  type: ConnectionType
  name: string
  base_url: string
  username: string
  secret: string
  /** Set after a completed browser login (Nextcloud); replaces username/secret. */
  login_token?: string
}

/** Server strips a trailing slash; do the same so an unchanged URL doesn't count as a change. */
const normUrl = (u: string) => u.trim().replace(/\/+$/, '')

/** German validation (mirrors the contract rules; the server checks again). */
export function validateConnection(f: ConnectionForm, editing = false): Partial<Record<keyof ConnectionForm, string>> {
  const e: Partial<Record<keyof ConnectionForm, string>> = {}
  if (!editing) {
    const name = f.name.trim()
    if (!name) e.name = 'Bitte einen Namen eingeben.'
    else if (name.length > 100 || !/^[A-Za-z0-9._-]+$/.test(name))
      e.name = 'Nur Buchstaben, Ziffern, Punkt, Unterstrich und Bindestrich (max. 100 Zeichen).'
    if (!f.secret && !f.login_token) e.secret = f.type === 'nextcloud' ? 'Bitte das App-Passwort eingeben.' : 'Bitte das Token eingeben.'
  }
  const url = f.base_url.trim()
  if (!url) {
    if (f.type !== 'github') e.base_url = 'Bitte die Adresse eingeben.'
  } else if (!/^https?:\/\//.test(url)) e.base_url = 'Die Adresse muss mit http:// oder https:// beginnen.'
  if (f.type === 'nextcloud' && !f.login_token && !f.username.trim()) e.username = 'Bitte den Nextcloud-Benutzernamen eingeben.'
  return e
}

export function connectionInput(f: ConnectionForm): ConnectionInput {
  const input: ConnectionInput = { type: f.type, name: f.name.trim() }
  if (f.login_token) input.login_token = f.login_token
  else input.secret = f.secret
  const url = normUrl(f.base_url)
  const username = f.username.trim()
  if (url) input.base_url = url
  if (username && !f.login_token) input.username = username
  return input
}

/** PATCH body with only the changed fields; empty secret = unchanged, empty username is never sent (no clearing in the contract). */
export function connectionPatch(c: Pick<ConnectionInfo, 'base_url' | 'username'>, f: ConnectionForm): ConnectionPatch {
  const patch: ConnectionPatch = {}
  const url = normUrl(f.base_url)
  const username = f.username.trim()
  if (url && url !== normUrl(c.base_url)) patch.base_url = url
  if (username && !f.login_token && username !== (c.username ?? '')) patch.username = username
  if (f.login_token) patch.login_token = f.login_token
  else if (f.secret) patch.secret = f.secret
  return patch
}
