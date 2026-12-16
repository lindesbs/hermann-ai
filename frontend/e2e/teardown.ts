import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { BACKEND, DIR, ncAuth, TASK_CAL } from './env'
import { E2E } from './helpers'

const API = 'http://127.0.0.1:8000/api/v1'

/** Entfernt alles, was der Lauf angelegt hat; die Daten des Benutzers bleiben unberührt. */
export default async function teardown() {
  const { name, token, start, smtpPid } = JSON.parse(readFileSync(`${DIR}/state.json`, 'utf8'))
  const h = { Authorization: `Bearer ${token}` }
  const get = async (p: string) => (await fetch(`${API}/${p}`, { headers: h })).json()
  const del = (p: string) => fetch(`${API}/${p}`, { method: 'DELETE', headers: h })
  const recent = (x: { created_at: string }) => x.created_at >= start
  const ours = (n: string) => n.startsWith(E2E) || n.startsWith('e2e-')

  for (const c of await get('conversations')) if (recent(c)) await del(`conversations/${c.id}`)
  for (const m of await get('memories?limit=500')) if (recent(m)) await del(`memories/${m.id}`)
  for (const w of await get('workflows')) if (ours(w.name)) await del(`workflows/${w.id}`)
  for (const p of await get('projects')) if (ours(p.name)) await del(`projects/${p.id}`)
  for (const s of await get('sources')) if (ours(s.name)) await del(`sources/${s.id}`)
  for (const s of await get('mcp-servers')) if (ours(s.name)) await del(`mcp-servers/${s.name}`)
  for (const n of await get('notifications?limit=500')) if (recent(n)) await del(`notifications/${n.id}`)
  // Ohne API zum Löschen: Benachrichtigungskanäle (nur die vom Lauf eingerichteten) und offene Freigaben des Laufs
  const sql =
    `DELETE FROM notification_channels WHERE settings::text LIKE '%e2e-%' OR settings::text LIKE '%127.0.0.1%';` +
    `DELETE FROM approvals WHERE created_at >= '${start}';`
  execFileSync('podman', ['exec', 'hermann-postgres-dev-1', 'psql', '-qU', 'hermann', '-c', sql])
  for (const c of await get('connections')) if (ours(c.name)) await del(`connections/${c.name}`)
  await fetch(TASK_CAL, { method: 'DELETE', headers: { ...ncAuth, 'X-NC-CalDAV-No-Trashbin': '1' } })

  execFileSync('uv', ['run', 'hermann', 'token', 'revoke', name], { cwd: BACKEND, env: { ...process.env, VIRTUAL_ENV: '' } })
  try {
    process.kill(-smtpPid)
  } catch {
    /* schon beendet */
  }
}
