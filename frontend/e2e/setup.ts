import { execFileSync, spawn } from 'node:child_process'
import { mkdirSync, openSync, writeFileSync } from 'node:fs'
import { connect } from 'node:net'
import { BACKEND, DIR, FJ, NC, ncAuth, SMTP_PORT, TASK_CAL } from './env'

const backendEnv = { ...process.env, VIRTUAL_ENV: '' }

async function reachable(url: string, what: string) {
  const ok = await fetch(url).then((r) => r.ok, () => false)
  if (!ok) throw new Error(`${what} nicht erreichbar (${url})`)
}

export default async function setup() {
  await reachable('http://127.0.0.1:5173/api/v1/health', 'Hermann (./dev.sh)')
  await reachable('http://127.0.0.1:11434/api/tags', 'Ollama')
  await reachable(`${NC.url}/status.php`, 'Nextcloud-Testcontainer (podman compose --profile test up -d)')
  const mk = await fetch(TASK_CAL, {
    method: 'MKCALENDAR',
    headers: { ...ncAuth, 'Content-Type': 'application/xml' },
    body: `<c:mkcalendar xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:set><d:prop><d:displayname>E2E Aufgaben</d:displayname>
      <c:supported-calendar-component-set><c:comp name="VTODO"/></c:supported-calendar-component-set></d:prop></d:set></c:mkcalendar>`,
  })
  if (!mk.ok && mk.status !== 405) throw new Error(`Aufgabenkalender anlegen: HTTP ${mk.status}`) // 405 = existiert schon
  await reachable(`${FJ.url}/api/v1/version`, 'Forgejo-Testcontainer (podman compose --profile test up -d)')

  mkdirSync(`${DIR}/wissen`, { recursive: true })
  writeFileSync(
    `${DIR}/wissen/heizung.md`,
    '# Heizung im Keller\n\nDer Wartungscode der Heizung im Keller lautet 4711-KX. Die Wartung macht die Firma Wärme-Wolf.\n',
  )

  const name = `e2e-playwright-${Date.now()}`
  const out = execFileSync('uv', ['run', 'hermann', 'token', 'create', name], { cwd: BACKEND, env: backendEnv })
  const token = out.toString().trim().split('\n').pop()!.trim()
  process.env.HERMANN_E2E_TOKEN = token
  process.env.HERMANN_E2E_START = new Date().toISOString()

  // Diktat für das Fake-Mikrofon: mit Hermanns eigener Sprachausgabe erzeugt
  const res = await fetch(`${BACKEND_API}/speech/synthesize`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: 'Wie spät ist es in Tokio?' }),
  })
  if (!res.ok) throw new Error(`Sprachausgabe für das Test-Diktat fehlgeschlagen: ${res.status}`)
  writeFileSync(`${DIR}/diktat.wav`, Buffer.from(await res.arrayBuffer()))

  // SMTP-Senke für den E-Mail-Kanal (gibt empfangene Mails auf stdout aus)
  const log = openSync(`${DIR}/smtp.log`, 'w')
  const smtp = spawn(
    'uvx',
    ['--from', 'aiosmtpd', 'python', '-u', '-m', 'aiosmtpd', '-n', '-c', 'aiosmtpd.handlers.Debugging', '-l', `127.0.0.1:${SMTP_PORT}`],
    { stdio: ['ignore', log, log], detached: true },
  )
  smtp.unref()

  writeFileSync(`${DIR}/state.json`, JSON.stringify({ name, token, start: process.env.HERMANN_E2E_START, smtpPid: smtp.pid }))
  for (let i = 0; !(await portOpen()); i++) {
    if (i > 120) throw new Error('SMTP-Senke (uvx aiosmtpd) startet nicht, siehe /tmp/hermann-e2e/smtp.log')
    await new Promise((r) => setTimeout(r, 500))
  }
}

const BACKEND_API = 'http://127.0.0.1:8000/api/v1'

function portOpen(): Promise<boolean> {
  return new Promise((resolve) => {
    const s = connect(SMTP_PORT, '127.0.0.1', () => (s.end(), resolve(true)))
    s.on('error', () => resolve(false))
  })
}
